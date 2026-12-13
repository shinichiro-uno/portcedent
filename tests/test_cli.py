# SPDX-License-Identifier: Apache-2.0
"""The command line, run in-process on the shipped index and on the bundled example."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from portcedent import __version__, cli
from tests import fixtures

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(REPO, "examples", "tickerd")


def run_cli(*argv):
    """Run ``portcedent ARGV``; returns ``(exit status, stdout, stderr)``."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class ScanCommandTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_text_report_of_the_example(self):
        code, out, err = run_cli("scan", EXAMPLE, "--color", "never", "--width", "100")
        self.assertEqual((code, err), (0, ""))
        for expected in ("portcedent %s" % __version__, "PRECEDENT", "REFERENCE GAP", "#if __linux__",
                         "SA_RESTART", "<sys/epoll.h>", "https://github.com/qnx-ports/",
                         "Nothing was compiled or run on QNX"):
            self.assertIn(expected, out)
        self.assertNotIn("\x1b[", out)

    def test_json_report_of_the_example(self):
        code, out, _err = run_cli("scan", EXAMPLE, "--format", "json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        cons = {c["key"]: c for c in data["constructs"]}
        # facts about the shipped index: a platform test that many ports had to touch ...
        self.assertEqual((cons["cond:__linux__"]["tier"], cons["cond:__linux__"]["level"]), ("A", "warning"))
        self.assertGreaterEqual(cons["cond:__linux__"]["ports"], 3)
        self.assertTrue(cons["cond:__linux__"]["precedents"][0]["url"].startswith("https://github.com/qnx-ports/"))
        # ... and a header that is only in the Linux list
        self.assertEqual(cons["inc:sys/epoll.h"]["level"], "note")
        self.assertIn(cons["inc:sys/epoll.h"]["tier"], ("B", "C"))
        self.assertEqual(data["summary"]["files_scanned"], 10)
        self.assertEqual(data["summary"]["findings"], data["summary"]["warnings"] + data["summary"]["notes"])
        self.assertEqual(data["options"]["min_ports"], 3)

    def test_thresholds_change_the_result(self):
        _code, out, _err = run_cli("scan", EXAMPLE, "-f", "json")
        default = json.loads(out)["summary"]
        _code, out, _err = run_cli("scan", EXAMPLE, "-f", "json", "--min-ports", "10", "--min-confidence", "80")
        strict = json.loads(out)
        self.assertLess(strict["summary"]["warnings"], default["warnings"])
        self.assertEqual(strict["options"], {"min_ports": 10, "min_confidence": 0.8, "reference_gap": True,
                                             "exclude": []})
        _code, out, _err = run_cli("scan", EXAMPLE, "-f", "json", "--no-gap")
        self.assertEqual(json.loads(out)["summary"]["constructs_by_tier"]["C"], 0)

    def test_exclude(self):
        _code, out, _err = run_cli("scan", EXAMPLE, "-f", "json", "--exclude", "src")
        self.assertEqual(sorted(f["path"] for f in json.loads(out)["files"]), ["CMakeLists.txt", "Makefile"])

    def test_exit_status(self):
        self.assertEqual(run_cli("scan", EXAMPLE, "-f", "json")[0], 0)
        self.assertEqual(run_cli("scan", EXAMPLE, "-f", "json", "--fail-on", "warning")[0], 1)
        self.assertEqual(run_cli("scan", EXAMPLE, "-f", "json", "--fail-on", "note")[0], 1)
        clean = fixtures.write_tree(os.path.join(self.tmp, "clean"), {"ok.c": "int main(void) { return 0; }\n"})
        self.assertEqual(run_cli("scan", clean, "--fail-on", "note")[0], 0)

    def test_wrong_arguments(self):
        code, out, err = run_cli("scan", os.path.join(self.tmp, "missing"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no such file or directory", err)
        code, _out, err = run_cli("scan", EXAMPLE, "--min-ports", "0")
        self.assertEqual(code, 2)
        self.assertIn("--min-ports", err)
        self.assertEqual(run_cli("scan", EXAMPLE, "--min-confidence", "250")[0], 2)
        self.assertEqual(run_cli("scan")[0], 2)
        code, out, _err = run_cli()
        self.assertEqual(code, 2)
        self.assertIn("usage: portcedent", out)

    def test_output_files(self):
        html = os.path.join(self.tmp, "out", "report.html")
        sarif = os.path.join(self.tmp, "out", "report.sarif")
        js = os.path.join(self.tmp, "out", "report.json")
        code, out, err = run_cli("scan", EXAMPLE, "--html", html, "--sarif", sarif, "--json", js,
                                 "--title", "tickerd on QNX 8.0", "--color", "never")
        self.assertEqual(code, 0)
        self.assertIn("PRECEDENT", out)             # the text report still goes to the terminal
        self.assertEqual(err.count("portcedent: wrote "), 3)
        with open(html, encoding="utf-8") as fh:
            page = fh.read()
        self.assertTrue(page.startswith("<!doctype html>"))
        self.assertIn("<title>tickerd on QNX 8.0</title>", page)
        with open(sarif, encoding="utf-8") as fh:
            run = json.load(fh)["runs"][0]
        with open(js, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(run["results"]), data["summary"]["findings"])
        self.assertEqual(len(run["tool"]["driver"]["rules"]), data["summary"]["constructs"])
        for res in run["results"]:
            # relative to the current directory when the tree is inside it, else to the tree
            parts = res["locations"][0]["physicalLocation"]["artifactLocation"]["uri"].split("/")
            self.assertTrue(os.path.isfile(os.path.join(os.getcwd(), *parts)) or
                            os.path.isfile(os.path.join(EXAMPLE, *parts)), parts)

    def test_main_output_to_a_file(self):
        path = os.path.join(self.tmp, "main.sarif")
        code, out, err = run_cli("scan", EXAMPLE, "-f", "sarif", "-o", path)
        self.assertEqual((code, out), (0, ""))
        self.assertIn("wrote", err)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["version"], "2.1.0")

    def test_html_to_standard_output(self):
        code, out, _err = run_cli("scan", EXAMPLE, "-f", "html")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("<!doctype html>"))
        self.assertTrue(out.rstrip().endswith("</html>"))

    def test_all_lists_what_is_below_the_thresholds(self):
        _code, out, _err = run_cli("scan", EXAMPLE, "-f", "json")
        shown = json.loads(out)
        _code, out, _err = run_cli("scan", EXAMPLE, "-f", "json", "--all")
        everything = json.loads(out)
        extra = shown["summary"]["below_thresholds"]["constructs"]
        self.assertGreater(extra, 0)
        self.assertEqual(len(everything["constructs"]), len(shown["constructs"]) + extra)

    def test_other_index(self):
        code, _out, err = run_cli("scan", EXAMPLE, "--index", os.path.join(self.tmp, "nothing.json"))
        self.assertNotEqual(code, 0)
        self.assertIn("cannot load the index", str(code) + err)


class OtherCommandsTest(unittest.TestCase):
    def test_version(self):
        code, out, _err = run_cli("--version")
        self.assertEqual((code, out.strip()), (0, "portcedent %s" % __version__))

    def test_help_says_what_the_tool_is(self):
        code, out, _err = run_cli("--help")
        self.assertEqual(code, 0)
        self.assertIn("not a QNX or BlackBerry product", " ".join(out.split()))
        for command in ("scan", "lookup", "stats", "eval", "fetch", "mine"):
            self.assertIn(command, out)

    def test_lookup(self):
        code, out, _err = run_cli("lookup", "epoll_wait", "--color", "never")
        self.assertEqual(code, 0)
        self.assertIn("epoll_wait", out)
        self.assertIn("man7.org", out)
        code, out, _err = run_cli("lookup", "no_such_name_xyz")
        self.assertEqual(code, 1)
        self.assertIn("no_such_name_xyz", out)

    def test_lookup_of_names_that_start_with_a_dash(self):
        code, out, _err = run_cli("lookup", "-lpthread", "--color", "never")
        self.assertEqual(code, 0)
        self.assertIn("-lpthread", out)
        self.assertEqual(cli._protect_lookup_names(["lookup", "-lrt", "--json"]), ["lookup", "--json", "--", "-lrt"])
        self.assertEqual(cli._protect_lookup_names(["lookup", "--index", "x.json", "-march=native"]),
                         ["lookup", "--index", "x.json", "--", "-march=native"])
        self.assertEqual(cli._protect_lookup_names(["scan", "-f", "json"]), ["scan", "-f", "json"])

    def test_lookup_json(self):
        code, out, _err = run_cli("lookup", "--json", "SA_RESTART", "printf")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(sorted(data), ["SA_RESTART", "printf"])
        (con,) = data["SA_RESTART"]
        self.assertEqual((con["key"], con["tier"]), ("id:SA_RESTART", "A"))
        self.assertTrue(con["qnx_doc"] is None or con["qnx_doc"].startswith("https://www.qnx.com/"))

    def test_stats(self):
        code, out, _err = run_cli("stats", "--json")
        self.assertEqual(code, 0)
        st = json.loads(out)
        self.assertEqual(st["target"], "QNX 8.0")
        self.assertEqual(st["constructs"], sum(st["constructs_by_kind"].values()))
        self.assertEqual(st["projects"], st["data"]["projects"])
        self.assertEqual(len(st["top_precedents"]), 15)
        code, out, _err = run_cli("stats", "--top", "3")
        self.assertEqual(code, 0)
        self.assertIn("%d projects" % st["projects"], out)
        self.assertIn("Not a QNX or BlackBerry product", out)
        self.assertLessEqual(max(len(line) for line in out.splitlines()), 100)   # fits a terminal
        self.assertIn("build define %d" % st["constructs_by_kind"]["build define"], out)   # not split

    def test_eval(self):
        code, out, _err = run_cli("eval")
        self.assertEqual(code, 0)
        self.assertIn("leave-one-project-out", out)
        self.assertIn("Nothing here was compiled or run on QNX", out)
        code, out, _err = run_cli("eval", "--json", "--min-ports", "2", "--min-confidence", "0.25")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["settings"]["min_ports"], 2)
        code, _out, err = run_cli("eval", "--data", os.path.join("no", "such", "file.json.gz"))
        self.assertEqual(code, 2)
        self.assertIn("cannot load the evaluation data", err)

    def test_confidence_argument(self):
        self.assertEqual(cli._confidence("0.5"), 0.5)
        self.assertEqual(cli._confidence("50"), 0.5)
        self.assertEqual(cli._confidence("1"), 1.0)
        with self.assertRaises(Exception):
            cli._confidence("-0.1")


class MineCommandTest(unittest.TestCase):
    """``mine`` on the made-up download of the fixtures, then the other commands on its output."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        cls.cache = fixtures.build_cache(os.path.join(cls.tmp, "cache"))
        cls.out = os.path.join(cls.tmp, "data")
        cls.code, cls.text, cls.log = run_cli("mine", "--cache", cls.cache, "--out", cls.out, "--keep-refs")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_mine_writes_the_data_files(self):
        self.assertEqual(self.code, 0, self.log)
        self.assertEqual(sorted(os.listdir(self.out)), ["eval.json.gz", "index.json"])
        self.assertIn("name lists: kept as shipped", self.log)
        self.assertIn("leave-one-project-out", self.text)
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)
        self.assertEqual(index["data"]["projects"], 5)
        self.assertEqual(index["data"]["evaluation"]["changed_lines"], 9)
        self.assertEqual(index["data"]["build_files"]["sha"], fixtures.SHA)

    def test_scan_with_the_mined_index(self):
        tree = fixtures.write_tree(os.path.join(self.tmp, "tree"))
        code, out, _err = run_cli("scan", tree, "--index", os.path.join(self.out, "index.json"), "-f", "json")
        self.assertEqual(code, 0)
        cons = {c["key"]: c for c in json.loads(out)["constructs"]}
        self.assertEqual((cons["id:frob_socket"]["tier"], cons["id:frob_socket"]["ports"]), ("A", 4))
        self.assertEqual(cons["inc:sys/epoll.h"]["tier"], "A")

    def test_eval_with_the_mined_data(self):
        code, out, _err = run_cli("eval", "--data", os.path.join(self.out, "eval.json.gz"), "--json")
        self.assertEqual(code, 0)
        res = json.loads(out)
        self.assertEqual(res["tiers"]["A"]["changed_lines"], 9)
        self.assertEqual(res["tiers"]["A"]["flagged_changed_strict"], 4)

    def test_stats_and_lookup_with_the_mined_index(self):
        index = os.path.join(self.out, "index.json")
        code, out, _err = run_cli("stats", "--index", index, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["projects"], 5)
        code, out, _err = run_cli("lookup", "--index", index, "frob_socket", "--color", "never")
        self.assertEqual(code, 0)
        self.assertIn("4 ports", out)

    def test_mine_needs_a_download(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        code, out, err = run_cli("mine", "--cache", empty, "--out", os.path.join(self.tmp, "x"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("portcedent fetch", err)


if __name__ == "__main__":
    unittest.main()
