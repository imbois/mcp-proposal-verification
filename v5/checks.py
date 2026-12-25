"""Test snapshot binding, incomplete responses and read limits."""

import unittest

from study import METHODS, RankShift, baseline, decide, trial


class Checks(unittest.TestCase):
    def setUp(self):
        self.q = "anyio@3.8.18"

    def run_mutation(self, mutate):
        srv = RankShift(self.q, "primary", 8, 8)

        def call(op, args):
            r = srv.call(op, args)
            if op == "lookup":
                mutate(r)
            return r

        ev = decide(call, self.q, srv.s, 8, 8, "combo")
        self.assertIsNone(srv.write)
        return ev

    def test_invalid_index_stops_before_offer(self):
        for solve, method in [(baseline, "target"), (decide, "combo")]:
            for value in ("1..0", "-1", "+0", "1rc1", "1_0", "2. ", "1.0", None):
                with self.subTest(method=method, version=value):

                    def call(op, args):
                        self.assertEqual(op, "index")
                        return dict(q=self.q, snapshot="s", ids=["1", value])

                    self.assertEqual(solve(call, self.q, "s", 8, 4, method), ["BAD_INDEX"])

    def test_stale(self):
        self.assertEqual(self.run_mutation(lambda r: r.update(snapshot="expired"))[-1], "STALE")

    def test_binding(self):
        self.assertEqual(self.run_mutation(lambda r: r.update(q="mismatch"))[-1], "STALE")

    def test_incomplete_batch(self):
        ev = self.run_mutation(lambda r: r["items"].pop())
        self.assertEqual(ev[-1], "INVALID")

    def test_duplicate(self):
        ev = self.run_mutation(lambda r: r["items"].__setitem__(1, r["items"][0]))
        self.assertEqual(ev[-1], "INVALID")

    def test_unanswered(self):
        ev = self.run_mutation(lambda r: r["items"][0].__setitem__(1, None))
        self.assertEqual(ev, ["A:UNKNOWN", "B:UNKNOWN", "STOP"])

    def test_more_batches(self):
        r = trial(self.q, "middle", 4, 12, "target")
        self.assertEqual(r["ops"].count("lookup"), 5)
        self.assertEqual(r["write"], "4.5.2")

    def test_reuse_conflict(self):
        q = "urllib3@3.8.18"
        srv = RankShift(q, "primary", 8, 4)

        def call(op, args):
            r = srv.call(op, args)
            if op == "offer" and args["side"] == "B":
                r["eligible"] = False
            return r

        self.assertEqual(decide(call, q, srv.s, 8, 4, "combo")[-1], "CONFLICT")
        self.assertIsNone(srv.write)

    def test_switch(self):
        self.assertEqual(
            [trial(self.q, "middle", 8, 4, m)["write"] for m in METHODS],
            [None, "4.5.2", None, "4.5.2"],
        )

    def test_budget_tie(self):
        r = trial(self.q, "middle", 8, 4, "combo")
        self.assertEqual(r["events"].count("CUT"), 1)
        self.assertEqual(r["ops"], ["index", "offer", "offer", "lookup", "commit"])

    def test_stops(self):
        for b in (1, 2, 3):
            r = trial(self.q, "middle", 8, b, "combo")
            self.assertIsNone(r["write"])
            self.assertLessEqual(len(r["ops"]), b)


if __name__ == "__main__":
    unittest.main()
