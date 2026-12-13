# portcedent

**Porting precedents for QNX 8.0.** Point it at C or C++ code that was written for Linux. For
every construct it recognises, it shows how many published QNX ports had to change that same
construct, what they did instead, and a link to the exact lines of each port.

> portcedent is an independent project built for the QNX Global Hackathon (category: Developer
> Tooling & Host Tools). It is not a QNX or BlackBerry product. It is a host tool: it runs on
> your development machine and only reads source code. Nothing was compiled or run on QNX to
> build or test it; [Build and run](#build-and-run) says exactly what was tested.

![The HTML report for the bundled example](docs/report.png)

## Why precedents

A porting checker usually carries a list of rules that its author wrote by hand: "this call is
missing", "use that one instead". portcedent has no such list. What it knows was mined from
what the published QNX ports really changed:

* the 216 patch files of [qnx-ports/build-files](https://github.com/qnx-ports/build-files)
  (the build files of the ports whose results are posted to the QNX Open-Source Dashboard), and
* 236 comparisons of 169 forks in [github.com/qnx-ports](https://github.com/qnx-ports) with
  the upstream repositories they were forked from.

The result is an index of 2,089 constructs (identifiers, headers, platform tests, link
libraries, build flags, paths) from 6,904 distinct change hunks in 233 ported projects. For
each construct it holds how many independent ports changed it, what kind of change they made,
what they used in its place, and links to the lines, pinned to a commit.

So a finding does not say "this is wrong". It says "five ports changed `madvise`; here is what
mimalloc, V8 and the JDK port did", and you decide.

The index is metadata only. No source text of the ported projects is stored in this
repository (their licences differ); the report links to the original lines on GitHub.

## Quick start

Python 3.9 or newer is all you need. There are no dependencies and no build step, and the
tool works offline: the index ships in `portcedent/data/`.

From the root of this repository:

```sh
python3 -m portcedent scan examples/tickerd                      # report in the terminal
python3 -m portcedent scan examples/tickerd --html report.html   # the same as one HTML file
python3 -m portcedent lookup madvise epoll_wait                  # what did ports do with a name?
python3 -m portcedent stats                                      # what is in the index
python3 -m portcedent eval                                       # the measurement shown below
```

Then scan your own tree:

```sh
python3 -m portcedent scan path/to/src --exclude third_party --html report.html
```

`examples/tickerd` is a small Linux-flavoured daemon written for this repository as something
to scan (an `epoll` loop, `eventfd`, `timerfd`, a `backtrace()` crash handler, `/proc` reads,
a CMake file and a Makefile). It is input for the scanner only and has not been compiled.

Optional: `python3 -m pip install .` adds a `portcedent` command.

## What a finding looks like

This is part of [`docs/example-scan.txt`](docs/example-scan.txt), the unedited output of the
first command above:

<!-- excerpt: docs/example-scan.txt -->
```text
portcedent 0.1.0 · porting precedents for QNX 8.0
independent tool, not a QNX or BlackBerry product

  scanned   examples/tickerd  (10 files: 8 C/C++, 2 build; 721 lines)
  index     233 ports, 6904 distinct changes from github.com/qnx-ports (build-files@445c4026df)
  settings  --min-ports 3  --min-confidence 0.50

PRECEDENT  [18 constructs, 24 places]
constructs that at least 3 independent QNX ports changed
────────────────────────────────────────────────────────────────────────────────────────────────────
...
  SA_RESTART                                                               11 ports  ████████░░  83%
  identifier · ports: defined by the port itself for QNX (7 ports), put behind a not-QNX guard
    (4), removed (1)
      src/crash.c:45  sa.sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK;
    precedents (2 of 11 ports)
      asio  include/boost/asio/signal_set_base.hpp  put behind a not-QNX guard
        https://github.com/qnx-ports/build-files/blob/445c4026dfc3abe0b2314355bb974073829e0484/ports/boost/asio_1.82.0_qnx.patch#L9-L14
      webrtc  libevent/signal.c  put behind a not-QNX guard
        https://github.com/qnx-ports/build-files/blob/445c4026dfc3abe0b2314355bb974073829e0484/ports/webrtc/patches/third_party/0001-changes-in-third_party-for-QNX.patch#L728-L732

  <link.h>                                                                  6 ports  ██████████ 100%
  header · ports: put behind a not-QNX guard (6 ports)
  seen in its place: <sys/link.h> (4), <sys/elf.h> (2)
      src/crash.c:11  #include <link.h>
    precedents (2 of 6 ports)
      jdk25u [GPL-2.0]  src/jdk.hotspot.agent/share/native/libsaproc/sadis.c
        put behind a not-QNX guard
        https://github.com/qnx-ports/jdk25u/blob/7f9f8f6b35c22200c6723285cab4ade7eb08d89c/src/jdk.hotspot.agent/share/native/libsaproc/sadis.c#L49-L54
      llvm-project  libunwind/src/AddressSpace.hpp  put behind a not-QNX guard
        https://github.com/qnx-ports/llvm-project/blob/f7cdf311725b02c8e6786f07358b3ddae3569239/libunwind/src/AddressSpace.hpp#L120-L124
...
REFERENCE GAP + PRECEDENT  [4 constructs, 4 places]
in the Linux man-pages, not in the QNX 8.0 C Library Reference index, and changed by a port
────────────────────────────────────────────────────────────────────────────────────────────────────
...
  sched_getcpu()                                                            2 ports  ██████████ 100%
  function call · ports: put behind a not-QNX guard (2 ports)
  seen in its place: SchedGetCpuNum (1)
      src/threads.c:39  return sched_getcpu();
...
REFERENCE GAP  [16 constructs, 17 places]
in the Linux man-pages, not in the QNX 8.0 C Library Reference index
────────────────────────────────────────────────────────────────────────────────────────────────────
...
  epoll_create1()                                                                       no precedent
  function call · appears unchanged in the changes of 1 port · used in QNX-only code by 1 port
      src/evloop.c:61  loop->epfd = epoll_create1(EPOLL_CLOEXEC);
    used in QNX-only code of
      jdk25u  src/java.base/qnx/native/libnio/ch/EPoll.c
        https://github.com/qnx-ports/jdk25u/blob/7f9f8f6b35c22200c6723285cab4ade7eb08d89c/src/java.base/qnx/native/libnio/ch/EPoll.c#L1-L96
    Linux man page  https://man7.org/linux/man-pages/man2/epoll_create1.2.html
...
Summary  45 findings (24 warnings, 21 notes) in 8 of 10 files; 38 constructs
Not reported  1 test in #if chains that already name QNX
Below the thresholds  16 constructs in 17 places (--all shows them)
Reference gap: A missing index entry is a reason to check, not proof that QNX 8.0 lacks it.
Measured on held-out ports at these settings: 2.9% of the lines a port changed are flagged, 0.6% of
  the lines it left alone (portcedent eval).
A finding points at precedents; it is not a verdict. Nothing was compiled or run on QNX.
```

How to read one block:

* **`11 ports`**: eleven independent ported projects changed `SA_RESTART`. Copies of the same
  code (a library vendored into another project, one patch kept for five releases, two QNX
  branches of one fork) count once.
* **`83%`** is the confidence. Take the change hunks of one port in which the construct shows
  up; the confidence is the share of them in which the construct itself was changed, rather
  than left alone next to some other change or used in the port's QNX code. The number shown
  is the average over the ports. A name that ports mostly leave alone gets a low value and is
  not reported.
* **`ports: ...`** says what the ports did, in the nine kinds that the miner tells apart (put
  behind a not-QNX guard, replaced, removed, defined by the port itself for QNX, platform test
  extended so QNX takes the branch, and so on).
* **`seen in its place`** lists names that the ports' added lines use in the same hunks, with
  the number of ports. For `madvise` that is `posix_madvise` (5 ports).
* Then come the places in your tree and the precedents: project, file, kind of change and a
  link pinned to a commit, with the licence GitHub reports for the upstream project if any.

The findings come in three tiers:

| Tier | Heading | Reported when | Level |
|---|---|---|---|
| A | `PRECEDENT` | at least `--min-ports` (default 3) independent ports changed the construct, with a confidence of at least `--min-confidence` (default 0.5) | warning; note if the QNX 8.0 C Library Reference index lists the identifier |
| B | `REFERENCE GAP + PRECEDENT` | a function that the Linux man-pages document and the QNX 8.0 C Library Reference index does not list (or a header whose documented functions are all like that), and at least one port changed it | note |
| C | `REFERENCE GAP` | the same gap, but no port in the index changed it | note |

The epoll block above shows why tier C is only a note. `epoll_create1` has no entry in the
C Library Reference index, yet the JDK port uses it in its QNX-only code, and the report links
to that file. A missing index entry is a reason to check, not proof that QNX 8.0 lacks the
function.

Code that already handles QNX is left alone: lines inside `#ifdef __linux__` or
`#ifndef __QNX__` are not compiled for QNX and are not reported, and neither is a platform
test in an `#if` chain that already has a QNX branch.

## Reports for people and for CI

`--html FILE` writes the report as one self-contained file: no network requests and no
external assets. It has a light and a dark theme, search, tier and kind filters, a chart of
the constructs with a table view, a per-file overview, and a print style sheet. GitHub shows
HTML files as source, so download [`docs/example-report.html`](docs/example-report.html) and
open it in a browser to try it.

![One construct in the dark theme](docs/report-card-dark.png)

`--json FILE` and `--sarif FILE` write the same findings for machines
([`docs/example.json`](docs/example.json), [`docs/example.sarif`](docs/example.sarif)). SARIF
2.1.0 is the format that GitHub code scanning and many editors read. `--fail-on warning` makes
the exit status 1 when there is a tier A warning, so a pipeline can stop on new ones:

```sh
python3 -m portcedent scan src --sarif portcedent.sarif --fail-on warning
```

`lookup` answers the question for one name without scanning anything. This is the start of
[`docs/example-lookup.txt`](docs/example-lookup.txt):

<!-- excerpt: docs/example-lookup.txt -->
```text
madvise  identifier  [precedent]
  changed by 5 ports; appears in the changes of 6 ports; confidence 83% ████████░░
  what ports did: defined by the port itself for QNX (3 ports), put behind a not-QNX guard (1),
    replaced (1)
  ports: executorch, jdk25u, mimalloc, perfetto, v8
  seen in its place: posix_madvise (5), MADV_DONTNEED (3), POSIX_MADV_DONTNEED (3),
    POSIX_MADV_WILLNEED (2)
  reference gap: in the Linux man-pages, no entry in the QNX 8.0 C Library Reference index
  A missing index entry is a reason to check, not proof that QNX 8.0 lacks it.
  Linux man page: https://man7.org/linux/man-pages/man2/madvise.2.html
```

## Measured, not promised

`python3 -m portcedent eval` replays the mined ports. Each of the 212 projects with changed
lines is scored with an index built from the *other* projects only, and the tool is asked
which lines of that project's original code it would flag. The truth is what the port did:
13,397 lines that a port removed, rewrote or put behind a not-QNX guard ("changed lines") and
24,876 lines in the same hunks that it left alone ("quiet lines"). The full output is in
[`docs/evaluation.txt`](docs/evaluation.txt); this is its main table.

<!-- excerpt: docs/evaluation.txt -->
```text
settings  --min-ports 3 --min-confidence 0.50

Tiers at these settings (each project scored with an index built without it)
  tier        recall    recall      site flag rate    lift macro recall
            (strict)     (any)    recall   (quiet)             (strict)
  A             2.2%      2.5%      3.7%      0.5%    5.3x         9.2%
  B             0.1%      0.1%      0.2%      0.0%    3.4x         0.2%
  C             0.2%      0.2%      0.4%      0.1%    4.1x         0.9%
  A+B           2.4%      2.7%      3.9%      0.5%    5.1x         9.4%
  A+B+C         2.6%      2.9%      4.3%      0.6%    5.0x        10.4%

By kind of line, tiers A+B+C (recall = any flagged construct)
  lines              changed    recall         quiet flag rate
  include                474      7.6%          1963      0.9%
  conditional           1099     25.3%           641     13.0%
  code                 10009      0.6%         18124      0.2%
  build                 1815      1.1%          4148      0.4%

Only hunks in which the port names QNX: 4663 changed lines,
  recall 7.3% strict / 7.8% any, flag rate 1.3%
Projects: 212 have changed lines, 82 get at least one strict hit
...
recall (strict)  share of changed lines on which a flagged construct is one that the
                 port changed
recall (any)     share of changed lines on which any construct is flagged
site recall      share of sites (runs of changed lines) with a strict hit
flag rate        share of quiet lines on which any construct is flagged
lift             recall (any) / flag rate
macro recall     recall (strict) per project, averaged over the projects
```

What these numbers say:

* **The signal is real.** A line that a held-out port changed is flagged 5.0x as often as a
  line it left alone (2.9% against 0.6%).
* **The coverage is small.** 97% of the lines that ports changed are not flagged, and the
  strict recall is 2.6%. Most of a port is specific to its project (its own functions, its
  own build system), and no other port can set a precedent for that. portcedent does not
  tell you that code is ready for QNX.
* **It helps most where ports repeat each other**: platform tests (25.3% of the changed `#if`
  lines are flagged, 13.0% of the quiet ones) and includes (7.6% against 0.9%). For ordinary
  code lines it is 0.6% against 0.2%.
* 82 of the 212 held-out projects get at least one strict hit.

What they do not say:

* The two defaults (`--min-ports 3`, `--min-confidence 0.5`) were chosen while looking at this
  same measurement, so the default row is not an independent test of them. `eval` prints the
  whole grid of thresholds so that the choice can be judged.
* Quiet lines are the lines around a change, not whole files. The flag rate over whole files
  was not measured, and it is not a false-positive rate: a line that a port left alone is not
  proven to be fine on QNX, and a changed line is not proven to have needed the change.
* The replay sees hunks, not trees. It cannot see a QNX branch that sits outside the hunk, and
  the scanner's filters for names and headers defined in the scanned tree take no part in it.
* Nothing was compiled or run on QNX. The measurement only asks whether the tool points at the
  lines that the published ports changed.

## Evidence of QNX use

portcedent is a host-based developer tool. Its connection to QNX 8.0 is its data and its
analysis, and each part can be checked in this repository:

| What | Where | How to check |
|---|---|---|
| The index is built from QNX ports only | `portcedent/data/index.json`: `"target": "QNX 8.0"`, 203 sources, every one a repository of `github.com/qnx-ports` pinned to a commit, 2,321 links to lines in those ports | `python3 -m portcedent stats`, `tests/test_shipped_data.py` |
| Names from the QNX 8.0 documentation | `portcedent/data/qnx80_libref.json`: 2,139 names from the alphabetical index of the QNX OS 8.0 C Library Reference, each with the address of its page; read by `portcedent/libref.py` | `python3 -m portcedent lookup printf` prints the QNX 8.0 page |
| A model of a QNX build | `portcedent/cpp.py` evaluates `#if` chains for a target where `__QNX__` and `__QNXNTO__` are defined and `__linux__`, `__GLIBC__` and the like are not, so that code already excluded for QNX is not reported | `tests/test_cpp.py` |
| What a port did, relative to QNX | `portcedent/evidence.py` (`CHANGE_KINDS`, `analyse_file`) classifies each mined hunk: put behind a not-QNX guard, replaced, defined for QNX, QNX branch added, and so on | `tests/test_evidence.py` |
| Output for software that targets QNX 8.0 | `docs/example-scan.txt`, `docs/example-report.html`, `docs/example.json`, `docs/example.sarif` (rules tagged `qnx-8.0`) | `python3 -m portcedent scan examples/tickerd`; `tests/test_docs.py` fails if the files are stale |
| A measurement on real QNX ports | `portcedent/evaluate.py`, `portcedent/data/eval.json.gz`, `docs/evaluation.txt` | `python3 -m portcedent eval` |

Are the mined ports ports to QNX 8.0? In `qnx-ports/build-files` at commit
`445c4026dfc3abe0b2314355bb974073829e0484`, 152 ports have a README, and 149 of them name the
SDP 8.0 environment (most often as `source ~/qnx800/qnxsdp-env.sh`). 57 of the 149 also name
SDP 7.1, and three name no version. On a checkout of that commit:

```sh
ls ports/*/README.md | wc -l                                                  # 152
grep -liE 'qnx800|(QNX|SDP)[ -]*(SDP[ -]*)?8\.0' ports/*/README.md | wc -l    # 149
grep -liE 'qnx710|(QNX|SDP)[ -]*(SDP[ -]*)?7\.1' ports/*/README.md | wc -l    # 57
```

The tool does not tell changes that only SDP 7.1 needed from the others, and the forks have
no such README to count.

What is not here: no QNX SDP was installed, no QNX toolchain was run, and there is no QNX
source code, header, library or system image in this repository.

## Build and run

| | |
|---|---|
| QNX version | QNX OS 8.0 (SDP 8.0). It is the target that the analysis is about. |
| Target (hardware or QEMU) | None. portcedent runs on the host and never on a QNX target, so it needs neither hardware nor QEMU. |
| Toolchain | None. No compiler is invoked and no QNX SDP is needed. The tool reads source text with Python 3.9 or newer, standard library only. |
| Host | Any system with Python 3.9 or newer. It was developed and tested on macOS; Linux is what the CI workflow runs; Windows has not been tried. |

Nothing was compiled or run on QNX, neither the tool nor the example nor the code of the
mined ports.

There is no build step:

```sh
python3 --version                              # 3.9 or newer
python3 -m unittest discover -s tests          # 185 tests
python3 -m portcedent scan examples/tickerd
python3 -m portcedent scan path/to/src --html report.html
```

Tested on macOS 26 (arm64) with Python 3.9.6 and Python 3.14.4. The workflow in
`.github/workflows/ci.yml` runs the tests, the example scan, the evaluation and a
`pip install .` on Ubuntu (Python 3.9, 3.12, 3.14) and on macOS. Before the first push the
suite had only ever run on macOS, so the Actions tab is the place to see the Linux result.

### Rebuilding the index

The shipped index can be rebuilt from the public sources:

```sh
python3 -m portcedent fetch --cache .portcedent-cache   # read-only download, about 25 MB
python3 -m portcedent mine --cache .portcedent-cache    # rewrites portcedent/data/
```

`fetch` needs network access and either the GitHub CLI (`gh`, logged in) or a `GITHUB_TOKEN`,
because the fork comparisons take more API requests than GitHub allows anonymously. The
download is treated as untrusted input: it is parsed as text and never executed. The index
changes when the ports change, so a rebuild will not give the same numbers as above.

## How it works

1. **fetch** downloads the patch files of `qnx-ports/build-files`, compares every fork in the
   organisation with its upstream through the GitHub compare API, and reads the two name
   lists (the QNX 8.0 C Library Reference index and the Linux man-pages).
2. **mine** parses each diff hunk of a C, C++ or build file. Both sides are lexed (comments
   and strings are not code) and run through a small preprocessor model that knows which
   lines a QNX build compiles. That tells what the port removed, replaced or put behind a
   not-QNX guard, what it added for QNX, and what it left alone.
3. The **index** keeps, per construct, the ports that changed it, the kinds of change, the
   confidence, the names seen in its place and up to eight links. Vendored copies and
   repeated patches are folded into one project first.
4. **scan** runs the same lexer and preprocessor model over your tree, looks up every
   construct on a line that a QNX build would compile, and applies one rule
   (`tier_of` in `portcedent/index.py`) to decide what is reported.
5. **eval** applies that same rule to each project with an index built without it.

The only knowledge about QNX that was written by hand is the list of compiler macros that
identify a platform, in `portcedent/cpp.py`. Everything else is counted from the ports.

## Limitations

* A precedent is not a verdict. A construct that many ports changed may be fine in your code,
  and code without any finding may still fail to build or behave differently on QNX.
* Coverage is small, as measured above.
* It is not a compiler. Macros are not expanded, includes are not followed and there are no
  types, so a call hidden behind a macro is not seen.
* The reference gap compares two public name lists. A function can exist on QNX 8.0 without an
  entry in the C Library Reference index (it may live in another library), and a documented
  function can still behave differently. The Linux list is the man-pages snapshot of
  2021-09-01, so newer Linux calls are missing from it.
* The index is a snapshot: `qnx-ports/build-files` of 2026-12-11 and the forks as they were on
  2026-12-13.
* Some ports serve SDP 7.1 as well as 8.0 and the tool does not separate them.
* Licences are shown as GitHub reports them for the upstream repository, and for many
  projects it reports none.
* The project name of a precedent is derived from repository and patch names. For a patch
  that touches a vendored library it can be the name of the embedding project.
* Only C and C++ sources and the common build files (CMake, Make, Autotools, Meson, GN,
  Bazel, qmake and a few more) are read.

## Repository layout

```text
portcedent/            the tool (Python 3.9+, standard library only)
  cli.py               commands: scan, lookup, stats, eval, fetch, mine
  clex.py, cpp.py      C/C++ lexer; preprocessor model of a QNX build
  diffparse.py         unified diffs and GitHub compare patches
  constructs.py        constructs on a line of C/C++ or of a build file
  evidence.py          what a port did in one hunk
  fetch.py, mine.py    read-only download; from the download to the evidence
  index.py             counts, confidence, the tier rule, the shipped index
  libref.py            the two name lists
  scan.py              scanning a tree
  report.py            text, JSON and SARIF output
  htmlreport.py        the HTML report
  evaluate.py          the leave-one-project-out measurement
  data/                index.json, qnx80_libref.json, linux_manpages.json, eval.json.gz
tests/                 unit tests (unittest)
examples/tickerd/      sample input for the scanner
docs/                  outputs of the commands above, kept current by tests/test_docs.py
.github/workflows/     CI
```

## Tests

```sh
python3 -m unittest discover -s tests
```

185 tests. They cover the lexer, the preprocessor model, diff parsing, mining, the index, the
scanner, the reports and the command line. They also check the shipped data (no source text,
every source in `github.com/qnx-ports`, every link pinned to a commit) and that the files in
`docs/` and the excerpts in this README are what the tool prints today.

## Data sources and licence

portcedent is licensed under the Apache License 2.0 (see `LICENSE`). `NOTICE` lists the data
sources:

* public repositories of [github.com/qnx-ports](https://github.com/qnx-ports): names, counts,
  paths, line numbers, commit identifiers and links only;
* the alphabetical index of the
  [QNX OS 8.0 C Library Reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/lib-a.html):
  names and page addresses only;
* the [Linux man-pages](https://www.kernel.org/doc/man-pages/) project: function and header
  names only.

The linked code stays under the licence of its own project. QNX and BlackBerry are trademarks
of BlackBerry Limited and are used here only to say what the tool is for.

## AI assistance

This project was built with AI assistance: the code, the tests, the documentation and the
demo video were written with an AI coding assistant.
