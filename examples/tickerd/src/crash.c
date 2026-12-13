/* SPDX-License-Identifier: Apache-2.0 */
/* tickerd - sample daemon used to demonstrate portcedent (see ../README.md). */
#include "tickerd.h"
#include "platform.h"

#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <execinfo.h>
#include <link.h>
#include <sys/auxv.h>
#include <sys/prctl.h>

static int print_module(struct dl_phdr_info *info, size_t size, void *data)
{
    (void)size;
    (void)data;
    dprintf(STDERR_FILENO, "  %s @ %p\n", info->dlpi_name, (void *)info->dlpi_addr);
    return 0;
}

static void on_crash(int sig, siginfo_t *si, void *ctx)
{
    void *frames[48];
    int depth;

    (void)ctx;
    dprintf(STDERR_FILENO, "tickerd: fatal signal %d at %p\n", sig, si->si_addr);
    depth = backtrace(frames, 48);
    backtrace_symbols_fd(frames, depth, STDERR_FILENO);
    dl_iterate_phdr(print_module, NULL);
    signal(sig, SIG_DFL);
    raise(sig);
}

void crash_install(void)
{
    struct sigaction sa;
    char exe[256];
    ssize_t len;

    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = on_crash;
    sa.sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGSEGV, &sa, NULL);
    sigaction(SIGBUS, &sa, NULL);
    sigaction(SIGABRT, &sa, NULL);

    prctl(PR_SET_NAME, "tickerd", 0, 0, 0);
    prctl(PR_SET_DUMPABLE, 1, 0, 0, 0);

    len = readlink(TICKERD_SELF_EXE, exe, sizeof exe - 1);
    if (len > 0) {
        exe[len] = '\0';
        fprintf(stderr, "tickerd: %s, page size %lu, hwcap %#lx\n", exe,
                getauxval(AT_PAGESZ), getauxval(AT_HWCAP));
    }
}
