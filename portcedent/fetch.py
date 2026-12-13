# SPDX-License-Identifier: Apache-2.0
"""Read-only download of the public data that ``portcedent mine`` learns from.

Two sources, both public repositories of the ``qnx-ports`` GitHub organisation:

1. ``qnx-ports/build-files``: the ``*.patch`` files that the maintainers of
   the ports apply to upstream projects when they build them for QNX.
2. Every fork in the organisation, compared with its upstream parent through
   the GitHub *compare* API (``parent:base...fork:qnx_branch``).

Everything is written to a cache directory that the caller chooses.  Nothing
that is downloaded is ever executed: patches and API responses are only parsed
as text.  The cache holds upstream source fragments (inside the patches), so it
is *not* meant to be committed; ``portcedent mine`` turns it into a
metadata-only index.

Network access uses the GitHub CLI (``gh api``) when it is installed and
logged in, otherwise ``urllib`` with the token found in ``GITHUB_TOKEN`` or
``GH_TOKEN`` (unauthenticated requests are limited to 60 per hour by GitHub,
which is not enough for a full run).
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request

ORG = "qnx-ports"
BUILD_FILES = "build-files"
API = "https://api.github.com"
USER_AGENT = "portcedent-miner"

# File kinds we learn from.  Everything else in a diff is only counted.
C_EXTS = (".c", ".h", ".cc", ".cpp", ".cxx", ".c++", ".hpp", ".hh", ".hxx", ".h++",
          ".inl", ".ipp", ".tcc", ".inc", ".def")
BUILD_NAMES = ("cmakelists.txt", "makefile", "gnumakefile", "makefile.am", "makefile.in",
               "configure.ac", "configure.in", "meson.build", "meson_options.txt",
               "build.gn", "build", "build.bazel", "workspace", "sconstruct", "sconscript",
               "wscript", "setup.py", "jamroot", "jamfile", "jamfile.v2", "conanfile.py",
               "common.mk", "android.bp", "configure")
BUILD_EXTS = (".cmake", ".mk", ".mak", ".m4", ".gn", ".gni", ".bzl", ".pro", ".pri",
              ".gyp", ".gypi", ".jam", ".am", ".ac", ".bazel")
TEMPLATE_SUFFIXES = (".in", ".cmake", ".cmakein", ".meson", ".tmpl", ".template")


def file_kind(path):
    """Classify a path as ``"c"``, ``"build"`` or ``None`` (not analysed)."""
    name = path.rsplit("/", 1)[-1].lower()
    if name in BUILD_NAMES:
        return "build"
    for ext in BUILD_EXTS:
        if name.endswith(ext):
            # foo.h.cmake / config.h.in style templates are C headers
            stem = name[: -len(ext)]
            if stem.endswith(C_EXTS):
                return "c"
            return "build"
    for ext in C_EXTS:
        if name.endswith(ext):
            return "c"
    for suf in TEMPLATE_SUFFIXES:
        if name.endswith(suf):
            stem = name[: -len(suf)]
            if stem.endswith(C_EXTS):
                return "c"
            if stem in BUILD_NAMES or stem.endswith(BUILD_EXTS):
                return "build"
    return None


class FetchError(RuntimeError):
    pass


class GitHub:
    """Minimal read-only GitHub REST client (GET only)."""

    def __init__(self, log=None, pause=0.05):
        self.log = log or (lambda msg: None)
        self.pause = pause
        self.calls = 0
        self.gh = shutil.which("gh")
        self.token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not self.gh and not self.token:
            self.log("warning: neither `gh` nor GITHUB_TOKEN found; GitHub allows only "
                     "60 unauthenticated requests per hour")

    # -- low level -----------------------------------------------------
    def _get_gh(self, path, accept):
        cmd = [self.gh, "api", "-X", "GET", "-H", "Accept: " + accept, path]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode == 0:
            return 200, proc.stdout
        err = proc.stderr.decode("utf-8", "replace")
        m = re.search(r"\(HTTP (\d{3})\)", err)
        status = int(m.group(1)) if m else 0
        return status, (proc.stdout or err.encode("utf-8"))

    def _get_urllib(self, path, accept):
        url = path if path.startswith("http") else API + "/" + path.lstrip("/")
        headers = {"Accept": accept, "User-Agent": USER_AGENT,
                   "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except urllib.error.URLError as exc:
            return 0, str(exc).encode("utf-8")

    def get_raw(self, path, accept="application/vnd.github+json", ok_missing=False):
        """GET ``path`` (relative to the API root); return bytes or None on 404."""
        last = None
        for attempt in range(5):
            self.calls += 1
            if self.gh:
                status, body = self._get_gh(path, accept)
            else:
                status, body = self._get_urllib(path, accept)
            if status == 200:
                if self.pause:
                    time.sleep(self.pause)
                return body
            text = body.decode("utf-8", "replace")[:300] if body else ""
            last = "HTTP %s for %s: %s" % (status, path, text.replace("\n", " "))
            if status in (404, 422, 451, 409) and ok_missing:
                return None
            if status in (403, 429) and "rate limit" in text.lower():
                self.log("rate limited; sleeping 60 s")
                time.sleep(60)
                continue
            if status in (0, 500, 502, 503, 504):
                time.sleep(2 + 3 * attempt)
                continue
            break
        raise FetchError(last or "request failed: " + path)

    def get_json(self, path, ok_missing=False):
        body = self.get_raw(path, ok_missing=ok_missing)
        if body is None:
            return None
        return json.loads(body.decode("utf-8", "replace"))

    def get_pages(self, path, per_page=100, limit_pages=50):
        out = []
        sep = "&" if "?" in path else "?"
        for page in range(1, limit_pages + 1):
            chunk = self.get_json("%s%sper_page=%d&page=%d" % (path, sep, per_page, page))
            if not chunk:
                break
            out.extend(chunk)
            if len(chunk) < per_page:
                break
        return out


# ----------------------------------------------------------------------
# cache helpers
# ----------------------------------------------------------------------
def _write_json_gz(path, obj):
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, path)


def read_json_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def _safe_name(text):
    return re.sub(r"[^A-Za-z0-9._+-]", "_", text)


# ----------------------------------------------------------------------
# source 1: build-files patches
# ----------------------------------------------------------------------
def fetch_build_files(gh, cache_dir, sha=None, log=None):
    """Download ``qnx-ports/build-files`` at one commit and keep its patches.

    Returns the manifest dict (also written to ``build-files/manifest.json``).
    """
    log = log or (lambda msg: None)
    out_dir = os.path.join(cache_dir, "build-files")
    manifest_path = os.path.join(out_dir, "manifest.json")
    if os.path.exists(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
        if sha is None or manifest.get("sha") == sha:
            log("build-files: cached at %s (%d patches)" % (manifest["sha"][:10], len(manifest["patches"])))
            return manifest
    if sha is None:
        head = gh.get_json("repos/%s/%s/commits/HEAD" % (ORG, BUILD_FILES))
        sha = head["sha"]
    log("build-files: downloading tarball at %s" % sha[:10])
    blob = gh.get_raw("repos/%s/%s/tarball/%s" % (ORG, BUILD_FILES, sha))
    patch_root = os.path.join(out_dir, "patches")
    if os.path.isdir(patch_root):
        shutil.rmtree(patch_root)
    os.makedirs(patch_root, exist_ok=True)
    patches = []
    others = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        for member in tar:
            if not member.isfile():
                continue
            # strip the "<owner>-<repo>-<sha>/" prefix
            rel = member.name.split("/", 1)[1] if "/" in member.name else member.name
            parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
            rel = "/".join(parts)
            if not (rel.endswith(".patch") or rel.endswith(".diff")):
                others += 1
                continue
            if member.size > 64 * 1024 * 1024:
                continue
            fobj = tar.extractfile(member)
            if fobj is None:
                continue
            data = fobj.read()
            local = os.path.join(patch_root, *[_safe_name(p) for p in parts])
            os.makedirs(os.path.dirname(local), exist_ok=True)
            with open(local, "wb") as fh:
                fh.write(data)
            patches.append({"path": rel, "local": os.path.relpath(local, out_dir), "size": len(data)})
    patches.sort(key=lambda p: p["path"])
    manifest = {"repo": "%s/%s" % (ORG, BUILD_FILES), "sha": sha, "patches": patches,
                "other_files": others}
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    log("build-files: %d patch files, %.1f MB" % (len(patches), sum(p["size"] for p in patches) / 1e6))
    return manifest


# ----------------------------------------------------------------------
# source 2: forks compared with their upstream parent
# ----------------------------------------------------------------------
def fetch_org_repos(gh, cache_dir, log=None):
    path = os.path.join(cache_dir, "org_repos.json.gz")
    if os.path.exists(path):
        return read_json_gz(path)
    repos = gh.get_pages("orgs/%s/repos?type=all&sort=full_name" % ORG)
    slim = []
    for r in repos:
        slim.append({
            "name": r["name"], "fork": bool(r.get("fork")), "default_branch": r.get("default_branch"),
            "license": (r.get("license") or {}).get("spdx_id"), "language": r.get("language"),
            "size_kb": r.get("size"), "pushed_at": r.get("pushed_at"), "archived": r.get("archived"),
        })
    _write_json_gz(path, slim)
    if log:
        log("org: %d repositories, %d forks" % (len(slim), sum(1 for r in slim if r["fork"])))
    return slim


# Branch names that mark QNX work.  "nto" must stand alone: a plain substring
# test would also match upstream branches such as "print-operation".
_QNX_BRANCH = re.compile(r"qnx|sdp[-_]?[78]|(?<![a-z])nto(?![a-z])", re.I)
_VERSION = re.compile(r"\d+(?:[._]\d+)+")
_SHA = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")

# A comparison is "tight" when the QNX branch sits a few commits on top of an
# upstream ref, so that the diff is the port and nothing else.
TIGHT_MAX_AHEAD = 150


def _base_candidates(branch, parent_default):
    """Refs of the parent repository that the QNX branch is probably based on."""
    cands = []
    m = re.match(r"(?i)^qnx(?:[-_/.]?sdp)?(?:[-_/.]?8(?:\.0)?(?=[-_/]))?[-_/.]*(.+)$", branch)
    suffix = m.group(1) if m else ""
    suffix = re.sub(r"(?i)[-_/.]?qnx.*$", "", suffix)
    if suffix:
        variants = [suffix]
        if suffix[:1] in "vV" and suffix[1:2].isdigit():
            variants.append(suffix[1:])
        elif suffix[:1].isdigit():
            variants.append("v" + suffix)
            variants.append("release-" + suffix)
            variants.append("release/" + suffix)
            variants.append("V" + suffix)
        for v in variants:
            if v not in cands:
                cands.append(v)
    for sha in _SHA.findall(branch):
        if sha not in cands:
            cands.insert(0, sha)      # some branches carry their base commit in the name
    if parent_default and parent_default not in cands:
        cands.append(parent_default)
    return cands


def is_tight(comparison):
    """True when a cached comparison is small enough to be "just the port"."""
    return ((comparison.get("ahead_by") or 0) <= TIGHT_MAX_AHEAD
            and not comparison.get("files_truncated"))


def _tag_candidates(gh, parent_full_name, repo_name, branch, limit=8):
    """Upstream tags whose name starts like the version in the branch name."""
    m = _VERSION.search(branch)
    if not m:
        return []
    ver = m.group(0)
    prefixes = []
    for v in (ver, ver.replace("_", "."), ver.replace(".", "_")):
        for pre in ("", "v", "release-", "release_", repo_name + "-", repo_name.lower() + "-",
                    repo_name + "_", "V", "rel-", "REL_", "version-", "boost-", "curl-", "n"):
            if pre + v not in prefixes:
                prefixes.append(pre + v)
    tags = []
    for prefix in prefixes:
        refs = gh.get_json("repos/%s/git/matching-refs/tags/%s"
                           % (parent_full_name, urllib.parse.quote(prefix, safe="")), ok_missing=True)
        for ref in refs or []:
            name = ref.get("ref", "")
            if name.startswith("refs/tags/"):
                name = name[len("refs/tags/"):]
                if name not in tags:
                    tags.append(name)
        if len(tags) >= limit:
            break
    # shortest names first: "v5.4.6" before "v5.4.6-rc1"
    tags.sort(key=lambda t: (len(t), t))
    return tags[:limit]


def _slim_files(files):
    kept, skipped = [], 0
    for f in files:
        name = f.get("filename") or ""
        kind = file_kind(name)
        patch = f.get("patch")
        if kind is None or not patch:
            skipped += 1
            continue
        kept.append({"filename": name, "status": f.get("status"), "kind": kind,
                     "additions": f.get("additions"), "deletions": f.get("deletions"),
                     "previous_filename": f.get("previous_filename"), "patch": patch})
    return kept, skipped


def fetch_fork(gh, cache_dir, name, log=None, max_branches=2):
    """Fetch metadata and upstream-vs-QNX-branch comparisons for one fork."""
    log = log or (lambda msg: None)
    fork_dir = os.path.join(cache_dir, "forks")
    os.makedirs(fork_dir, exist_ok=True)
    out_path = os.path.join(fork_dir, _safe_name(name) + ".json.gz")
    if os.path.exists(out_path):
        return read_json_gz(out_path)
    meta = gh.get_json("repos/%s/%s" % (ORG, name), ok_missing=True)
    record = {"name": name, "comparisons": [], "error": None}
    if not meta or not meta.get("fork") or not meta.get("parent"):
        record["error"] = "not a fork or no parent"
        _write_json_gz(out_path, record)
        return record
    parent = meta["parent"]
    record.update({
        "parent": parent["full_name"], "parent_default_branch": parent.get("default_branch"),
        "parent_html_url": parent.get("html_url"),
        "source": (meta.get("source") or {}).get("full_name"),
        "license": (meta.get("license") or {}).get("spdx_id") or (parent.get("license") or {}).get("spdx_id"),
        "default_branch": meta.get("default_branch"), "pushed_at": meta.get("pushed_at"),
        "description": parent.get("description"),
    })
    branches = [b["name"] for b in gh.get_pages("repos/%s/%s/branches" % (ORG, name), limit_pages=5)]
    qnx_branches = [b for b in branches if _QNX_BRANCH.search(b)]
    chosen = []
    if meta.get("default_branch") in qnx_branches:
        chosen.append(meta["default_branch"])
    for b in sorted(qnx_branches, reverse=True):
        if len(chosen) >= max_branches:
            break
        if b not in chosen:
            chosen.append(b)
    if not chosen and meta.get("default_branch"):
        chosen.append(meta["default_branch"])
    record["branches_total"] = len(branches)
    record["qnx_branches"] = qnx_branches[:50]
    powner, prepo = parent["full_name"].split("/", 1)
    for branch in chosen:
        best = None
        tried = set()

        def try_bases(bases):
            nonlocal best
            for base in bases:
                if base in tried:
                    continue
                tried.add(base)
                basehead = "%s:%s:%s...%s" % (powner, prepo, base, branch)
                path = "repos/%s/%s/compare/%s?per_page=100" % (
                    ORG, name, urllib.parse.quote(basehead, safe=":."))
                try:
                    cmp_ = gh.get_json(path, ok_missing=True)
                except FetchError as exc:
                    log("  %s: compare %s failed: %s" % (name, base, str(exc)[:120]))
                    continue
                if not cmp_ or "files" not in cmp_:
                    continue
                ahead = cmp_.get("ahead_by") or 0
                if ahead <= 0:
                    continue
                if best is None or ahead < best[0]:
                    best = (ahead, base, cmp_)
                if ahead <= 60 and len(cmp_.get("files") or []) < 300:
                    return True   # tight enough; do not spend more calls
            return False

        if not try_bases(_base_candidates(branch, parent.get("default_branch"))):
            # nothing tight yet: look for upstream tags that match the version in the name
            try:
                try_bases(_tag_candidates(gh, parent["full_name"], name, branch))
            except FetchError as exc:
                log("  %s: tag lookup failed: %s" % (name, str(exc)[:120]))
        if best is None:
            record["comparisons"].append({"branch": branch, "error": "no usable base / not ahead"})
            continue
        ahead, base, cmp_ = best
        files = cmp_.get("files") or []
        kept, skipped = _slim_files(files)
        commits = cmp_.get("commits") or []
        head_sha = commits[-1]["sha"] if commits else None
        if head_sha is None or (cmp_.get("total_commits") or 0) > len(commits):
            ref = gh.get_json("repos/%s/%s/commits/%s" % (ORG, name, urllib.parse.quote(branch, safe="")),
                              ok_missing=True)
            if ref:
                head_sha = ref["sha"]
        record["comparisons"].append({
            "branch": branch, "base_ref": base, "ahead_by": ahead, "behind_by": cmp_.get("behind_by"),
            "total_commits": cmp_.get("total_commits"),
            "merge_base": (cmp_.get("merge_base_commit") or {}).get("sha"),
            "head": head_sha, "files_listed": len(files), "files_truncated": len(files) >= 300,
            "files_skipped": skipped, "files": kept,
        })
    _write_json_gz(out_path, record)
    return record


# ----------------------------------------------------------------------
# the two public name lists (see portcedent.libref)
# ----------------------------------------------------------------------
QNX_LIBREF_TOPIC = "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/"
MAN_PAGES_REPO = "mkerrisk/man-pages"
MAN_PAGES_COMMIT = "ae6b221882ce71ba82fcdbe02419a225111502f0"     # 2021-09-01, after release 5.13


def refs_paths(cache_dir):
    """``(directory of the QNX index pages, path of the man-pages archive)``."""
    base = os.path.join(cache_dir, "refs")
    return (os.path.join(base, "qnx80-libref"),
            os.path.join(base, "man-pages-%s.tar.gz" % MAN_PAGES_COMMIT[:12]))


def fetch_references(cache_dir, log=None, gh=None):
    """Download what the name lists are built from; safe to re-run.

    * the 26 alphabetical index pages of the QNX OS 8.0 C Library Reference
      (``lib-a.html`` ... ``lib-z.html``) from www.qnx.com, and
    * a source archive of the Linux man-pages project at a pinned commit.

    Both are only read later (names and links are extracted); the archive is
    never unpacked to disk.
    """
    log = log or (lambda msg: None)
    qnx_dir, tar_path = refs_paths(cache_dir)
    os.makedirs(qnx_dir, exist_ok=True)
    fetched = 0
    for letter in "abcdefghijklmnopqrstuvwxyz":
        path = os.path.join(qnx_dir, "lib-%s.html" % letter)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            continue
        req = urllib.request.Request(QNX_LIBREF_TOPIC + "lib-%s.html" % letter,
                                     headers={"User-Agent": USER_AGENT}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                continue
            raise FetchError("HTTP %s for %s" % (exc.code, req.full_url))
        except urllib.error.URLError as exc:
            raise FetchError("%s for %s" % (exc, req.full_url))
        with open(path + ".tmp", "wb") as fh:
            fh.write(body)
        os.replace(path + ".tmp", path)
        fetched += 1
        time.sleep(0.2)
    log("QNX 8.0 C Library Reference index: %d pages (%d downloaded now)" % (
        len([f for f in os.listdir(qnx_dir) if f.endswith(".html")]), fetched))
    if not os.path.exists(tar_path):
        gh = gh or GitHub(log=log)
        body = gh.get_raw("repos/%s/tarball/%s" % (MAN_PAGES_REPO, MAN_PAGES_COMMIT))
        with open(tar_path + ".tmp", "wb") as fh:
            fh.write(body)
        os.replace(tar_path + ".tmp", tar_path)
        log("Linux man-pages archive: %d KiB" % (len(body) // 1024))
    return qnx_dir, tar_path


def fetch_all(cache_dir, log=None, only=None, skip_forks=False):
    """Fetch both sources into ``cache_dir``; safe to re-run (resumes)."""
    log = log or (lambda msg: print(msg, file=sys.stderr, flush=True))
    os.makedirs(cache_dir, exist_ok=True)
    gh = GitHub(log=log)
    fetch_references(cache_dir, log=log, gh=gh)
    manifest = fetch_build_files(gh, cache_dir, log=log)
    repos = fetch_org_repos(gh, cache_dir, log=log)
    forks = [r["name"] for r in repos if r["fork"]]
    if only:
        forks = [f for f in forks if f in only]
    done = 0
    if not skip_forks:
        for i, name in enumerate(forks, 1):
            try:
                rec = fetch_fork(gh, cache_dir, name, log=log)
            except FetchError as exc:
                log("fork %s: FAILED %s" % (name, str(exc)[:200]))
                continue
            done += 1
            ncmp = [c for c in rec.get("comparisons", []) if c.get("files") is not None]
            log("[%d/%d] %s <- %s : %s" % (
                i, len(forks), name, rec.get("parent"),
                ", ".join("%s (base %s, +%s commits, %d files kept%s)" % (
                    c["branch"], c["base_ref"], c["ahead_by"], len(c["files"]),
                    ", TRUNCATED" if c["files_truncated"] else "") for c in ncmp) or rec.get("error") or "no comparison"))
    log("done: %d API calls, build-files %s, %d forks" % (gh.calls, manifest["sha"][:10], done))
    return {"build_files": manifest, "forks": forks, "api_calls": gh.calls}
