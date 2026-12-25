"""Recompute eligibility and verify the recorded decisions and call counts."""

import gzip
import hashlib
import json
import operator
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def hashes(p, base):
    for line in (ROOT / p).read_text().splitlines():
        expected, name = line.split("  ", 1)
        assert hashlib.sha256((base / name).read_bytes()).hexdigest() == expected, name


def num(v):
    a = tuple(int(i) for i in v.split("."))
    return a + (0,) * (6 - len(a))


def eligible(py, spec):
    for part in spec.split(","):
        sign, bound = re.fullmatch(r"(>=|<|!=)([0-9.]+(?:[*])?)", part).groups()
        if bound.endswith(".*"):
            assert sign == "!="
            if py.startswith(bound[:-1]):
                return False
        elif not {">=": operator.ge, "<": operator.lt, "!=": operator.ne}[sign](
            num(py), num(bound)
        ):
            return False
    return True


def labels():
    d = json.loads((ROOT / "data/cases.json").read_text())
    n = 0
    for q, t in d["tasks"].items():
        name, py = q.split("@")
        source = d["releases"][name]
        flags = {v: eligible(py, s) for v, s in source.items()}
        assert list(t["flags"]) == sorted(source, key=num)
        assert (
            flags == t["flags"]
            and max((v for v, b in flags.items() if b), key=num) == t["gold"]
        )
        n += len(flags)
    print("independent candidate checks", n)
    assert n == 16356
    # Audit all actual writes and check call accounting, independent of the generator.
    total = Counter()
    with gzip.open(ROOT / "results/episodes.jsonl.gz", "rt") as stream:
        for line in stream:
            r = json.loads(line)
            truth = d["tasks"][r["q"]]["gold"]
            status = "stop" if r["write"] is None else "ok" if r["write"] == truth else "wrong"
            assert r["outcome"] == status
            assert (
                r["calls"]
                == len(r["ops"])
                == sum(r[x] for x in ["offer", "lookup", "page", "index", "commit"])
            )
            assert r["commit"] == int(r["write"] is not None)
            if r["cap"] == "tight":
                assert r["calls"] - r["commit"] <= 4
            total[r["method"], status] += 1
    assert sum(total.values()) == 44816


def run(*args):
    subprocess.run([sys.executable, "-B", *args], cwd=ROOT, check=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:]:
        raise SystemExit("python3 -B verify.py")
    hashes("manifest.sha256", ROOT)
    labels()
    run("-m", "unittest", "test_v4")
    for name in ("offline", "extra", "cache_control"):
        run(name + ".py")
    print("Main study verified.")
