/* SPDX-License-Identifier: Apache-2.0 */
/* tickerd - sample daemon used to demonstrate portcedent (see ../README.md). */
#include "tickerd.h"

#include <pthread.h>
#include <sched.h>
#include <unistd.h>
#include <sys/syscall.h>

int worker_start(const char *name, int cpu, void *(*fn)(void *), void *arg)
{
    pthread_t thread;
    pthread_attr_t attr;
    cpu_set_t set;
    int rc;

    pthread_attr_init(&attr);
    if (cpu >= 0) {
        CPU_ZERO(&set);
        CPU_SET(cpu, &set);
        pthread_attr_setaffinity_np(&attr, sizeof set, &set);
    }
    rc = pthread_create(&thread, &attr, fn, arg);
    pthread_attr_destroy(&attr);
    if (rc != 0)
        return -1;
    pthread_setname_np(thread, name);
    pthread_detach(thread);
    return 0;
}

long worker_tid(void)
{
    return syscall(SYS_gettid);
}

int worker_cpu(void)
{
    return sched_getcpu();
}
