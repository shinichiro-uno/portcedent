/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tickerd - sample daemon used to demonstrate portcedent (see ../README.md).
 * Platform glue: written for Linux first, with a partial macOS fallback.
 */
#ifndef TICKERD_PLATFORM_H
#define TICKERD_PLATFORM_H

#if defined(__linux__)
#  define TICKERD_HAVE_EPOLL 1
#  define TICKERD_HAVE_PROCFS 1
#  define TICKERD_SELF_EXE "/proc/self/exe"
#elif defined(__APPLE__)
#  define TICKERD_HAVE_KQUEUE 1
#  define TICKERD_SELF_EXE NULL
#else
#  error "tickerd: unsupported platform"
#endif

/* Clock choice: this chain already has a QNX branch. */
#if defined(__QNXNTO__)
#  define TICKERD_CLOCK CLOCK_MONOTONIC
#elif defined(__linux__)
#  define TICKERD_CLOCK CLOCK_MONOTONIC_RAW
#else
#  define TICKERD_CLOCK CLOCK_MONOTONIC
#endif

#if defined(__GLIBC__)
#  define TICKERD_HAVE_BACKTRACE 1
#endif

#endif /* TICKERD_PLATFORM_H */
