"""Replay paired trials and aggregate fault and latency measurements."""

import csv
import gzip
import hashlib
import io
import json
import statistics
import sys
from collections import Counter, defaultdict
from itertools import product, zip_longest
from pathlib import Path

from delay import ROOT, TASKS, decide, reference, schedule
from guard import decide as baseline
from rank_shift import RankShift
from service import FAULTS, MODES

R = ROOT / "results"
MAIN_RESULTS = ROOT.parent / "v4" / "results"
METHODS = ("target", "budget", "reuse", "combo")


def encoded(row):
    return (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def save(dest, data, build):
    if build:
        with dest.open("xb") as f:
            f.write(data)
    else:
        assert dest.read_bytes() == data, dest


def export(dest, rows, build):
    fp = io.StringIO()
    out = csv.DictWriter(fp, fieldnames=list(rows[0]))
    out.writeheader()
    out.writerows(rows)
    save(dest, fp.getvalue().encode(), build)


def trial(q, f, w, b, m, solver=decide):
    s = RankShift(q, f, w, b)
    events = solver(s.call, q, s.s, w, b, m)
    assert s.write is None or s.write == TASKS[q]["gold"]
    assert len(s.log) <= b + int(s.write is not None) and "REJECT" not in events
    return dict(
        q=q, fault=f, width=w, budget=b, method=m, ops=s.log, events=events, write=s.write
    )


def experiment(build):
    totals = []
    changes = []
    buf = io.BytesIO()
    with gzip.GzipFile(mode="wb", fileobj=buf, mtime=0) as gz:
        for f, w, b in product(("clean", "primary", "middle", "both"), (4, 8, 16), (4, 6, 8)):
            stats = defaultdict(Counter)
            pairs = defaultdict(Counter)
            for q in TASKS:
                records = {}
                for m in METHODS:
                    row = trial(q, f, w, b, m)
                    if m != "combo":
                        assert row == trial(q, f, w, b, m, baseline)
                    records[m] = row
                    gz.write(encoded(row))
                    t = stats[m]
                    ok = int(row["write"] is not None)
                    t.update(
                        n=1,
                        ok=ok,
                        wrong=0,
                        stop=1 - ok,
                        calls=len(row["ops"]),
                        reads=len(row["ops"]) - ok,
                        cut=int("CUT" in row["events"]),
                    )
                for a, z in [
                    ("target", "budget"),
                    ("target", "reuse"),
                    ("reuse", "combo"),
                    ("budget", "combo"),
                    ("target", "combo"),
                ]:
                    left, right = records[a], records[z]
                    x, y = bool(left["write"]), bool(right["write"])
                    d = len(right["ops"]) - len(left["ops"])
                    pairs[a, z].update(
                        gained=int(y and not x),
                        lost=int(x and not y),
                        delta=d,
                        same_ok_delta=d * int(x and y),
                        same_stop_delta=d * int(not x and not y),
                        less=int(d < 0),
                        equal=int(d == 0),
                        more=int(d > 0),
                    )
            for m, t in stats.items():
                totals.append(dict(fault=f, width=w, budget=b, method=m, **t))
            for (a, z), t in pairs.items():
                changes.append(dict(fault=f, width=w, budget=b, before=a, after=z, **t))
    dest = R / "paired.jsonl.gz"
    if build:
        save(dest, buf.getvalue(), True)
    else:
        assert gzip.decompress(dest.read_bytes()) == gzip.decompress(buf.getvalue())
    export(R / "conditions.csv", totals, build)
    export(R / "differences.csv", changes, build)
    n = sum(x["n"] for x in totals)
    assert n == 27648
    print("factorial trials", n)


def archive(build):
    stats = defaultdict(Counter)
    full = defaultdict(dict)
    seen = set()
    with gzip.open(MAIN_RESULTS / "episodes.jsonl.gz", "rt") as f:
        for line in f:
            row = json.loads(line)
            q, fa, o, w, b, m = (
                row[k] for k in ["q", "fault", "order", "width", "cap", "method"]
            )
            key = (fa, o, w, b, m)
            assert (q, key) not in seen
            seen.add((q, key))
            assert m in MODES or (m == "ordered" and fa == "clean" and o == "desc")
            st = (
                "stop"
                if row["write"] is None
                else "ok"
                if row["write"] == TASKS[q]["gold"]
                else "wrong"
            )
            assert st == row["outcome"]
            stats[key].update(n=1, calls=len(row["ops"]))
            stats[key][st] += 1
            if (fa, w, b, m) == ("clean", 8, "wide", "whole"):
                full[q][o] = row["calls"]
    assert len(seen) == 44816
    for row in csv.DictReader((MAIN_RESULTS / "summary.csv").open()):
        if row["group"] != "all":
            continue
        t = stats[row["fault"], row["order"], int(row["width"]), row["cap"], row["method"]]
        for k in ("ok", "wrong", "stop", "n", "calls"):
            assert int(row[k]) == t[k]
    rows = []
    for f, b, m in product(FAULTS, ("wide", "tight"), MODES):
        t = stats[f, "asc", 8, b, m]
        assert t["n"] == (65 if f == "ineligible" else 192)
        rows.append(
            dict(
                fault=f,
                budget=b,
                method=m,
                **{k: t[k] for k in ("n", "ok", "wrong", "stop", "calls")},
            )
        )
    assert sum(x["n"] for x in rows) == 31760
    export(R / "challenge.csv", rows, build)
    diffs = []
    for q, d in full.items():
        flags = TASKS[q]["flags"]
        only_last = len(flags) % 8 == 1
        gold = TASKS[q]["gold"]
        expected = int(only_last) * (int(gold == list(flags)[-1]) - int(gold == list(flags)[0]))
        assert d["desc"] - d["asc"] == expected
        if expected:
            diffs.append(dict(q=q, n=len(flags), gold=gold, **d))
    assert len(diffs) == 14
    export(R / "last_page.csv", diffs, build)
    print("original trials", len(seen), "challenge cells", len(rows), "last page", len(diffs))


def summarize(folder, build):
    meta = json.loads((folder / "environment.json").read_text())
    groups = defaultdict(list)
    with (folder / "delay.jsonl").open() as fp:
        for i, (job, line) in enumerate(zip_longest(schedule(), fp), 1):
            assert job and line
            r = json.loads(line)
            assert all(r[k] == v for k, v in job.items())
            assert (r["events"], r["ops"], r["write"]) == reference(job)
            assert r["ns"] > 0 and r["tx"] > 0 and r["rx"] > 0
            if r["rep"]:
                groups[r["fault"], r["method"], r["ms"]].append(r)
    assert i == meta["rows"] == 672
    rows = []
    for (f, m, ms), rs in sorted(groups.items()):
        vals = sorted(x["ns"] / 1e6 for x in rs)
        assert len(vals) == 30
        rows.append(
            dict(
                fault=f,
                method=m,
                added_ms=ms,
                n=len(vals),
                ok=sum(x["write"] is not None for x in rs),
                calls=sum(len(x["ops"]) for x in rs),
                mean_ms=round(statistics.mean(vals), 3),
                median_ms=round(statistics.median(vals), 3),
                p95_ms=round(vals[28], 3),
            )
        )
    assert len(rows) == 21
    export(folder / "latency.csv", rows, build)
    print("MCP trials", i, "measured", len(rows) * 30)


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1:] == ["--record-offline"]:
        archive(True)
        experiment(True)
    elif len(sys.argv) == 3 and sys.argv[1] == "--summarize":
        summarize(Path(sys.argv[2]), True)
    else:
        assert len(sys.argv) == 1
        for line in (ROOT / "manifest.sha256").read_text().splitlines():
            h, n = line.split("  ", 1)
            assert hashlib.sha256((ROOT / n).read_bytes()).hexdigest() == h, n
        archive(False)
        experiment(False)
        summarize(R, False)
        print("All supplemental checks passed.")
