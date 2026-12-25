"""Paired lookup order, switching costs and compact index sizes for Tables S7–S9."""

import argparse
import csv
import gzip
import io
import json
import sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "v5"))
from study import METHODS, TASKS, RankShift, decide, trial  # noqa: E402
from service import Server  # noqa: E402


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def table(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def load_trials():
    groups = defaultdict(dict)
    with gzip.open(ROOT / "v5/results/paired.jsonl.gz", "rt", encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            key = tuple(row[k] for k in ("fault", "width", "budget", "q"))
            assert row["method"] not in groups[key]
            assert row["write"] in (None, TASKS[row["q"]]["gold"])
            groups[key][row["method"]] = row
    assert len(groups) == 6912
    assert all(set(group) == set(METHODS) for group in groups.values())
    return groups


def replay(q, width, budget, method):
    """Record queried IDs and the read number at which the backup was requested."""
    server = RankShift(q, "middle", width, budget)
    lookups = []
    backup_read = None
    observed = {}
    versions = list(TASKS[q]["flags"])
    proposal = {}

    def call(op, args):
        nonlocal backup_read
        response = server.call(op, args)
        side = args.get("side")
        if op == "offer":
            if side == "B":
                backup_read = len(server.log)
            proposal[side] = response["v"]
            observed[side] = {u for u, _ in response["items"]} | {response["v"]}
        if op == "lookup":
            # Independently derive the eligible query range from the ordered catalog.
            higher = versions[versions.index(proposal[side]) + 1 :]
            missing = [u for u in higher if u not in observed[side]]
            if method == "target":
                missing.reverse()
            assert args["ids"] == missing[:width]
            observed[side].update(args["ids"])
            lookups.append([side, args["ids"]])
        return response

    events = decide(call, q, server.s, width, budget, method)
    record = dict(
        q=q,
        fault="middle",
        width=width,
        budget=budget,
        method=method,
        ops=server.log,
        events=events,
        write=server.write,
    )
    assert record == trial(q, "middle", width, budget, method)
    assert len(server.log) - int(server.write is not None) <= budget
    return record, dict(backup_read=backup_read, lookups=lookups, **record)


def order_comparison(groups):
    rows = []
    traces = io.BytesIO()
    for width, budget in product((4, 8, 16), (4, 6, 8)):
        totals = Counter()
        for q in TASKS:
            results = {}
            for method in ("target", "low"):
                record, trace = replay(q, width, budget, method)
                if method == "target":
                    assert record == groups["middle", width, budget, q][method]
                traces.write(encode(trace) + b"\n")
                results[method] = trace
                totals[method + "_ok"] += trace["write"] is not None
                totals[method + "_calls"] += len(trace["ops"])
            a, b = results["target"], results["low"]
            x, y = a["write"] is not None, b["write"] is not None
            totals["target_only"] += x and not y
            totals["low_only"] += y and not x
            if x != y:
                # With reuse off, proving the fixed optimal backup costs the same
                # number of batches under either order. The winner reached it first.
                win, lose = (a, b) if x else (b, a)
                assert win["backup_read"] is not None
                assert win["backup_read"] < (lose["backup_read"] or budget + 1)
        rows.append(dict(width=width, budget=budget, n=len(TASKS), **totals))
    return table(rows), traces.getvalue()


def switching(groups):
    """Positive savings count fewer business calls for E+R than for R."""
    rows = []
    for fault in ("clean", "primary", "middle", "both", "all"):
        t = Counter()
        for (case, _, _, _), group in groups.items():
            if fault not in (case, "all"):
                continue
            r, er = group["reuse"], group["combo"]
            x, y = r["write"] is not None, er["write"] is not None
            assert y == (x or group["budget"]["write"] is not None)
            saved = len(r["ops"]) - len(er["ops"])
            t.update(
                n=1,
                reuse_ok=int(x),
                combo_ok=int(y),
                gained=int(y and not x),
                lost=int(x and not y),
                reuse_calls=len(r["ops"]),
                combo_calls=len(er["ops"]),
                fewer=int(saved > 0),
                equal=int(saved == 0),
                more=int(saved < 0),
                both_ok_saved=saved if x and y else 0,
                both_stop_saved=saved if not x and not y else 0,
                changed_saved=saved if x != y else 0,
            )
        assert t["reuse_calls"] - t["combo_calls"] == sum(
            t[k] for k in ("both_ok_saved", "both_stop_saved", "changed_saved")
        )
        assert t["n"] == t["fewer"] + t["equal"] + t["more"]
        rows.append(dict(fault=fault, **t))
    return table(rows)


def index_sizes():
    rows = []
    for project, py in product(("idna", "scipy", "setuptools"), ("3.7.17", "3.12.3")):
        q = f"{project}@{py}"
        result = Server(q, "clean", "asc", 8, "wide").call("index", {})
        assert set(result) == {"q", "snapshot", "ids"}
        rows.append(dict(q=q, n=len(result["ids"]), json_bytes=len(encode(result))))
    return table(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", type=Path, help="Write a new directory instead of comparing."
    )
    args = parser.parse_args()
    groups = load_trials()
    order, traces = order_comparison(groups)
    files = {
        "order.csv": order,
        "order.jsonl.gz": traces,
        "switch.csv": switching(groups),
        "index.csv": index_sizes(),
    }
    if args.write:
        args.write.mkdir()
    for name, content in files.items():
        if args.write:
            data = gzip.compress(content, mtime=0) if name.endswith(".gz") else content
            (args.write / name).write_bytes(data)
        else:
            data = (HERE / name).read_bytes()
            if name.endswith(".gz"):
                data = gzip.decompress(data)
            if data != content:
                raise SystemExit("Comparison mismatch: " + name)
    print("Lookup order: 1728 pairs. Switching: 6912 pairs. Index sizes: 6 responses.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    main()
