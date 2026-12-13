/* SPDX-License-Identifier: Apache-2.0 */
/* tickerd - sample daemon used to demonstrate portcedent (see ../README.md). */
#include "tickerd.h"
#include "platform.h"

#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/signalfd.h>
#include <sys/timerfd.h>

#define MAX_EVENTS  32
#define MAX_SOURCES 64

struct source {
    int fd;
    ev_callback cb;
    void *arg;
};

struct evloop {
    int epfd;
    int wake_fd;
    int running;
    struct source sources[MAX_SOURCES];
    size_t nsources;
};

static void on_wake(int fd, uint32_t events, void *arg)
{
    uint64_t count;

    (void)events;
    (void)arg;
    while (read(fd, &count, sizeof count) == sizeof count)
        ;
}

static void on_signal(int fd, uint32_t events, void *arg)
{
    struct signalfd_siginfo info;

    (void)events;
    while (read(fd, &info, sizeof info) == sizeof info) {
        if (info.ssi_signo == SIGINT || info.ssi_signo == SIGTERM)
            evloop_stop(arg);
    }
}

struct evloop *evloop_new(void)
{
    struct evloop *loop = calloc(1, sizeof *loop);

    if (!loop)
        return NULL;
    loop->epfd = epoll_create1(EPOLL_CLOEXEC);
    loop->wake_fd = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
    if (loop->epfd < 0 || loop->wake_fd < 0 ||
        evloop_add(loop, loop->wake_fd, on_wake, NULL) < 0) {
        evloop_free(loop);
        return NULL;
    }
    return loop;
}

int evloop_add(struct evloop *loop, int fd, ev_callback cb, void *arg)
{
    struct epoll_event ev;
    struct source *src;

    if (loop->nsources == MAX_SOURCES) {
        errno = ENOSPC;
        return -1;
    }
    src = &loop->sources[loop->nsources];
    src->fd = fd;
    src->cb = cb;
    src->arg = arg;
    memset(&ev, 0, sizeof ev);
    ev.events = EPOLLIN | EPOLLRDHUP;
    ev.data.ptr = src;
    if (epoll_ctl(loop->epfd, EPOLL_CTL_ADD, fd, &ev) < 0)
        return -1;
    loop->nsources++;
    return 0;
}

int evloop_add_timer(struct evloop *loop, unsigned interval_ms, ev_callback cb, void *arg)
{
    struct itimerspec its;
    int fd = timerfd_create(CLOCK_MONOTONIC, TFD_NONBLOCK | TFD_CLOEXEC);

    if (fd < 0)
        return -1;
    its.it_interval.tv_sec = interval_ms / 1000;
    its.it_interval.tv_nsec = (long)(interval_ms % 1000) * 1000000L;
    its.it_value = its.it_interval;
    if (timerfd_settime(fd, 0, &its, NULL) < 0 || evloop_add(loop, fd, cb, arg) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

int evloop_add_signals(struct evloop *loop)
{
    sigset_t mask;
    int fd;

    sigemptyset(&mask);
    sigaddset(&mask, SIGINT);
    sigaddset(&mask, SIGTERM);
    sigaddset(&mask, SIGHUP);
    if (sigprocmask(SIG_BLOCK, &mask, NULL) < 0)
        return -1;
    fd = signalfd(-1, &mask, SFD_NONBLOCK | SFD_CLOEXEC);
    if (fd < 0)
        return -1;
    if (evloop_add(loop, fd, on_signal, loop) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

void evloop_wake(struct evloop *loop)
{
    uint64_t one = 1;
    ssize_t written = write(loop->wake_fd, &one, sizeof one);

    (void)written;
}

int evloop_run(struct evloop *loop)
{
    struct epoll_event events[MAX_EVENTS];

    loop->running = 1;
    while (loop->running) {
        int i, n = epoll_wait(loop->epfd, events, MAX_EVENTS, -1);

        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        for (i = 0; i < n; i++) {
            struct source *src = events[i].data.ptr;

            src->cb(src->fd, events[i].events, src->arg);
        }
    }
    return 0;
}

void evloop_stop(struct evloop *loop)
{
    loop->running = 0;
    evloop_wake(loop);
}

void evloop_free(struct evloop *loop)
{
    size_t i;

    for (i = 0; i < loop->nsources; i++)
        close(loop->sources[i].fd);
    if (loop->epfd >= 0)
        close(loop->epfd);
    free(loop);
}
