"""MCP server for measuring calls and UTF-8 frame sizes over stdio."""

import sys

from service import Server


async def serve():
    from io import TextIOWrapper

    import anyio
    from mcp.server.fastmcp import FastMCP
    from mcp.server.stdio import stdio_server

    active = None
    serial = 0
    raw = []

    class Reader:
        async def __aiter__(self):
            async for s in anyio.wrap_file(TextIOWrapper(sys.stdin.buffer, encoding="utf-8")):
                raw.append(len(s.encode()))
                yield s

    class Writer:
        def __init__(self):
            self.file = anyio.wrap_file(
                TextIOWrapper(sys.stdout.buffer, encoding="utf-8", newline="")
            )

        async def write(self, s):
            raw.append(len(s.encode()))
            await self.file.write(s)

        async def flush(self):
            await self.file.flush()

    app = FastMCP("candidate-pages", log_level="ERROR")

    @app.tool()
    def reset(q: str, fault: str, orientation: str, width: int, cap: str) -> dict:
        nonlocal active, serial
        serial += 1
        active = Server(q, fault, orientation, width, cap, False, serial)
        raw.clear()
        return {"snapshot": active.s}

    @app.tool()
    def audit() -> dict:
        # Exclude reset response and audit request. One request in flight at a time.
        sizes = raw[1:-1]
        assert len(sizes) == 2 * len(active.log)
        return dict(ops=active.log, write=active.write, tx=sum(sizes[::2]), rx=sum(sizes[1::2]))

    @app.tool()
    def index() -> dict:
        return active.call("index", {})

    @app.tool()
    def offer(side: str) -> dict:
        return active.call("offer", dict(side=side))

    @app.tool()
    def page(side: str, cursor: str) -> dict:
        return active.call("page", dict(side=side, cursor=cursor))

    @app.tool()
    def lookup(side: str, ids: list[str]) -> dict:
        return active.call("lookup", dict(side=side, ids=ids))

    @app.tool()
    def commit(q: str, snapshot: str, v: str, token: str) -> dict:
        return active.call("commit", dict(q=q, snapshot=snapshot, v=v, token=token))

    async with stdio_server(Reader(), Writer()) as (rx, tx):
        core = app._mcp_server
        await core.run(rx, tx, core.create_initialization_options())
