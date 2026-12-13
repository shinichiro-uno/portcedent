# SPDX-License-Identifier: Apache-2.0
# tickerd - sample daemon used to demonstrate portcedent (see README.md).
cmake_minimum_required(VERSION 3.16)
project(tickerd C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wall -Wextra -O2 -march=native")
add_definitions(-D_GNU_SOURCE -D_FORTIFY_SOURCE=2)

add_executable(tickerd
  src/main.c
  src/evloop.c
  src/net.c
  src/fsutil.c
  src/threads.c
  src/crash.c)

target_link_libraries(tickerd pthread rt dl)

if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  set_target_properties(tickerd PROPERTIES LINK_FLAGS "-rdynamic -Wl,--as-needed")
endif()

install(TARGETS tickerd RUNTIME DESTINATION bin)
