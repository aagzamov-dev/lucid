// Embedded fixed-drive probe. The stream is served only over an inherited connected Unix socket.
#define _GNU_SOURCE
#include <bpf/bpf.h>
#include <bpf/btf.h>
#include <bpf/libbpf.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include "ssd_trace.h"
#include <dirent.h>

#define TRACE_PRESSURE_INTERVAL_MS 50
#define TRACE_HIGH_WATERMARK (TRACE_MAP_ENTRIES / 2)

struct drive_check {
    const char *path, *value;
    unsigned int members;
};
#include "probe.h"

// A filesystem UUID can move between devices while a socket remains open.
// Validate each expected member and reject added members before publishing.
static int mapping_valid(void)
{
    for (const struct drive_check *check = drive_checks; check->path; check++) {
        if (check->value) {
            char line[512];
            FILE *file = fopen(check->path, "re");
            if (!file)
                return 0;
            int ok = fgets(line, sizeof(line), file) != NULL;
            fclose(file);
            if (!ok)
                return 0;
            line[strcspn(line, "\r\n")] = 0;
            if (strcmp(line, check->value))
                return 0;
        } else {
            DIR *dir = opendir(check->path);
            if (!dir)
                return 0;
            unsigned int count = 0;
            struct dirent *entry;
            errno = 0;
            while ((entry = readdir(dir)))
                if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, ".."))
                    count++;
            int ok = !errno && count == check->members;
            closedir(dir);
            if (!ok)
                return 0;
        }
    }
    return 1;
}

static const char *const stage_names[TRACE_STAGE_COUNT] = {
    [TRACE_PERMISSION] = "permission",
    [TRACE_WRITE_PERMISSION] = "write_permission",
    [TRACE_REGULAR] = "regular",
    [TRACE_BTRFS] = "btrfs",
    [TRACE_FILTERED] = "filtered",
    [TRACE_SELECTED] = "selected",
    [TRACE_PERMISSION_PATH] = "permission_path",
    [TRACE_PERMISSION_PATH_FAILED] = "permission_path_failed",
    [TRACE_VFS_RETURN] = "vfs_return",
    [TRACE_BTRFS_RETURN] = "btrfs_return",
    [TRACE_POSITIVE_RETURN] = "positive_return",
    [TRACE_WALK_PATH] = "walk_path",
    [TRACE_WALK_FAILED] = "walk_failed",
    [TRACE_MAP_FAILED] = "map_failed",
    [TRACE_COUNTED] = "counted",
    [TRACE_BYTES] = "bytes",
    [TRACE_INSERTED] = "inserted",
    [TRACE_EPOCH_FAILED] = "epoch_failed",
};

static void hex(const char *text, size_t limit)
{
    for (size_t i = 0; i < limit && text[i]; ++i)
        printf("%02x", (unsigned char)text[i]);
}

static int unix_stream(void)
{
    struct sockaddr_un peer;
    socklen_t size = sizeof(peer);
    if (getpeername(STDOUT_FILENO, (struct sockaddr *)&peer, &size) || peer.sun_family != AF_UNIX)
        return 0;
    int type;
    size = sizeof(type);
    if (getsockopt(STDOUT_FILENO, SOL_SOCKET, SO_TYPE, &type, &size) || type != SOCK_STREAM)
        return 0;
    struct timeval timeout = {.tv_sec = 2};
    return !setsockopt(STDOUT_FILENO, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
}

static int btrfs_in_kernel(void)
{
    struct btf *btf = btf__load_vmlinux_btf();
    if (!btf || libbpf_get_error(btf))
        return 0;
    int available = btf__find_by_name_kind(btf, "btrfs_file_write_iter", BTF_KIND_FUNC) > 0;
    btf__free(btf);
    return available;
}

static int wait_for_epoch(int active, unsigned int epoch, unsigned long long *writers, int cpus,
                          struct pollfd *pipe)
{
    unsigned int slot = epoch % TRACE_EPOCH_SLOTS;
    for (;;) {
        if (bpf_map_lookup_elem(active, &slot, writers))
            return -1;
        int cpu = 0;
        while (cpu < cpus && !writers[cpu])
            cpu++;
        if (cpu == cpus)
            return 0;
        int status = poll(pipe, 1, 1);
        if (status)
            return status;
    }
}

static int drain_files(int totals, struct file_key *keys, unsigned int epoch,
                       unsigned long long *drained)
{
    size_t size = 0;
    struct file_key key, previous;
    for (int i = 0; i < TRACE_MAP_ENTRIES; i++) {
        if (bpf_map_get_next_key(totals, i ? &previous : NULL, &key)) {
            if (errno != ENOENT)
                return -1;
            break;
        }
        previous = key;
        if (key.epoch == epoch)
            keys[size++] = key;
    }
    for (size_t i = 0; i < size; i++) {
        struct file_total value;
        if (bpf_map_lookup_and_delete_elem(totals, &keys[i], &value))
            return -1;
        (*drained)++;
        if (!value.bytes || value.start >= TRACE_PATH_MAX || value.path[value.start] != '/')
            continue;
        printf("%u %llu ", keys[i].pid, value.bytes);
        hex(value.comm, sizeof(value.comm));
        putchar(' ');
        hex(value.path + value.start, TRACE_PATH_MAX - value.start);
        putchar('\n');
        if (ferror(stdout))
            return -1;
    }
    return 0;
}

static int emit_stats(int stats, long long elapsed, int stream)
{
    unsigned long long counters[TRACE_STAGE_COUNT];
    for (unsigned int index = 0; index < TRACE_STAGE_COUNT; index++)
        if (bpf_map_lookup_elem(stats, &index, &counters[index]))
            return -1;

    printf("stats");
    for (unsigned int index = 0; index < TRACE_STAGE_COUNT; index++)
        printf(" %s=%llu", stage_names[index], counters[index]);
    if (!stream)
        printf(" incremental=1");
    putchar('\n');
    printf("end %lld %llu\n", elapsed, counters[TRACE_WALK_FAILED] + counters[TRACE_MAP_FAILED] +
           counters[TRACE_EPOCH_FAILED]);
    return fflush(stdout);
}

static long long milliseconds(void)
{
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return time.tv_sec * 1000LL + time.tv_nsec / 1000000;
}

int main(int argc, char **argv)
{
    int check = argc == 2 && !strcmp(argv[1], "--check");
    int stream = argc == 2 && !strcmp(argv[1], "--stream");
    if (argc != 1 && !check && !stream)
        return 1;
    struct pollfd pipe = {.fd = STDOUT_FILENO, .events = stream ? POLLRDHUP : 0};
    if (poll(&pipe, 1, 0) != 0)
        return 125;
    if (!mapping_valid())
        return 1;
    if (stream && !unix_stream())
        return 125;
    if (!check && geteuid())
        return 1;
    if (!check && !stream)
        alarm(70);
    signal(SIGPIPE, SIG_IGN);

    int result = 1;
    struct bpf_object *obj = bpf_object__open_mem(probe, sizeof(probe), NULL);
    if (!obj || libbpf_get_error(obj))
        return 1;
    struct bpf_link *links[4] = {};
    struct file_key *keys = NULL;
    unsigned long long *writers = NULL;
    int n = 0;
    struct bpf_program *optional = bpf_object__find_program_by_name(obj, "wrote_btrfs");
    if (!optional)
        goto done;
    if (check) {
        result = 0;
        goto done;
    }

    struct trace_config mode = {.btrfs = btrfs_in_kernel()};
    if (!mode.btrfs && bpf_program__set_autoload(optional, false))
        goto done;
    if (bpf_object__load(obj))
        goto done;
    int cfg = bpf_object__find_map_fd_by_name(obj, "config");
    int totals = bpf_object__find_map_fd_by_name(obj, "totals");
    int stats = bpf_object__find_map_fd_by_name(obj, "stats");
    int active = bpf_object__find_map_fd_by_name(obj, "active");
    int cpus = libbpf_num_possible_cpus();
    unsigned int zero = 0;
    if (cfg < 0 || totals < 0 || stats < 0 || active < 0 || cpus < 1 ||
        bpf_map_update_elem(cfg, &zero, &mode, BPF_ANY))
        goto done;

    struct bpf_program *program;
    bpf_object__for_each_program(program, obj) {
        if (!bpf_program__autoload(program))
            continue;
        if (poll(&pipe, 1, 0) != 0 || n >= 4)
            goto done;
        struct bpf_link *link = bpf_program__attach(program);
        if (!link || libbpf_get_error(link)) {
            if (program != optional)
                goto done;
            mode.btrfs = 0;
            if (bpf_map_update_elem(cfg, &zero, &mode, BPF_ANY))
                goto done;
        } else {
            links[n++] = link;
        }
    }
    keys = calloc(TRACE_MAP_ENTRIES, sizeof(*keys));
    writers = calloc(cpus, sizeof(*writers));
    if (!keys || !writers)
        goto done;
    puts("ready");
    if (fflush(stdout))
        goto done;
    const int interval = stream ? 30 : 2;
    const long long start = milliseconds();
    unsigned long long drained = 0;
    for (long long due = interval; stream || due <= 60;) {
        long long wait = start + due * 1000LL - milliseconds();
        int timeout = wait < TRACE_PRESSURE_INTERVAL_MS ? (wait > 0 ? (int)wait : 0)
                                                        : TRACE_PRESSURE_INTERVAL_MS;
        int status = poll(&pipe, 1, timeout);
        if (status < 0)
            goto done;
        if (status > 0)
            break;
        int report_due = milliseconds() >= start + due * 1000LL;
        if (!report_due) {
            unsigned int index = TRACE_INSERTED;
            unsigned long long inserted;
            if (bpf_map_lookup_elem(stats, &index, &inserted))
                goto done;
            if (inserted < drained || inserted - drained < TRACE_HIGH_WATERMARK)
                continue;
        }
        // Retire the epoch before collecting it. Only registered writers can
        // still access its entries, and the new epoch continues recording.
        unsigned int epoch = mode.epoch++;
        if (bpf_map_update_elem(cfg, &zero, &mode, BPF_ANY))
            goto done;
        status = wait_for_epoch(active, epoch, writers, cpus, &pipe);
        if (status < 0)
            goto done;
        if (status > 0)
            break;
        if (!mapping_valid() || drain_files(totals, keys, epoch, &drained))
            goto done;
        if (report_due) {
            if (emit_stats(stats, due, stream))
                goto done;
            due += interval;
        } else if (fflush(stdout)) {
            goto done;
        }
    }
    result = 0;

done:
    free(writers);
    free(keys);
    while (n)
        bpf_link__destroy(links[--n]);
    bpf_object__close(obj);
    return result;
}
