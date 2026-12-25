"""Post hoc decomposition by joint outcomes and checks on fixed budgets."""

import gzip
import json
import sys
from collections import Counter
from itertools import product

from study import METHODS, TASKS, R, baseline, export, trial


def main(build):
    overall = Counter()
    gain = []
    parts = []
    with gzip.open(R / "paired.jsonl.gz", "rt") as fp:
        for f, w, b in product(("clean", "primary", "middle", "both"), (4, 8, 16), (4, 6, 8)):
            c = Counter()
            for q, t in TASKS.items():
                block = [json.loads(next(fp)) for m in METHODS]
                assert [r["method"] for r in block] == list(METHODS)
                assert all(
                    (r["q"], r["fault"], r["width"], r["budget"]) == (q, f, w, b) for r in block
                )
                pattern = "".join(str(int(r["write"] is not None)) for r in block)
                c[pattern] += 1
                if pattern[2:] == "01":
                    order = list(t["flags"])
                    good = [k for k, v in t["flags"].items() if v]
                    h = len(order) - order.index(t["gold"]) - 1
                    mid = good[-(len(good) // 2 + 1)]
                    d = len(order) - max(order.index(mid) + 1, w)
                    assert (
                        f == "middle"
                        and pattern == "0101"
                        and h == (b - 3) * w
                        and d > (b - 2) * w
                    )
                    gain.append(
                        dict(
                            fault=f,
                            width=w,
                            budget=b,
                            q=q,
                            n=len(order),
                            mid=mid,
                            gold=t["gold"],
                            above_gold=h,
                            missing=d,
                        )
                    )
            for pattern, n in sorted(c.items()):
                parts.append(dict(fault=f, width=w, budget=b, pattern=pattern, n=n))
            overall.update(c)
        assert not fp.read()
    export(R / "patterns.csv", parts, build)
    export(R / "additional.csv", gain, build)
    print(
        "joint outcomes",
        overall,
        "additional",
        len(gain),
        "distinct",
        len({r["q"] for r in gain}),
    )
    rows = []
    for f, b in product(("clean", "visible", "ineligible"), (4, 6, 8)):
        for m in ("whole", "gap", "early", "target"):
            count = Counter()
            for q, t in TASKS.items():
                if f == "ineligible" and all(list(t["flags"].values())[:-1]):
                    continue
                r = trial(q, f, 8, b, m)
                assert r == trial(q, f, 8, b, m, baseline)
                count.update(n=1, ok=int(r["write"] is not None), calls=len(r["ops"]))
            rows.append(dict(fault=f, budget=b, method=m, **count))
    export(R / "budget_check.csv", rows, build)
    print("post hoc budget check", sum(r["n"] for r in rows))


if __name__ == "__main__":
    assert __debug__
    main(sys.argv[1:] == ["--record"])
