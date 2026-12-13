/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tickerd - a deliberately Linux-flavoured sample daemon.
 *
 * It exists to give portcedent something realistic to scan (see ../README.md).
 * Four times a second it takes a reading, keeps it in a ring buffer and sends
 * it to the connected TCP clients.
 */
#include "tickerd.h"
#include "platform.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define RING_BYTES  (4u << 20)
#define MAX_CLIENTS 16

struct daemon {
    struct evloop *loop;
    int listen_fd;
    int clients[MAX_CLIENTS];
    size_t nclients;
    struct sample *ring;
    size_t ring_len;
    size_t head;
    const char *sensor_dir;
};

static uint64_t now_ns(void)
{
    struct timespec ts;

    clock_gettime(TICKERD_CLOCK, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static void drop_client(struct daemon *d, size_t i)
{
    close(d->clients[i]);
    d->clients[i] = d->clients[--d->nclients];
}

static void on_tick(int fd, uint32_t events, void *arg)
{
    struct daemon *d = arg;
    struct sample *s = &d->ring[d->head++ % d->ring_len];
    uint64_t expirations;
    char line[128];
    size_t i;

    (void)events;
    if (read(fd, &expirations, sizeof expirations) != sizeof expirations)
        return;
    s->t_ns = now_ns();
    s->value = (double)fs_rss_kb();
    snprintf(s->source, sizeof s->source, "rss@cpu%d", worker_cpu());
    snprintf(line, sizeof line, "%llu %s %.0f\n", (unsigned long long)s->t_ns,
             s->source, s->value);
    for (i = 0; i < d->nclients;) {
        if (net_send_line(d->clients[i], line) < 0)
            drop_client(d, i);
        else
            i++;
    }
    if (d->head % d->ring_len == 0)
        fs_ring_trim(d->ring, RING_BYTES);
}

static void on_listen(int fd, uint32_t events, void *arg)
{
    struct daemon *d = arg;
    int client = net_accept(fd);

    (void)events;
    if (client < 0)
        return;
    if (d->nclients == MAX_CLIENTS) {
        close(client);
        return;
    }
    d->clients[d->nclients++] = client;
}

static void on_sensors_changed(int fd, uint32_t events, void *arg)
{
    struct daemon *d = arg;
    char buf[4096];

    (void)events;
    while (read(fd, buf, sizeof buf) > 0)
        ;
    fprintf(stderr, "tickerd: %zu sensors in %s\n", fs_count_sensors(d->sensor_dir),
            d->sensor_dir);
}

static void *housekeeping(void *arg)
{
    struct daemon *d = arg;

    for (;;) {
        sleep(60);
        fprintf(stderr, "tickerd: housekeeping on tid %ld, %zu clients\n", worker_tid(),
                d->nclients);
    }
    return NULL;
}

int main(int argc, char **argv)
{
    const char *port = argc > 2 ? argv[2] : "9750";
    struct daemon d;
    int watch_fd;

    memset(&d, 0, sizeof d);
    d.sensor_dir = argc > 1 ? argv[1] : "/sys/class/hwmon";
    crash_install();

    d.ring = fs_ring_alloc(RING_BYTES);
    d.ring_len = RING_BYTES / sizeof *d.ring;
    d.loop = evloop_new();
    d.listen_fd = net_listen(NULL, port);
    if (!d.ring || !d.loop || d.listen_fd < 0) {
        perror("tickerd: startup");
        return EXIT_FAILURE;
    }
    if (fs_is_tmpfs("/run") != 1)
        fprintf(stderr, "tickerd: /run is not a tmpfs, state files will hit the disk\n");

    evloop_add(d.loop, d.listen_fd, on_listen, &d);
    evloop_add_timer(d.loop, 250, on_tick, &d);
    evloop_add_signals(d.loop);
    watch_fd = fs_watch_dir(d.sensor_dir);
    if (watch_fd >= 0)
        evloop_add(d.loop, watch_fd, on_sensors_changed, &d);
    worker_start("tickerd-keeper", 0, housekeeping, &d);

    fprintf(stderr, "tickerd: %zu sensors, serving on port %s\n",
            fs_count_sensors(d.sensor_dir), port);
    evloop_run(d.loop);
    evloop_free(d.loop);
    return EXIT_SUCCESS;
}
