# SPDX-License-Identifier: Apache-2.0
"""The leave-one-project-out evaluation, on the made-up ports of the fixtures."""
import gzip
import json
import os
import shutil
import tempfile
import unittest

from portcedent import evaluate, libref, mine
from tests import fixtures


class EvaluateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="portcedent-test-")
        cls.store, cls.ref, _index, _tree = fixtures.build_world(cls.tmp)
        cls.data = evaluate.build_eval_data(cls.store, cls.ref)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_eval(self, min_ports=3, min_confidence=0.5, data=None):
        return evaluate.evaluate(data or self.data, self.ref, min_ports, min_confidence)

    def flagged(self, res, label):
        tier = res["tiers"][label]
        return tier["flagged_changed_strict"], tier["flagged_changed_any"], tier["flagged_quiet"]

    def test_ground_truth(self):
        res = self.run_eval()
        tier = res["tiers"]["A+B+C"]
        self.assertEqual((tier["changed_lines"], tier["sites"], tier["quiet_lines"]), (9, 9, 17))
        self.assertEqual(tier["projects_with_changed_lines"], 5)
        self.assertEqual(res["data"]["projects"], 5)
        self.assertEqual(res["data"]["hunks"], 9)
        self.assertEqual(res["settings"], {"min_ports": 3, "min_confidence": 0.5, "kept_limit": 2})
        self.assertEqual(sorted(res["tiers"]), ["A", "A+B", "A+B+C", "B", "C"])

    def test_each_project_is_scored_without_its_own_evidence(self):
        # frob_socket() is guarded out by four ports.  With one of them held out
        # three are left, so the held-out port's line is a hit at --min-ports 3
        # and is not one at --min-ports 4, although the full index has four.
        self.assertEqual(self.flagged(self.run_eval(min_ports=3), "A"), (4, 4, 0))
        self.assertEqual(self.flagged(self.run_eval(min_ports=4), "A"), (0, 0, 0))
        # <sys/epoll.h> is guarded out by three ports: two are left
        self.assertEqual(self.flagged(self.run_eval(min_ports=2), "A"), (7, 7, 0))

    def test_tiers(self):
        res = self.run_eval()
        self.assertEqual(self.flagged(res, "A"), (4, 4, 0))
        self.assertEqual(self.flagged(res, "B"), (3, 3, 0))      # <sys/epoll.h>: a gap header, two ports left
        self.assertEqual(self.flagged(res, "C"), (0, 0, 0))
        self.assertEqual(self.flagged(res, "A+B"), (7, 7, 0))
        self.assertEqual(self.flagged(res, "A+B+C"), (7, 7, 0))
        self.assertEqual(res["tiers"]["A"]["recall_strict"], 0.4444)
        self.assertEqual(res["tiers"]["A+B+C"]["recall_strict"], 0.7778)
        self.assertEqual(res["tiers"]["A"]["macro_recall_strict"], 0.4)
        self.assertEqual(res["tiers"]["A+B+C"]["macro_recall_strict"], 0.7)
        self.assertEqual(res["tiers"]["A+B+C"]["projects_with_a_hit"], 4)

    def test_by_kind_of_line(self):
        res = self.run_eval()
        cats = res["tiers"]["A"]["by_category"]
        self.assertEqual({name: (c["changed_lines"], c["quiet_lines"]) for name, c in cats.items()},
                         {"include": (3, 7), "conditional": (1, 0), "code": (4, 8), "build": (1, 2)})
        self.assertEqual(cats["code"]["recall_any"], 1.0)
        self.assertEqual(cats["include"]["recall_any"], 0.0)
        self.assertEqual(res["tiers"]["A+B+C"]["by_category"]["include"]["recall_any"], 1.0)
        # nothing to divide by: reported as missing, not as zero
        self.assertIsNone(cats["conditional"]["flag_rate"])

    def test_no_flagged_quiet_line_means_no_lift(self):
        tier = self.run_eval()["tiers"]["A"]
        self.assertEqual(tier["flag_rate"], 0.0)
        self.assertIsNone(tier["lift"])

    def test_a_flagged_line_that_the_port_left_alone_counts_against_the_tool(self):
        cache = fixtures.build_cache(os.path.join(self.tmp, "cache6"), extra={"zeta": fixtures.ZETA_PATCH})
        data = evaluate.build_eval_data(mine.mine(cache), self.ref)
        tier = self.run_eval(data=data)["tiers"]["A"]
        self.assertEqual((tier["changed_lines"], tier["quiet_lines"]), (10, 18))
        self.assertEqual((tier["flagged_changed_strict"], tier["flagged_quiet"]), (4, 1))
        self.assertEqual(tier["recall_strict"], 0.4)
        self.assertEqual(tier["flag_rate"], round(1 / 18, 4))
        self.assertEqual(tier["lift"], round(0.4 / (1 / 18), 2))
        self.assertEqual(tier["projects_with_changed_lines"], 6)

    def test_threshold_grid(self):
        grid = self.run_eval()["grid"]
        self.assertEqual(len(grid), len(evaluate.GRID_PORTS) * len(evaluate.GRID_CONF))
        cells = {(c["min_ports"], c["min_confidence"]): c for c in grid}
        self.assertEqual(sorted(set(p for p, _c in cells)), list(evaluate.GRID_PORTS))
        self.assertEqual(cells[(3, 0.5)]["flagged_changed_strict"], 4)
        self.assertEqual(cells[(4, 0.5)]["flagged_changed_strict"], 0)
        self.assertEqual(cells[(3, 1.0)]["flagged_changed_strict"], 0)   # 3 of the 4 other ports changed it
        self.assertEqual(cells[(1, 1.0)]["flagged_changed_strict"], 6)
        # stricter settings never flag more
        for conf in evaluate.GRID_CONF:
            counts = [cells[(p, conf)]["flagged_changed_strict"] for p in evaluate.GRID_PORTS]
            self.assertEqual(counts, sorted(counts, reverse=True))

    def test_text(self):
        text = evaluate.format_text(self.run_eval())
        for expected in ("leave-one-project-out", "5 projects, 9 distinct hunks", "--min-ports 3 --min-confidence 0.50",
                         "9 changed lines in 9 sites, 17 quiet lines", "44.4%", "77.8%", "n/a",
                         "Nothing here was compiled or run on QNX"):
            self.assertIn(expected, text)

    def test_result_is_json(self):
        res = self.run_eval()
        self.assertEqual(json.loads(json.dumps(res)), res)

    def test_data_file_round_trip(self):
        path = evaluate.write_eval_data(self.data, os.path.join(self.tmp, "eval.json.gz"))
        self.assertEqual(evaluate.load_eval_data(path), self.data)
        self.assertEqual(self.run_eval(data=evaluate.load_eval_data(path)), self.run_eval())

    def test_data_file_holds_no_source_text(self):
        path = evaluate.write_eval_data(self.data, os.path.join(self.tmp, "eval2.json.gz"))
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            text = fh.read()
        for fragment in ("return frob_socket", "#include", "struct pollfd", "target_link_libraries", "_start"):
            self.assertNotIn(fragment, text)
        self.assertEqual(self.data["format"], evaluate.EVAL_FORMAT)
        self.assertEqual(self.data["keys"], ["call:frob_socket", "cond:__linux__", "id:FROB_FAST", "id:frob_socket",
                                             "inc:sys/epoll.h", "lib:pthread", "lib:rt"])

    def test_without_name_lists(self):
        res = evaluate.evaluate(self.data, libref.Reference(), 3, 0.5)
        self.assertEqual(self.flagged(res, "A"), (4, 4, 0))
        self.assertEqual(self.flagged(res, "B"), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
