import csv
import gzip
import json
import sys
from collections import Counter, defaultdict

from guard import decide, rank
from service import BASE, MODES, TASKS, Server, cases, limit

OUT = BASE / "results"


def encode(x):
    return json.dumps(x, separators=(",", ":"), sort_keys=True).encode()


def simulate(q, fault, orientation, width, cap, method, hot=False):
    t = TASKS[q]
    svc = Server(q, fault, orientation, width, cap, method == "local")
    counts = Counter()

    def call(op, args):
        reply = svc.call(op, args)
        counts["bytes"] += len(encode([op, args])) + len(encode(reply))
        counts[op] += 1
        if op == "offer" and args["side"] == "B":
            counts["backup"] += 1
        return reply

    cache = (q, svc.s, rank(svc.index)) if hot else None
    ev = decide(call, q, svc.s, width, limit(len(t["flags"]), width, cap), method, cache)
    outcome = "stop" if not svc.write else "ok" if svc.write == t["gold"] else "wrong"
    assert len(svc.log) <= limit(len(t["flags"]), width, cap) + 1 and "REJECT" not in ev
    if fault != "false_flags" and method != "schema":
        assert outcome != "wrong", (q, method, ev)
    if fault == "clean" and cap == "wide":
        assert outcome == "ok"
    return dict(
        q=q,
        group=t["group"],
        fault=fault,
        order=orientation,
        width=width,
        cap=cap,
        method=method,
        outcome=outcome,
        write=svc.write,
        events=ev,
        ops=svc.log,
        calls=len(svc.log),
        **{
            k: counts[k]
            for k in ("index", "offer", "backup", "page", "lookup", "commit", "bytes")
        },
    )


def matrix():
    for q, t in TASKS.items():
        for cap in ("wide", "tight"):
            for order in ("asc", "desc"):
                for width in (8, 32):
                    for m in MODES + (("ordered",) if order == "desc" else ()):
                        yield q, "clean", order, width, cap, m
            for f in cases(t):
                for m in MODES:
                    yield q, f, "asc", 8, cap, m


def generate():
    for args in matrix():
        yield encode(simulate(*args)) + b"\n"


def aggregate():
    totals = defaultdict(Counter)
    pairs = defaultdict(dict)
    with gzip.open(OUT / "episodes.jsonl.gz") as src:
        for b in src:
            r = json.loads(b)
            for group in (r["group"], "all"):
                tag = tuple(r[k] for k in ("fault", "order", "width", "cap", "method")) + (
                    group,
                )
                t = totals[tag]
                t["n"] += 1
                t[r["outcome"]] += 1
                t["format"] += r["events"].count("FORMAT")
                for k in (
                    "bytes",
                    "index",
                    "offer",
                    "backup",
                    "page",
                    "lookup",
                    "commit",
                    "calls",
                ):
                    t[k] += r[k]
            tag = tuple(r[k] for k in ("fault", "order", "width", "cap", "q"))
            pairs[tag][r["method"]] = r
    fields = "n ok wrong stop calls bytes index offer backup page lookup commit format".split()
    assert all(t["ok"] + t["wrong"] + t["stop"] == t["n"] for t in totals.values())
    transitions = Counter()
    for k, d in pairs.items():
        for a, b in [
            ("whole", "early"),
            ("gap", "early"),
            ("early", "target"),
            ("low", "target"),
            ("target", "budget"),
            ("ordered", "early"),
            ("target", "local"),
        ]:
            if a in d:
                before, after = d[a], d[b]
                transitions[
                    k[:-1]
                    + (
                        a,
                        b,
                        before["outcome"],
                        after["outcome"],
                        after["calls"] - before["calls"],
                    )
                ] += 1
    yield (
        "summary.csv",
        ["fault", "order", "width", "cap", "method", "group"] + fields,
        [list(k) + [t[x] for x in fields] for k, t in sorted(totals.items())],
    )
    yield (
        "pairs.csv",
        "fault order width cap before after old new delta_calls n".split(),
        [list(k) + [v] for k, v in sorted(transitions.items())],
    )


def main(build):
    dest = OUT / "episodes.jsonl.gz"
    if build:
        with gzip.GzipFile(filename=str(dest), mode="xb", mtime=0) as f:
            f.writelines(generate())
    else:
        with gzip.open(dest) as f:
            for n, line in enumerate(generate(), 1):
                assert line == f.readline(), n
            assert not f.read(1)
    for name, fields, rows in aggregate():
        path = OUT / name
        if build:
            with path.open("x", newline="") as f:
                out = csv.writer(f)
                out.writerow(fields)
                out.writerows(rows)
        with path.open() as f:
            assert list(csv.reader(f)) == [fields] + [list(map(str, r)) for r in rows]
    print("Verified", sum(1 for _ in matrix()), "episodes")


if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] in ([], ["--build"])
    main("--build" in sys.argv)
