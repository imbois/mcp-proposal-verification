"""Compare targeted lookup with reuse and exhaustive lookup by ID."""

import csv
import sys
from collections import Counter, defaultdict

from offline import OUT, matrix, simulate


def compare():
    stats = defaultdict(Counter)
    for q, f, o, w, c, m in matrix():
        if m != "target":
            continue
        original = simulate(q, f, o, w, c, m)
        for option in ("reuse", "all_ids"):
            new = simulate(q, f, o, w, c, option)
            for subset in (new["group"], "all"):
                t = stats[f, o, w, c, option, subset]
                t["n"] += 1
                t["base"] += original["calls"]
                t["calls"] += new["calls"]
                t["base_ok"] += original["outcome"] == "ok"
                t[new["outcome"]] += 1
                t["lost"] += original["outcome"] == "ok" and new["outcome"] != "ok"
                t["gained"] += original["outcome"] != "ok" and new["outcome"] == "ok"
                t["more"] += new["calls"] > original["calls"]
                t["less"] += new["calls"] < original["calls"]
                t["same"] += new["calls"] == original["calls"]
                t["new_wrong"] += original["outcome"] != "wrong" and new["outcome"] == "wrong"
                t["base_bytes"] += original["bytes"]
                t["bytes"] += new["bytes"]
    rows = [
        "fault order width cap method group".split()
        + "n base calls base_ok ok wrong stop lost gained more less same new_wrong base_bytes bytes".split()
    ]
    for k, v in sorted(stats.items()):
        rows.append(list(k) + [str(v[x]) for x in rows[0][6:]])
    return [list(map(str, row)) for row in rows]


if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] in ([], ["--build"])
    rows = compare()
    if "--build" in sys.argv:
        with (OUT / "extra.csv").open("x", newline="") as f:
            csv.writer(f).writerows(rows)
    with (OUT / "extra.csv").open() as f:
        assert list(csv.reader(f)) == rows
    print("paired diagnostics", sum(int(row[6]) for row in rows[1:] if row[5] == "all"))
