"""Compare against ordinary shared memoization. Cache hits consume no service reads."""

import csv
import sys

from guard import decide
from offline import OUT, simulate
from service import TASKS, Server, limit


def cached(q, cap, unit):
    s = Server(q, "primary", "asc", 8, cap)
    memo = {}

    def call(op, args):
        if op != "lookup":
            return s.call(op, args)
        ids = args["ids"]
        key = tuple(ids)
        if unit == "batch":
            if key not in memo:
                memo[key] = s.call(op, args)
            return memo[key]
        missing = [i for i in ids if i not in memo]
        if missing:
            response = s.call(op, dict(side=args["side"], ids=missing))
            assert (response["q"], response["snapshot"]) == (q, s.s)
            memo.update(response["items"])
        return dict(q=q, snapshot=s.s, items=[[i, memo[i]] for i in ids])

    # The real server enforces the budget. Let the client use cache even at zero reads.
    class Expired(Exception):
        pass

    def route(op, args):
        if s.left == 0 and op != "commit":
            if op != "lookup":
                raise Expired
            ids = args["ids"]
            if not (tuple(ids) in memo if unit == "batch" else all(x in memo for x in ids)):
                raise Expired
        return call(op, args)

    try:
        decide(route, q, s.s, 8, limit(len(s.ids), 8, cap) + len(s.ids), "target")
    except Expired:
        pass
    assert s.write in (None, TASKS[q]["gold"])
    return s.write, len(s.log)


def generate():
    yield [
        "budget",
        "method",
        "ok",
        "calls",
        "different_write_from_reuse",
        "different_calls_from_reuse",
    ]
    for cap in ["wide", "tight"]:
        for m in ["target", "batch", "item", "reuse"]:
            n = c = diff = dc = 0
            for q in TASKS:
                r = simulate(q, "primary", "asc", 8, cap, "reuse")
                if m in ("target", "reuse"):
                    b = simulate(q, "primary", "asc", 8, cap, m)
                    v, z = b["write"], b["calls"]
                else:
                    v, z = cached(q, cap, m)
                n += v is not None
                c += z
                diff += v != r["write"]
                dc += z != r["calls"]
            yield [cap, m, n, c, diff, dc]


if __name__ == "__main__":
    assert __debug__
    path = OUT / "cache.csv"
    rows = [list(map(str, row)) for row in generate()]
    if "--build" in sys.argv:
        with path.open("x", newline="") as f:
            csv.writer(f).writerows(rows)
    with path.open() as f:
        assert list(csv.reader(f)) == rows
