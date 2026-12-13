# tickerd (sample input)

`tickerd` is a small, deliberately Linux-flavoured daemon written for this
repository so that `portcedent` has something realistic to scan: an `epoll`
event loop with `eventfd`, `timerfd` and `signalfd`, a crash handler built on
`backtrace()`, `/proc` lookups, `madvise()`, `sendfile()`, CPU affinity calls
and a CMake file and a Makefile with Linux-only flags.

It is input for the scanner and nothing more:

* it was written from scratch for this repository and is not taken from any of
  the projects in the precedent index;
* it has **not** been compiled or run, neither on Linux nor on QNX;
* it is not a port and not an example of how to write code for QNX.

From the repository root:

```sh
python3 -m portcedent scan examples/tickerd
python3 -m portcedent scan examples/tickerd --html report.html
```

The output of the first command is kept in
[`docs/example-scan.txt`](../../docs/example-scan.txt), the report of the
second in [`docs/example-report.html`](../../docs/example-report.html).
