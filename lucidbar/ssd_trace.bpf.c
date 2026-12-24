// Compiled for the selected drive. Capture names only, never write buffers.
#include <linux/bpf.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>
#include "ssd_trace.h"

#pragma clang attribute push(__attribute__((preserve_access_index)), apply_to = record)
struct qstr { unsigned int len; const unsigned char *name; };
struct dentry { struct dentry *d_parent; struct qstr d_name; };
struct vfsmount { struct dentry *mnt_root; };
struct mount { struct mount *mnt_parent; struct dentry *mnt_mountpoint; struct vfsmount mnt; };
struct path { struct vfsmount *mnt; struct dentry *dentry; };
struct btrfs_fs_devices { unsigned char fsid[16]; };
struct btrfs_fs_info { struct btrfs_fs_devices *fs_devices; };
struct super_block {
    unsigned int s_dev;
    unsigned long s_magic;
    void *s_fs_info;
    struct { unsigned char b[16]; } s_uuid;
};
struct inode { unsigned short i_mode; unsigned long i_ino; struct super_block *i_sb; };
struct file { struct path f_path; struct inode *f_inode; };
struct kiocb { struct file *ki_filp; };
struct fs_struct { struct path root; };
struct task_struct { struct fs_struct *fs; };
#pragma clang attribute pop

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, TRACE_MAP_ENTRIES);
    __type(key, struct file_key);
    __type(value, struct file_total);
} totals SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, struct file_total);
} scratch SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, struct trace_config);
} config SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
    __uint(max_entries, TRACE_EPOCH_SLOTS);
    __type(key, __u32);
    __type(value, __u64);
} active SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, TRACE_STAGE_COUNT);
    __type(key, __u32);
    __type(value, __u64);
} stats SEC(".maps");

static __always_inline void count_stage(__u32 stage, __u64 amount)
{
    __u64 *counter = bpf_map_lookup_elem(&stats, &stage);
    if (counter)
        __sync_fetch_and_add(counter, amount);
}

static __always_inline int selected(struct file *file, const struct trace_config *mode,
                                   struct file_key *key, int vfs_return)
{
    struct inode *inode = BPF_CORE_READ(file, f_inode);
    if ((BPF_CORE_READ(inode, i_mode) & 0170000) != 0100000)
        return 0;
    count_stage(TRACE_REGULAR, 1);
    struct super_block *sb = BPF_CORE_READ(inode, i_sb);
    int btrfs = BPF_CORE_READ(sb, s_magic) == 0x9123683eUL;
    if (btrfs)
        count_stage(TRACE_BTRFS, 1);
    if (btrfs && vfs_return && mode->btrfs)
        return 0;

    __u32 dev = BPF_CORE_READ(sb, s_dev);
    __u32 uuid[4] = {};
    if (btrfs) {
        int status = -1;
        if (bpf_core_field_exists(struct btrfs_fs_info, fs_devices) &&
            bpf_core_field_exists(struct btrfs_fs_devices, fsid)) {
            struct btrfs_fs_info *info = BPF_CORE_READ(sb, s_fs_info);
            struct btrfs_fs_devices *devices = BPF_CORE_READ(info, fs_devices);
            status = bpf_core_read(uuid, sizeof(uuid), &devices->fsid);
        }
        if (status)
            bpf_core_read(uuid, sizeof(uuid), &sb->s_uuid);
    }
    if (!(DRIVE_FILTER)) {
        count_stage(TRACE_FILTERED, 1);
        return 0;
    }
    count_stage(TRACE_SELECTED, 1);
    key->dev = dev;
    key->ino = BPF_CORE_READ(inode, i_ino);
    key->dentry = (unsigned long)BPF_CORE_READ(file, f_path.dentry);
    key->mount = (unsigned long)BPF_CORE_READ(file, f_path.mnt);
    key->pid = bpf_get_current_pid_tgid() >> 32;
    return key->dentry && key->mount;
}

static __always_inline __u64 *enter_epoch(const struct trace_config *mode, struct file_key *key)
{
    const volatile __u32 *current = &mode->epoch;
#pragma unroll
    for (int attempt = 0; attempt < 2; attempt++) {
        __u32 epoch = *current;
        __u32 slot = epoch % TRACE_EPOCH_SLOTS;
        __u64 *writers = bpf_map_lookup_elem(&active, &slot);
        if (!writers)
            return 0;
        // Registration must precede the second read. A writer that observes a
        // retired epoch after registering never accesses its file entries.
        __sync_fetch_and_add(writers, 1);
        if (*current == epoch) {
            key->epoch = epoch;
            return writers;
        }
        __sync_fetch_and_sub(writers, 1);
    }
    return 0;
}

struct path_walk {
    struct dentry *dentry, *root_dentry;
    struct vfsmount *mount, *root_mount;
    struct file_total *value;
    __u32 position;
    int complete;
};

static long prepend_component(__u32 index, struct path_walk *walk)
{
    (void)index;
    // Relocate kernel members only. The callback context has our own fixed layout.
    struct vfsmount *vfsmount = walk->mount;
    struct dentry *dentry = walk->dentry;
    if (vfsmount == walk->root_mount && dentry == walk->root_dentry) {
        walk->complete = 1;
        return 1;
    }
    if (!dentry || !vfsmount)
        return 1;
    if (dentry == BPF_CORE_READ(vfsmount, mnt_root)) {
        struct mount *current = (void *)vfsmount - bpf_core_field_offset(struct mount, mnt);
        struct mount *parent = BPF_CORE_READ(current, mnt_parent);
        if (!parent || parent == current)
            return 1;
        walk->dentry = BPF_CORE_READ(current, mnt_mountpoint);
        walk->mount = (void *)parent + bpf_core_field_offset(struct mount, mnt);
        return 0;
    }
    struct dentry *parent = BPF_CORE_READ(dentry, d_parent);
    __u32 len = BPF_CORE_READ(dentry, d_name.len);
    __u32 end = walk->position;
    if (!parent || parent == dentry || !len || len > TRACE_COMPONENT_MAX ||
        end >= TRACE_PATH_MAX || end <= len)
        return 1;
    __u64 position = (__u64)end - len - 1;
    // Keep the checked offset intact across LLVM address simplification.
    barrier_var(position);
    position &= TRACE_PATH_MAX - 1;
    if (position >= TRACE_PATH_MAX - 1)
        return 1;
    const unsigned char *name = BPF_CORE_READ(dentry, d_name.name);
    char delimiter = walk->value->path[end];
    long copied = bpf_probe_read_kernel_str(&walk->value->path[position + 1], len + 1, name);
    walk->value->path[end] = delimiter;
    // Names can change concurrently. Copy as a string and discard unstable components.
    if (copied != len + 1 || parent != BPF_CORE_READ(dentry, d_parent) ||
        len != BPF_CORE_READ(dentry, d_name.len) ||
        name != BPF_CORE_READ(dentry, d_name.name))
        return 1;
    walk->value->path[position] = '/';
    walk->position = position;
    walk->dentry = parent;
    return 0;
}

static __always_inline int walk_path(struct file_key *key, struct file_total *value)
{
    struct task_struct *task = (void *)bpf_get_current_task_btf();
    struct fs_struct *fs = BPF_CORE_READ(task, fs);
    struct path_walk walk = {
        .dentry = (void *)(unsigned long)key->dentry,
        .mount = (void *)(unsigned long)key->mount,
        .root_dentry = BPF_CORE_READ(fs, root.dentry),
        .root_mount = BPF_CORE_READ(fs, root.mnt),
        .value = value,
        .position = TRACE_PATH_MAX - 1,
    };
    if (!walk.root_mount || !walk.root_dentry)
        return 0;
    value->path[TRACE_PATH_MAX - 1] = 0;
    bpf_loop(64, prepend_component, &walk, 0);
    if (!walk.complete || walk.position >= TRACE_PATH_MAX - 1)
        return 0;
    value->start = walk.position;
    return 1;
}

static __always_inline void cache_path(struct file *file, struct file_key *key)
{
    if (bpf_map_lookup_elem(&totals, key))
        return;
    __u32 zero = 0;
    struct file_total *value = bpf_map_lookup_elem(&scratch, &zero);
    if (!value)
        return;
    if (bpf_d_path(&file->f_path, value->path, TRACE_PATH_MAX) <= 0 || value->path[0] != '/') {
        count_stage(TRACE_PERMISSION_PATH_FAILED, 1);
        return;
    }
    count_stage(TRACE_PERMISSION_PATH, 1);
    value->start = 0;
    value->bytes = 0;
    bpf_get_current_comm(value->comm, sizeof(value->comm));
    if (!bpf_map_update_elem(&totals, key, value, BPF_NOEXIST))
        count_stage(TRACE_INSERTED, 1);
}

SEC("fentry/security_file_permission")
int BPF_PROG(identify, struct file *file, int mask)
{
    count_stage(TRACE_PERMISSION, 1);
    if (!(mask & 2))
        return 0;
    count_stage(TRACE_WRITE_PERMISSION, 1);
    __u32 zero = 0;
    struct trace_config *mode = bpf_map_lookup_elem(&config, &zero);
    struct file_key key = {};
    if (!mode || !selected(file, mode, &key, 0))
        return 0;
    __u64 *writers = enter_epoch(mode, &key);
    if (writers) {
        cache_path(file, &key);
        __sync_fetch_and_sub(writers, 1);
    }
    return 0;
}

static __always_inline void record_write(struct file_key *key, long result)
{
    struct file_total *value = bpf_map_lookup_elem(&totals, key);
    if (value) {
        __sync_fetch_and_add(&value->bytes, result);
    } else {
        __u32 zero = 0;
        value = bpf_map_lookup_elem(&scratch, &zero);
        if (!value || !walk_path(key, value)) {
            count_stage(TRACE_WALK_FAILED, 1);
            return;
        }
        count_stage(TRACE_WALK_PATH, 1);
        value->bytes = result;
        bpf_get_current_comm(value->comm, sizeof(value->comm));
        if (!bpf_map_update_elem(&totals, key, value, BPF_NOEXIST)) {
            count_stage(TRACE_INSERTED, 1);
        } else {
            value = bpf_map_lookup_elem(&totals, key);
            if (!value) {
                count_stage(TRACE_MAP_FAILED, 1);
                return;
            }
            __sync_fetch_and_add(&value->bytes, result);
        }
    }
    count_stage(TRACE_COUNTED, 1);
    count_stage(TRACE_BYTES, result);
}

static __always_inline int finish(struct file *file, long result, int vfs)
{
    count_stage(vfs ? TRACE_VFS_RETURN : TRACE_BTRFS_RETURN, 1);
    if (result <= 0)
        return 0;
    count_stage(TRACE_POSITIVE_RETURN, 1);
    __u32 zero = 0;
    struct trace_config *mode = bpf_map_lookup_elem(&config, &zero);
    struct file_key key = {};
    if (!mode || !selected(file, mode, &key, vfs))
        return 0;
    __u64 *writers = enter_epoch(mode, &key);
    if (!writers) {
        count_stage(TRACE_EPOCH_FAILED, 1);
        return 0;
    }
    record_write(&key, result);
    __sync_fetch_and_sub(writers, 1);
    return 0;
}

SEC("fexit/vfs_write")
int BPF_PROG(wrote, struct file *file, void *buf, unsigned long count, void *pos, long result)
{
    return finish(file, result, 1);
}

SEC("fexit/vfs_writev")
int BPF_PROG(wrotev, struct file *file, void *vec, unsigned long n, void *pos, int flags, long result)
{
    return finish(file, result, 1);
}

SEC("fexit/btrfs_file_write_iter")
int BPF_PROG(wrote_btrfs, struct kiocb *iocb, void *from, long result)
{
    return finish(BPF_CORE_READ(iocb, ki_filp), result, 0);
}

char LICENSE[] SEC("license") = "GPL";
