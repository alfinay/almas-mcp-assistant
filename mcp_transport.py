"""Observe the actual SDK envelopes at the transport boundary."""
import json
from mcp import ClientSession
from mcp.server.fastmcp.exceptions import ToolError


class ObservedStream:
    def __init__(self, stream, capture):
        self.stream, self.capture = stream, capture

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.stream.aclose()

    def __aiter__(self):
        return self

    async def __anext__(self):
        msg = await self.stream.__anext__()
        self.capture(msg)
        return msg

    async def send(self, msg):
        self.capture(msg)
        await self.stream.send(msg)


async def exchange(streams, name=None, arguments=None, prepare=None, packets=None):
    if packets is None:
        packets = {}
    def capture(msg):
        if not hasattr(msg, "message"):
            return
        body = msg.message.model_dump(mode="json", by_alias=True, exclude_none=True)
        if body.get("method") == "tools/call":
            packets["request"] = body
        elif "request" in packets and body.get("id") == packets["request"]["id"] and ("result" in body or "error" in body):
            packets["response"] = body

    async with ClientSession(*(ObservedStream(s, capture) for s in streams[:2])) as session:
        await session.initialize()
        listing = await session.list_tools()
        tools = list(listing.tools)
        while listing.nextCursor:
            listing = await session.list_tools(cursor=listing.nextCursor)
            tools.extend(listing.tools)
        if name is None:
            return [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]
        selected = next((t for t in tools if t.name == name), None)
        if not selected:
            raise ValueError("Инструмент отсутствует в tools/list: " + name)
        args = prepare(arguments, selected.inputSchema) if prepare else arguments
        reply = await session.call_tool(name, args)
        if reply.isError:
            return {"error": " ".join(getattr(c, "text", "") for c in reply.content), "packets": packets}
        value = reply.structuredContent
        if value is None:
            content = [getattr(c, "text", "") for c in reply.content]
            try:
                value = json.loads(content[0]) if len(content) == 1 else content
            except ValueError:
                value = content[0]
        return {"value": value, "packets": packets}


def checked(result):
    if isinstance(result, dict) and "error" in result:
        exc = ToolError(result["error"])
        exc.packets = result["packets"]
        raise exc
    return result

