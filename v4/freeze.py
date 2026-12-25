"""Rebuild the frozen task set from archived PyPI Simple API metadata."""

import gzip
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import parse_sdist_filename
from packaging.version import Version

ROOT = Path(__file__).resolve().parent
D = ROOT / "data"
targets = "3.7.17 3.8.18 3.9.18 3.10.14 3.11.9 3.12.3".split()


def build():
    tasks, funnel, releases, skipped = {}, {}, {}, []
    for i, name in enumerate((D / "projects.txt").read_text().split()):
        src = json.loads(gzip.decompress((D / (name + ".json.gz")).read_bytes()))
        assert src["url"] == "https://pypi.org/simple/" + name + "/"
        records = defaultdict(list)
        stats = Counter()
        for f, s, t, y, h in src["source_rows"]:
            if not t or t[:10] >= "2026-01-01":
                stats["outside"] += 1
                continue
            if y is not False:
                stats["yanked"] += 1
                continue
            if not s or not s.strip():
                stats["unspecified"] += 1
                continue
            if not re.search(r"-[0-9]+(?:\.[0-9]+)*(?:\.tar\.gz|\.zip)$", f):
                stats["non_numeric"] += 1
                continue
            pkg, v = parse_sdist_filename(f)
            assert pkg == name and len(h) == 64
            try:
                spec = SpecifierSet(s)
            except InvalidSpecifier:
                stats["invalid_spec"] += 1
                continue
            records[v].append((str(spec), f, h))
        kept = {}
        for v, rows in sorted(records.items()):
            if len({row[0] for row in rows}) != 1:
                stats["conflict"] += len(rows)
                continue
            stats["duplicate"] += len(rows) - 1
            kept[str(v)] = min(rows)[0]
        stats["kept"] = len(kept)
        assert sum(stats.values()) == len(src["source_rows"])
        funnel[name] = stats
        releases[name] = kept
        for py in targets:
            key = name + "@" + py
            flags = {k: SpecifierSet(s).contains(Version(py)) for k, s in kept.items()}
            eligible = [k for k in kept if flags[k]]
            if not eligible:
                skipped.append(key)
                continue
            tasks[key] = dict(
                group="old" if i < 20 else "new", flags=flags, gold=max(eligible, key=Version)
            )
    return dict(funnel=funnel, releases=releases, no_solution=skipped, tasks=tasks)


if __name__ == "__main__":
    doc = build()
    body = (json.dumps(doc, indent=1) + "\n").encode()
    path = D / "cases.json"
    if sys.argv[1:] == ["--build"]:
        with path.open("xb") as f:
            f.write(body)
    assert body == path.read_bytes()
    print(hashlib.sha256(body).hexdigest(), len(doc["tasks"]), doc["no_solution"])
    print(sum((Counter(x) for x in doc["funnel"].values()), Counter()))
    print({k: len(v) for k, v in doc["releases"].items()})
