/* SPDX-License-Identifier: Apache-2.0 */
/* tickerd - sample daemon used to demonstrate portcedent (see ../README.md). */
#ifndef TICKERD_H
#define TICKERD_H

#include <stddef.h>
#include <stdint.h>

struct sample {
    uint64_t t_ns;
    double value;
    char source[32];
};

/* evloop.c */
struct evloop;
typedef void (*ev_callback)(int fd, uint32_t events, void *arg);

struct evloop *evloop_new(void);
int evloop_add(struct evloop *loop, int fd, ev_callback cb, void *arg);
int evloop_add_timer(struct evloop *loop, unsigned interval_ms, ev_callback cb, void *arg);
int evloop_add_signals(struct evloop *loop);
void evloop_wake(struct evloop *loop);
int evloop_run(struct evloop *loop);
void evloop_stop(struct evloop *loop);
void evloop_free(struct evloop *loop);

/* net.c */
int net_listen(const char *host, const char *port);
int net_accept(int listen_fd);
int net_send_file(int sock, const char *path);
int net_send_line(int sock, const char *line);

/* fsutil.c */
size_t fs_count_sensors(const char *dir);
int fs_is_tmpfs(const char *path);
long fs_rss_kb(void);
void *fs_ring_alloc(size_t bytes);
void fs_ring_trim(void *ring, size_t bytes);
int fs_watch_dir(const char *dir);

/* threads.c */
int worker_start(const char *name, int cpu, void *(*fn)(void *), void *arg);
long worker_tid(void);
int worker_cpu(void);

/* crash.c */
void crash_install(void);

#endif /* TICKERD_H */
