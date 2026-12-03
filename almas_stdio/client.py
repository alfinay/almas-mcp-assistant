import asyncio
import os
import sys
from pathlib import Path
from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_transport import checked, exchange


async def request(name=None, arguments=None, key=""):
    env = {k: os.environ[k] for k in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "OPENAI_MODEL") if k in os.environ}
    if key:
        env["OPENAI_API_KEY"] = key
    params = StdioServerParameters(command=sys.executable, args=["-m", "almas_stdio.server"],
                                   cwd=str(Path(__file__).resolve().parents[1]), env=env)
    async with asyncio.timeout(65), stdio_client(params) as streams:
        result = await exchange(streams, name, arguments)
    return checked(result)

