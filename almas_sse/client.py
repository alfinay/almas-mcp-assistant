import asyncio
import math
from mcp.client.sse import sse_client
from mcp_transport import exchange, checked

URL = "http://127.0.0.1:8000/sse"


class Sanitizer:
    @staticmethod
    def prepare(arguments, schema):
        values = dict(arguments or {})
        for key, spec in schema.get("properties", {}).items():
            if key not in values or values[key] is None or values[key] == "":
                if "default" in spec:
                    values[key] = spec["default"]
                elif key in schema.get("required", []):
                    raise ValueError("Заполните обязательный параметр: " + key)
                continue
            raw = values[key]
            kind = spec.get("type")
            if kind == "boolean":
                lookup = {"true": True, "false": False, "1": True, "0": False, "да": True, "нет": False}
                token = str(raw).strip().lower()
                if token not in lookup:
                    raise ValueError("Ожидается да/нет: " + key)
                values[key] = lookup[token]
            elif kind in ("number", "integer"):
                val = float(str(raw).strip().replace(",", "."))
                if not math.isfinite(val) or (kind == "integer" and not val.is_integer()):
                    raise ValueError("Некорректное число: " + key)
                values[key] = int(val) if kind == "integer" else val
        return values


async def request(name=None, arguments=None):
    for attempt in range(3):
        connected = False
        try:
            async with asyncio.timeout(10), sse_client(URL, timeout=3) as streams:
                connected = True
                result = await exchange(streams, name, arguments, Sanitizer.prepare)
            return checked(result)
        except Exception as exc:
            if connected:
                raise
            if attempt == 2:
                raise ConnectionError("Порт 8000 недоступен. Запустите python -m almas_sse.server") from exc
            await asyncio.sleep(0.25 * (attempt + 1))

