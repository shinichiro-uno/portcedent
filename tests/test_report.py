# SPDX-License-Identifier: Apache-2.0
"""The four report writers: text, JSON, SARIF, HTML."""
import json
import os
import re
import shutil
import tempfile
import unittest

from portcedent import htmlreport, report, scan
from tests import fixtures


class ReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        _store, cls.ref, cls.index, cls.tree = fixtures.build_world(cls.tmp)
        cls.result = scan.Scanner(cls.index, cls.ref).scan([cls.tree])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- text ------------------------------------------------------------------
    def test_text(self):
        text = report.render_text(self.result, color=False, width=100)
        for expected in ("PRECEDENT", "REFERENCE GAP", "frob_socket", "src/main.c:13", "<sys/epoll.h>",
                         "epoll_create1()", "put behind a not-QNX guard",
                         "https://github.com/qnx-ports/delta/blob/" + fixtures.FORK_HEAD + "/src/wait.c#L12-L16",
                         "7 findings (4 warnings, 3 notes)", scan.GAP_CAVEAT,
                         "Nothing was compiled or run on QNX"):
            self.assertIn(expected, text)
        self.assertNotIn("\x1b[", text)
        self.assertIn(report.DISCLAIMER, text)

    def test_text_in_color_and_in_ascii(self):
        self.assertIn("\x1b[", report.render_text(self.result, color=True))
        plain = report.render_text(self.result, color=False, unicode_ok=False)
        plain.encode("ascii")           # raises if a non-ASCII character slipped in

    def test_text_limits(self):
        short = report.render_text(self.result, max_occurrences=1, max_precedents=0)
        self.assertNotIn("https://github.com/qnx-ports/", short)
        self.assertIn("build/generated.c:1", short)
        self.assertNotIn("src/main.c:13:5", short)

    def test_below_threshold_section(self):
        result = scan.Scanner(self.index, self.ref, scan.Options(min_ports=5)).scan([self.tree])
        text = report.render_text(result)
        self.assertIn("6 findings (0 warnings, 6 notes) in 2 of 5 files; 5 constructs", text)
        self.assertIn("2 matches in code a QNX build skips", text)
        self.assertIn("1 construct in 1 place (--all shows them)", text)
        self.assertNotIn("BELOW THE THRESHOLDS", text)
        self.assertNotIn("FROB_FAST  ", text)
        everything = report.render_text(result, show_all=True)
        self.assertIn("BELOW THE THRESHOLDS", everything)
        self.assertIn("FROB_FAST  ", everything)

    def test_lookup_text(self):
        cons = scan.lookup(self.index, self.ref, "frob_socket")
        text = report.render_lookup(cons, "frob_socket", self.index)
        self.assertIn("frob_socket", text)
        self.assertIn("ports/alpha/alpha.patch#L25-L29", text)
        nothing = report.render_lookup([], "no_such_name", self.index)
        self.assertIn("no_such_name", nothing)

    # -- JSON ------------------------------------------------------------------
    def test_json(self):
        data = json.loads(report.render_json(self.result))
        self.assertEqual(sorted(data), ["constructs", "files", "index", "options", "root", "skipped",
                                        "summary", "target", "tool"])
        self.assertEqual(data["target"], "QNX 8.0")
        self.assertEqual(data["tool"]["name"], "portcedent")
        self.assertIn("Not a QNX or BlackBerry product", data["tool"]["note"])
        self.assertEqual(data["summary"]["findings"], 7)
        first = data["constructs"][0]
        self.assertEqual((first["key"], first["tier"], first["level"], first["ports"]),
                         ("id:frob_socket", "A", "warning", 4))
        self.assertEqual(first["occurrences"][1], {"file": "src/main.c", "line": 13, "column": 5,
                                                   "text": "frob_socket(fd, FROB_FAST);"})
        self.assertEqual(first["changes"], [{"kind": "guarded_out", "phrase": "put behind a not-QNX guard",
                                             "ports": 4}])

    # -- SARIF -----------------------------------------------------------------
    def test_sarif(self):
        sarif = json.loads(report.render_sarif(self.result))
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["$schema"], report.SARIF_SCHEMA)
        (run,) = sarif["runs"]
        driver = run["tool"]["driver"]
        self.assertEqual(driver["name"], "portcedent")
        rule_ids = [rule["id"] for rule in driver["rules"]]
        self.assertEqual(rule_ids, [
            "portcedent/precedent/id/frob_socket", "portcedent/precedent/id/FROB_FAST",
            "portcedent/precedent/inc/sys/epoll.h", "portcedent/reference-gap/call/epoll_create1",
            "portcedent/reference-gap/inc/sys/timerfd.h", "portcedent/reference-gap/call/timerfd_create"])
        self.assertEqual(len(run["results"]), 7)
        for res in run["results"]:
            self.assertEqual(rule_ids[res["ruleIndex"]], res["ruleId"])
            self.assertIn(res["level"], ("warning", "note"))
            location = res["locations"][0]["physicalLocation"]
            # relative to the scanned root, so the file can be uploaded from CI as it is
            self.assertFalse(os.path.isabs(location["artifactLocation"]["uri"]))
            self.assertEqual(location["artifactLocation"]["uriBaseId"], "%SRCROOT%")
            self.assertGreaterEqual(location["region"]["startLine"], 1)
            self.assertGreaterEqual(location["region"]["startColumn"], 1)
            self.assertIn("portcedent/v1", res["partialFingerprints"])
        self.assertEqual([r["level"] for r in run["results"]], ["warning"] * 4 + ["note"] * 3)

    def test_sarif_paths(self):
        def uris(text):
            return sorted(set(res["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
                              for res in json.loads(text)["runs"][0]["results"]))
        # the scanned tree is not inside the current directory: relative to the tree
        self.assertEqual(uris(report.render_sarif(self.result)), ["build/generated.c", "src/main.c"])
        # inside the base directory (the repository root in CI): relative to that
        self.assertEqual(uris(report.render_sarif(self.result, base_dir=self.tmp)),
                         ["tree/build/generated.c", "tree/src/main.c"])
        # no absolute path of this machine in the file
        for text in (report.render_sarif(self.result), report.render_sarif(self.result, base_dir=self.tmp)):
            self.assertNotIn(self.tmp, text)
            self.assertNotIn(os.path.dirname(self.tmp), text)

    def test_sarif_uris_are_percent_encoded(self):
        tree = fixtures.write_tree(os.path.join(self.tmp, "spaces"), {
            "my dir/a b.c": "int f(int fd) { return frob_socket(fd, 1); }\n"})
        result = scan.Scanner(self.index, self.ref).scan([tree])
        (res,) = json.loads(report.render_sarif(result))["runs"][0]["results"]
        self.assertEqual(res["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "my%20dir/a%20b.c")

    # -- HTML ------------------------------------------------------------------
    def test_html_is_self_contained(self):
        page = htmlreport.render_html(self.result, title="Report <1>", now=0)
        self.assertTrue(page.startswith("<!doctype html>"))
        self.assertIn("<title>Report &lt;1&gt;</title>", page)
        self.assertEqual(page.count("<script>"), 1)
        self.assertEqual(page.count("</script>"), 1)
        for marker in (' src="', "<link", "@import", "url(http", "<iframe", "<object"):
            self.assertNotIn(marker, page)
        for href in re.findall(r'href="([^"]*)"', page):
            self.assertTrue(href.startswith(("https://", "#")), href)
        for expected in ("frob_socket", "src/main.c", "Precedent", "Reference gap",
                         "not a QNX or BlackBerry product",
                         "nothing was compiled, and nothing was run on QNX"):
            self.assertIn(expected, page)

    def test_html_escapes_what_it_shows(self):
        tree = fixtures.write_tree(os.path.join(self.tmp, "hostile"), {
            "x.c": 'int f(int fd) { return frob_socket(fd, 1); } /* </script><script>alert(1)</script> <b>"x" */\n'})
        result = scan.Scanner(self.index, self.ref).scan([tree])
        (con,) = result.constructs
        # a file name and an index entry are data too
        con.occurrences.append(('<img src=x onerror="alert(2)">.c', 3, 1, "<svg onload=alert(3)>"))
        con.alternatives.append(("<i>alt</i>", 1))
        con.precedents.insert(0, {"url": "javascript:alert(4)", "project": "<u>p</u>", "repo": "x/y",
                                  "path": "a<b>.c", "lines": [1, 2], "change": "replaced",
                                  "change_phrase": "<s>replaced</s>", "source": "<em>src</em>",
                                  "via": "patch", "license": "<tt>MIT</tt>"})
        page = htmlreport.render_html(result, title="</title><script>alert(5)</script>")
        self.assertEqual(page.count("<script>"), 1)
        self.assertEqual(page.count("</script>"), 1)
        for raw in ("<img src=x", "<svg onload", "<i>alt</i>", "<u>p</u>", "a<b>.c", "<s>replaced</s>",
                    "<em>src</em>", "<tt>MIT</tt>", "javascript:"):
            self.assertNotIn(raw, page)
        self.assertIn("&lt;u&gt;p&lt;/u&gt;", page)      # shown as text, and without a link
        self.assertNotIn('href="javascript:', page)
        self.assertIn("&lt;svg onload=alert(3)&gt;", page)

    def test_html_without_findings(self):
        tree = fixtures.write_tree(os.path.join(self.tmp, "clean"), {"ok.c": "int main(void) { return 0; }\n"})
        result = scan.Scanner(self.index, self.ref).scan([tree])
        page = htmlreport.render_html(result)
        self.assertIn("<!doctype html>", page)
        self.assertEqual(result.summary()["findings"], 0)
        self.assertIn("No findings", page)
        self.assertIn("No findings.", report.render_text(result))
        self.assertEqual(json.loads(report.render_sarif(result))["runs"][0]["results"], [])


if __name__ == "__main__":
    unittest.main()
