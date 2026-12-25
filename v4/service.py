"""Frozen-catalog service. Proposal authorization is server-side state, not a signature."""

import json
from hashlib import sha256
from math import ceil
from pathlib import Path

BASE = Path(__file__).resolve().parent
TASKS = json.loads((BASE / "data" / "cases.json").read_text())["tasks"]
MODES = ("whole", "gap", "early", "target", "low", "budget", "local", "schema")
FAULTS = (
    "bad_once",
    "bad_always",
    "stale",
    "primary",
    "backup",
    "both",
    "bad_backup",
    "visible",
    "ineligible",
    "false_flags",
    "outage",
)


def cases(t):
    flags = t["flags"]
    good = [v for v in flags if flags[v]]
    for m in FAULTS:
        if m in ("primary", "backup", "both", "bad_backup", "false_flags") and len(good) < 2:
            continue
        if m == "visible" and len(good) < 3:
            continue
        if m == "ineligible" and not any(not flags[v] for v in list(flags)[:-1]):
            continue
        yield m


def limit(n, width, cap):
    return 4 if cap == "tight" else 2 * ceil(n / width) + 6


def index_ids(flags):
    # Input is PEP 440 ascending. Index lists membership only, in lexical order.
    return sorted(flags)


class Server:
    def __init__(self, q, fault, orientation, width, cap, local=False, round_id=0):
        self.q = q
        self.flags = TASKS[q]["flags"].copy()
        self.ids = list(self.flags)
        self.good = [v for v in self.ids if self.flags[v]]
        self.fault = fault
        self.width = width
        self.local = local
        self.round_id = round_id
        self.s = sha256(("v4/" + q + "/" + str(self.flags)).encode()).hexdigest()[:18]
        self.rows = self.ids if orientation == "asc" else self.ids[::-1]
        self.index = index_ids(self.flags)
        self.left = limit(len(self.ids), width, cap)
        self.issued = {}
        self.cursors = {}
        self.write = None
        self.offers = 0
        self.log = []
        if fault == "false_flags":
            self.flags[self.good[-1]] = False

    def page(self, side, pos):
        end = pos + self.width
        cursor = None
        if end < len(self.rows):
            cursor = sha256(f"{self.round_id}/{side}/{end}".encode()).hexdigest()[:18]
            self.cursors[cursor] = (side, end)
        return dict(items=[[u, self.flags[u]] for u in self.rows[pos:end]], cursor=cursor)

    def call(self, op, args):
        self.log.append(op)
        assert self.write is None
        if op == "commit":
            v = args["v"]
            right = (self.local and args["token"] == "local") or self.issued.get(
                args["token"]
            ) == v
            allowed = (
                right and args["q"] == self.q and args["snapshot"] == self.s and v in self.flags
            )
            if allowed:
                self.write = v
            return {"ok": allowed}
        self.left -= 1
        assert self.left >= 0
        hdr = dict(q=self.q, snapshot=self.s)
        if op == "index":
            return dict(hdr, ids=self.index)
        side = args["side"]
        assert side in ("A", "B")
        a = side == "A"
        m = self.fault
        if op == "offer":
            self.offers += 1
            if m == "stale" and a:
                hdr["snapshot"] = "expired"
            if a and (
                m in ("bad_always", "bad_backup") or (m == "bad_once" and self.offers == 1)
            ):
                return dict(hdr, items="malformed")
            choice = self.good[-1]
            if (
                (a and m == "primary")
                or (not a and m in ("backup", "bad_backup"))
                or m in ("both", "false_flags")
            ):
                choice = self.good[-2]
            if a and m in ("visible", "ineligible"):
                # Only a small fragment was returned. A continuation starts at page zero.
                if m == "visible":
                    choice = self.good[-3]
                    extra = [self.good[-2]]
                else:
                    choice = next(u for u in self.ids[:-1] if not self.flags[u])
                    extra = []
                self.cursors["start"] = (side, 0)
                out = dict(items=[[u, self.flags[u]] for u in extra], cursor="start")
            else:
                out = self.page(side, 0)
            token = sha256(
                f"{self.q}/{self.s}/{side}/{choice}/{self.round_id}/{self.offers}".encode()
            ).hexdigest()[:24]
            self.issued[token] = choice
            return dict(hdr, **out, token=token, v=choice, eligible=self.flags[choice])
        assert op in ("page", "lookup")
        if m == "outage":
            return dict(hdr, unavailable=True)
        if op == "page":
            owner, pos = self.cursors.pop(args["cursor"])
            assert owner == side
            return dict(hdr, **self.page(side, pos))
        ids = args["ids"]
        assert 0 < len(ids) <= self.width and len(ids) == len(set(ids))
        return dict(hdr, items=[[u, self.flags[u]] for u in ids])
