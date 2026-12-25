"""Validate proposals with optional early switching and evidence reuse."""

from functools import lru_cache
from math import ceil


class Invalid(ValueError):
    pass


class Stale(Invalid):
    pass


@lru_cache(maxsize=8192)
def key(v):
    """Compare the numeric release identifiers admitted by the frozen catalog."""
    fields = v.split(".")
    if not all(x.isascii() and x.isdecimal() for x in fields):
        raise Invalid("Expected a dotted numeric version")
    try:
        parts = [int(field) for field in fields]
    except ValueError as exc:
        raise Invalid("Version component exceeds the integer limit") from exc
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def require(value):
    if not value:
        raise Invalid()


def rank(ids):
    require(isinstance(ids, list) and ids and all(type(v) is str and v for v in ids))
    require(len({key(v) for v in ids}) == len(ids))
    return tuple(sorted(ids, key=key, reverse=True))


def check(order, known, v, mode="early"):
    """Prevalidated, descending unique order. Return verdict and unmet obligations."""
    cut = order.index(v)
    high = order[:cut]
    missing = [u for u in high if known.get(u) is None]
    if mode == "whole":
        all_missing = [u for u in order if known.get(u) is None]
        if all_missing:
            return "UNKNOWN", all_missing
    if mode == "gap" and any(u not in known for u in high):
        return "UNKNOWN", missing
    if known[v] is False or any(known.get(u) is True for u in high):
        return "FAIL", []
    if known[v] is None:
        missing.insert(0, v)
    return ("UNKNOWN", missing) if missing else ("PASS", [])


def bind(r, q, s):
    require(type(r) is dict)
    if r.get("q") != q or r.get("snapshot") != s:
        raise Stale()


def merge(known, rows, scope):
    require(type(rows) is list)
    added = {}
    for row in rows:
        require(type(row) is list and len(row) == 2)
        u, b = row
        require(type(u) is str and u and (scope is None or u in scope))
        require((b is None or type(b) is bool) and u not in added)
        if u in known and known[u] is not None:
            require(b is None or known[u] == b)
        added[u] = b
    for u, b in added.items():
        if b is not None or u not in known:
            known[u] = b


def decide(call, q, s, width, budget, mode, cached=None):
    reuse = mode in ("reuse", "low_reuse", "combo")
    cut = mode in ("budget", "combo")
    left = budget
    events = []

    def get(op, **kw):
        nonlocal left
        require(left > 0)
        left -= 1
        r = call(op, kw)
        bind(r, q, s)
        return r

    def submit(v, token):
        response = call("commit", dict(q=q, snapshot=s, v=v, token=token))
        events.append("COMMIT" if response.get("ok") else "REJECT")
        return events

    order = scope = None
    if mode not in ("ordered", "schema"):
        try:
            if cached is None:
                order = rank(get("index")["ids"])
            else:
                cq, cs, order = cached
                if (cq, cs) != (q, s):
                    raise Stale()
            scope = set(order)
        except (Invalid, KeyError):
            return ["BAD_INDEX"]
    # Only ID lookups are reusable. Each offer carries its own commit token.
    validated = {}
    for side in ("A", "B"):
        obs = None
        for attempt in range(2):
            if not left:
                return events + ["LIMIT"]
            try:
                first = get("offer", side=side)
                known = {}
                merge(known, first.get("items"), scope)
                v = first.get("v")
                require(
                    type(v) is str and v and type(first.get("token")) is str and first["token"]
                )
                merge(known, [[v, first["eligible"]]], scope)
                obs = first
                break
            except Stale:
                return events + ["STALE"]
            except (KeyError, Invalid):
                events.append("FORMAT")
        if obs is None:
            continue
        if mode == "schema":
            return submit(v, obs["token"])
        if reuse:
            try:
                merge(known, [[k, b] for k, b in validated.items()], scope)
            except Invalid:
                return events + ["CONFLICT"]
        seen = set()
        while True:
            if mode == "ordered":
                # Only valid with the extra trusted guarantee of a complete descending prefix.
                best = next((u for u, b in obs["items"] if b is True), None)
                if best is not None:
                    verdict = "PASS" if best == v else "FAIL"
                else:
                    verdict = "UNKNOWN"
            elif mode == "local":
                best = next((u for u in order if known.get(u) is True), None)
                unknown = [
                    u
                    for u in order
                    if known.get(u) is None and (best is None or key(u) > key(best))
                ]
                if not unknown:
                    if best is None:
                        return events + ["NO_CHOICE"]
                    return submit(best, "local")
                verdict = "UNKNOWN"
            else:
                verdict, unknown = check(
                    order, known, v, "whole" if mode == "all_ids" else mode
                )
            events.append(side + ":" + verdict)
            if verdict == "PASS":
                return submit(v, first["token"])
            if verdict == "FAIL":
                break
            if not left:
                return events + ["LIMIT"]
            try:
                if mode in (
                    "target",
                    "low",
                    "budget",
                    "combo",
                    "local",
                    "reuse",
                    "all_ids",
                    "low_reuse",
                ):
                    if cut and ceil(len(unknown) / width) > left:
                        events.append("CUT")
                        break
                    ids = (unknown[::-1] if mode in ("low", "low_reuse") else unknown)[:width]
                    obs = get("lookup", side=side, ids=ids)
                    if obs.get("unavailable"):
                        break
                    require(
                        len(obs["items"]) == len(ids) and [r[0] for r in obs["items"]] == ids
                    )
                    merge(known, obs["items"], scope)
                    if reuse:
                        validated.update({u: known[u] for u in ids if known[u] is not None})
                    if any(known[u] is None for u in ids):
                        break
                else:
                    cursor = obs["cursor"]
                    if not cursor:
                        break
                    require(type(cursor) is str and cursor not in seen)
                    seen.add(cursor)
                    obs = get("page", side=side, cursor=cursor)
                    if obs.get("unavailable"):
                        break
                    merge(known, obs["items"], scope)
            except Stale:
                return events + ["STALE"]
            except (KeyError, Invalid, IndexError, TypeError):
                return events + ["INVALID"]
    return events + ["STOP"]
