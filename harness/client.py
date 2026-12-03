import asyncio
import json
from pathlib import Path
import sys
from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_transport import exchange, checked

ROOT = Path(__file__).resolve().parents[1]


async def request(tool=None, args=None):
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server/server.py")])
    async with asyncio.timeout(20), stdio_client(params) as streams:
        result = await exchange(streams, tool, args)
    return checked(result)["value"] if tool else result


def script_main(tool):
    print(json.dumps(asyncio.run(request(tool, json.load(sys.stdin))), ensure_ascii=True))
