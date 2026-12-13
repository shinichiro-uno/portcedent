/* SPDX-License-Identifier: Apache-2.0 */
/* tickerd - sample daemon used to demonstrate portcedent (see ../README.md). */
#include "tickerd.h"
#include "platform.h"

#include <dirent.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <linux/magic.h>
#include <sys/inotify.h>
#include <sys/mman.h>
#include <sys/vfs.h>

size_t fs_count_sensors(const char *dir)
{
    struct dirent *de;
    size_t count = 0;
    DIR *d = opendir(dir);

    if (!d)
        return 0;
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] == '.')
            continue;
        if (de->d_type == DT_DIR || de->d_type == DT_LNK)
            count++;
        else if (de->d_type == DT_REG && strstr(de->d_name, ".sensor"))
            count++;
    }
    closedir(d);
    return count;
}

int fs_is_tmpfs(const char *path)
{
    struct statfs sfs;

    if (statfs(path, &sfs) < 0)
        return -1;
    return sfs.f_type == TMPFS_MAGIC;
}

long fs_rss_kb(void)
{
    char line[256];
    long kb = -1;
    FILE *f = fopen("/proc/self/status", "r");

    if (!f)
        return -1;
    while (fgets(line, sizeof line, f)) {
        if (sscanf(line, "VmRSS: %ld kB", &kb) == 1)
            break;
    }
    fclose(f);
    return kb;
}

void *fs_ring_alloc(size_t bytes)
{
    void *p = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);

    if (p == MAP_FAILED)
        return NULL;
    madvise(p, bytes, MADV_HUGEPAGE);
    return p;
}

void fs_ring_trim(void *ring, size_t bytes)
{
    /* Old samples are dropped: hand the pages back to the kernel. */
    madvise(ring, bytes, MADV_DONTNEED);
}

int fs_watch_dir(const char *dir)
{
    int fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);

    if (fd < 0)
        return -1;
    if (inotify_add_watch(fd, dir, IN_CREATE | IN_DELETE | IN_MOVED_TO) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}
