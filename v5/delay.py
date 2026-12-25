"""Measure MCP round-trip latency with a fixed delay per service call."""

import asyncio
import json
import platform
import sys
import time
from importlib.metadata import version
from pathlib import Path

from guard5 import decide

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "v4"))
from service import TASKS, Server, limit  # noqa: E402


def schedule():
    blocks = [
        ("clean", "wide", ["whole", "early", "target"]),
        ("primary", "tight", ["target", "budget", "reuse", "combo"]),
    ]
    for rep in range(6):
        i = 0
        for name in ["idna", "scipy", "setuptools"]:
            for py in ["3.7.17", "3.12.3"]:
                q = name + "@" + py
                for fault, cap, modes in blocks:
                    a = (rep + i) % len(modes)
                    for j, method in enumerate(modes[a:] + modes[:a]):
                        delays = [0] if rep == 0 else [0, 20, 100]
                        k = (i + rep + j) % len(delays)
                        for ms in delays[k:] + delays[:k]:
                            yield dict(q=q, fault=fault, cap=cap, method=method, rep=rep, ms=ms)
                    i += 1


class WaitingServer(Server):
    def __init__(self, q, fault, *args):
        kind, delay = fault.split("/")
        self.delay = int(delay)
        super().__init__(q, kind, *args)

    def call(self, op, args):
        if self.delay:
            time.sleep(self.delay / 1000)
        return super().call(op, args)


def reference(r):
    q = r["q"]
    service = Server(q, r["fault"], "asc", 8, r["cap"])
    ev = decide(service.call, q, service.s, 8, service.left, r["method"])
    assert service.write is None or service.write == TASKS[q]["gold"]
    return ev, service.log, service.write


async def collect(out):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    out.mkdir(exist_ok=True)
    params = StdioServerParameters(
        command=sys.executable, args=["-B", str(ROOT / "delay.py"), "serve"]
    )
    loop = asyncio.get_running_loop()
    with (out / "delay.jsonl").open("x") as fp:
        async with stdio_client(params) as (rx, tx), ClientSession(rx, tx) as sess:
            init = await sess.initialize()
            await sess.list_tools()

            async def rpc(name, args):
                r = await sess.call_tool(name, args)
                assert not r.isError, r
                return (
                    r.structuredContent
                    if isinstance(r.structuredContent, dict)
                    else json.loads("".join(t.text for t in r.content if t.type == "text"))
                )

            def call(op, args):
                return asyncio.run_coroutine_threadsafe(rpc(op, args), loop).result(timeout=20)

            for i, r in enumerate(schedule(), 1):
                q = r["q"]
                b = limit(len(TASKS[q]["flags"]), 8, r["cap"])
                s = (
                    await rpc(
                        "reset",
                        dict(
                            q=q,
                            fault=r["fault"] + "/" + str(r["ms"]),
                            orientation="asc",
                            width=8,
                            cap=r["cap"],
                        ),
                    )
                )["snapshot"]
                start = time.perf_counter_ns()
                ev = await asyncio.to_thread(decide, call, q, s, 8, b, r["method"])
                ns = time.perf_counter_ns() - start
                audit = await rpc("audit", {})
                assert (ev, audit["ops"], audit["write"]) == reference(r)
                fp.write(json.dumps(dict(**r, ns=ns, events=ev, **audit)) + "\n")
                fp.flush()
                if i % 84 == 0:
                    print("matched", i, flush=True)
    meta = dict(
        sdk=version("mcp"),
        python=platform.python_version(),
        machine=platform.machine(),
        system=platform.system(),
        protocol=init.protocolVersion,
        rows=i,
    )
    with (out / "environment.json").open("x") as f:
        json.dump(meta, f, indent=2)
    print(meta)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Usage: python3 -B v5/delay.py OUTPUT_DIRECTORY")
    if sys.argv[1] == "serve":
        import wire

        wire.Server = WaitingServer
        asyncio.run(wire.serve())
    else:
        asyncio.run(collect(Path(sys.argv[1])))
