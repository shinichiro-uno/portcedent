# SPDX-License-Identifier: Apache-2.0
# tickerd - sample daemon used to demonstrate portcedent (see README.md).
CC      ?= cc
CFLAGS  ?= -O2 -g -Wall -Wextra -march=native
CPPFLAGS += -D_GNU_SOURCE -D_FORTIFY_SOURCE=2
LDFLAGS += -rdynamic
LDLIBS  += -lpthread -lrt -ldl

OBJS = src/main.o src/evloop.o src/net.o src/fsutil.o src/threads.o src/crash.o

tickerd: $(OBJS)
	$(CC) $(LDFLAGS) -o $@ $(OBJS) $(LDLIBS)

clean:
	rm -f tickerd $(OBJS)

.PHONY: clean
