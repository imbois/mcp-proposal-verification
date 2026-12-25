import gzip
import json
import unittest
from collections import Counter
from itertools import product

from guard import Invalid, check, decide, merge, rank
from offline import OUT, simulate
from service import TASKS, Server

Q = "urllib3@3.8.18"


class Controls(unittest.TestCase):
    def test_oracle(self):
        counts = Counter()
        # Three states per visible fact, plus absent. Proposed item must be present.
        for n in range(1, 7):
            order = tuple(str(i) for i in range(n, 0, -1))
            for state in product((True, False, None, "absent"), repeat=n):
                observed = {k: b for k, b in zip(order, state) if b != "absent"}
                unknown = [k for k in order if observed.get(k) is None]
                possible = set()
                for bits in product((0, 1), repeat=len(unknown)):
                    world = observed | dict(zip(unknown, bits))
                    possible.add(next((k for k in order if world[k]), None))
                for v in observed:
                    truth = (
                        "PASS"
                        if possible == {v}
                        else "FAIL"
                        if v not in possible
                        else "UNKNOWN"
                    )
                    result, need = check(order, observed, v)
                    self.assertEqual(truth, result)
                    self.assertEqual(bool(need), result == "UNKNOWN")
                    if need:
                        self.assertEqual(
                            set(need), set(unknown) & set(order[: order.index(v) + 1])
                        )
                    counts[result] += 1
        print("Exhaustive", sum(counts.values()), dict(counts))

    def test_four_read_limit(self):
        """Predict outcomes from catalog positions without invoking the verifier."""
        counts = Counter()
        seen = set()
        with gzip.open(OUT / "episodes.jsonl.gz", "rt") as lines:
            for line in lines:
                row = json.loads(line)
                if (row["order"], row["width"], row["cap"]) != ("asc", 8, "tight"):
                    continue
                fault, method, q = row["fault"], row["method"], row["q"]
                task = TASKS[q]
                versions = list(task["flags"])
                n = len(versions)
                higher = n - versions.index(task["gold"]) - 1
                if fault == "clean" and method in ("whole", "early", "target"):
                    # Index and offer leave two reads after the first page.
                    expected = {
                        "whole": n <= 24 or (n == 25 and higher == 0),
                        "early": n <= 24 or higher == 0,
                        "target": min(n - 8, higher) <= 16,
                    }[method]
                elif fault in ("visible", "ineligible") and method == "early":
                    # A rejected offer leaves one page read after the backup offer.
                    expected = n <= 16 or higher == 0
                else:
                    continue
                key = (fault, method, q)
                self.assertNotIn(key, seen)
                seen.add(key)
                self.assertEqual(row["outcome"], "ok" if expected else "stop", key)
                counts[fault, method] += expected
        self.assertEqual(len(seen), 833)
        self.assertEqual(
            [counts["clean", m] for m in ("whole", "early", "target")], [30, 130, 167]
        )
        self.assertEqual([counts[f, "early"] for f in ("visible", "ineligible")], [123, 4])

    def test_index(self):
        for ids in ([], ["1", "1"], ["2.0", "2"]):
            with self.assertRaises(Invalid):
                rank(ids)

    def test_binding(self):
        for rows in ([["u", True], ["u", True]], [["v", True]], [["u", "true"]], [["u", 1]]):
            with self.assertRaises(Invalid):
                merge({}, rows, {"u"})
        with self.assertRaises(Invalid):
            merge({"u": True}, [["u", False]], {"u"})

    def test_unissued(self):
        s = Server(Q, "primary", "asc", 8, "wide")
        o = s.call("offer", {"side": "A"})
        gold = TASKS[Q]["gold"]
        for t in ("local", o["token"]):
            self.assertFalse(s.call("commit", dict(q=Q, snapshot=s.s, v=gold, token=t))["ok"])
        self.assertIsNone(s.write)

    def test_previous_round(self):
        a, b = [Server(Q, "clean", "asc", 8, "wide", round_id=k) for k in (1, 2)]
        old = a.call("offer", {"side": "A"})
        b.call("offer", {"side": "A"})
        self.assertFalse(
            b.call("commit", dict(q=Q, snapshot=b.s, v=old["v"], token=old["token"]))["ok"]
        )

    def test_cache(self):
        s = Server(Q, "clean", "asc", 8, "tight")
        self.assertEqual(
            decide(s.call, Q, s.s, 8, 4, "reuse", (Q, "old", s.ids)), ["BAD_INDEX"]
        )
        self.assertFalse(s.log)

    def test_cross_proposal(self):
        a, b = [simulate(Q, "primary", "asc", 8, "tight", m) for m in ("target", "reuse")]
        self.assertEqual(a["outcome"], "stop")
        self.assertEqual(b["outcome"], "ok")
        self.assertEqual(b["ops"], a["ops"] + ["commit"])

    def test_stale_and_conflict(self):
        for fault in ("snapshot", "q", "conflict"):
            s = Server(Q, "primary", "asc", 8, "wide")

            def call(op, args):
                r = s.call(op, args)
                if op == "offer" and args["side"] == "B":
                    if fault == "conflict":
                        r["eligible"] = False
                    else:
                        r[fault] = "unrelated"
                return r

            events = decide(call, Q, s.s, 8, 20, "reuse")
            self.assertEqual(events[-1], "CONFLICT" if fault == "conflict" else "STALE")
            self.assertIsNone(s.write)

    def test_lookup_mismatch(self):
        s = Server(Q, "primary", "asc", 8, "tight")

        def call(op, args):
            r = s.call(op, args)
            if op == "lookup":
                r["items"].reverse()
            return r

        self.assertEqual(decide(call, Q, s.s, 8, 4, "target")[-1], "INVALID")
        self.assertIsNone(s.write)

    def test_broken_scope(self):
        s = Server(Q, "clean", "asc", 8, "tight")

        def call(op, args):
            r = s.call(op, args)
            if op == "offer":
                r["v"] = "9.9.9"
            return r

        self.assertIn("FORMAT", decide(call, Q, s.s, 8, 4, "reuse"))
        self.assertIsNone(s.write)

    def test_negative_control(self):
        self.assertEqual(
            simulate(Q, "false_flags", "asc", 8, "wide", "reuse")["outcome"], "wrong"
        )

    def test_ordernottrusted(self):
        s = Server(Q, "clean", "desc", 8, "wide")

        # A lying prefix certificate: omit the optimum and return a suboptimal proposal.
        def call(op, args):
            r = s.call(op, args)
            if op == "offer":
                v = s.good[-2]
                r.update(items=[[v, True]], v=v, eligible=True)
                s.issued[r["token"]] = v
            return r

        decide(call, Q, s.s, 8, 10, "ordered")
        self.assertEqual(s.write, s.good[-2])


if __name__ == "__main__":
    unittest.main()
