#ifndef LUCID_SSD_TRACE_H
#define LUCID_SSD_TRACE_H

#define TRACE_PATH_MAX 4096
#define TRACE_COMPONENT_MAX 255
#define TRACE_MAP_ENTRIES 8192
#define TRACE_EPOCH_SLOTS 2

struct file_key {
    unsigned long long ino, dentry, mount;
    unsigned int dev, pid, epoch, reserved;
};

struct file_total {
    unsigned long long bytes;
    unsigned int start;
    char comm[16];
    // Padding keeps bounded variable-offset component reads within the map value.
    char path[TRACE_PATH_MAX + TRACE_COMPONENT_MAX];
};

struct trace_config {
    unsigned int epoch, btrfs;
};

enum trace_stage {
    TRACE_PERMISSION,
    TRACE_WRITE_PERMISSION,
    TRACE_REGULAR,
    TRACE_BTRFS,
    TRACE_FILTERED,
    TRACE_SELECTED,
    TRACE_PERMISSION_PATH,
    TRACE_PERMISSION_PATH_FAILED,
    TRACE_VFS_RETURN,
    TRACE_BTRFS_RETURN,
    TRACE_POSITIVE_RETURN,
    TRACE_WALK_PATH,
    TRACE_WALK_FAILED,
    TRACE_MAP_FAILED,
    TRACE_COUNTED,
    TRACE_BYTES,
    TRACE_INSERTED,
    TRACE_EPOCH_FAILED,
    TRACE_STAGE_COUNT,
};

#endif
