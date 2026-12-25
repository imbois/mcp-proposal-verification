"""Check Proposition 2 against recorded outcomes and small, complete two-route instances."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from v5.guard5 import decide

ROOT = Path(__file__).resolve().parent


def recorded():
    tasks = json.loads((ROOT / "v4/data/cases.json").read_text())["tasks"]
    groups = defaultdict(dict)
    with gzip.open(ROOT / "v5/results/paired.jsonl.gz", "rt") as f:
        for line in f:
            row = json.loads(line)
            key = tuple(row[s] for s in ("q", "fault", "width", "budget"))
            m = row["method"]
            assert m not in groups[key]
            gold = tasks[row["q"]]["gold"]
            assert gold is not None
            assert row["write"] in (None, gold), row
            groups[key][m] = row["write"] == gold
    assert len(groups) == 6912
    tally = Counter()
    for key, result in groups.items():
        assert set(result) == {"target", "budget", "reuse", "combo"}
        e, r, both = (result[m] for m in ("budget", "reuse", "combo"))
        assert both == (e or r), (key, result)
        tally[e, r] += 1
    counts = [tally[x] for x in [(False, False), (True, False), (False, True), (True, True)]]
    assert counts == [2265, 14, 230, 4403]
    print("Recorded (neither, E only, R only, both single policies):", counts)
    print("Proposition 2: verified", len(groups), "paired conditions")


def run(flags, offers, w, b, mode):
    ids = list(flags)
    header = dict(q="case", snapshot="fixed")
    issued = {}
    written = []

    def call(op, args):
        nonlocal b
        if op == "commit":
            assert not written and issued[args["token"]] == args["v"]
            assert all(args[k] == v for k, v in header.items())
            written.append(args["v"])
            return {"ok": True}
        assert b > 0
        b -= 1
        if op == "index":
            return dict(**header, ids=ids)
        side = args["side"]
        if op == "offer":
            v, rows, eligible = offers[side]
            issued[side] = v
            return dict(**header, items=rows, v=v, eligible=eligible, token=side)
        assert op == "lookup" and 0 < len(args["ids"]) <= w
        return dict(**header, items=[[i, flags[i]] for i in args["ids"]])

    decide(call, "case", "fixed", w, b, mode)
    if not written:
        return False
    assert written == [next((x for x in reversed(ids) if flags[x]), None)]
    return True


def small():
    # Enumerate small task families independently of PyPI or its version service.
    ntested = 0
    for n in (1, 2, 3):
        ids = [str(i + 1) for i in range(n)]
        for bits in product((False, True), repeat=n):
            flags = dict(zip(ids, bits))
            for w in (1, 2):
                options = []
                for v in ids:
                    others = [u for u in ids if u != v]
                    for mask in product((False, True), repeat=n - 1):
                        rows = [[u, flags[u]] for u, shown in zip(others, mask) if shown]
                        if len(rows) <= w:
                            options.extend([(v, rows, flags[v]), (v, rows, None)])
                for a, alt in product(options, repeat=2):
                    for b in range(1, 7):
                        e, r, both = [
                            run(flags, {"A": a, "B": alt}, w, b, m)
                            for m in ("budget", "reuse", "combo")
                        ]
                        assert both == (e or r), (flags, w, b, a, alt)
                        ntested += 1
    assert ntested == 46368
    print("Small synthetic cases:", ntested, "matched")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    recorded()
    if "--small" in sys.argv:
        small()
