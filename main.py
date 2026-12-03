"""Console demo and shared example telemetry."""
import asyncio
import os

from types import SimpleNamespace
from almas_stdio.client import request

NORMAL_FOOD = {"sulfites_mg_kg": 4, "sulfites_limit_mg_kg": 20,
               "sorbate_mg_kg": 110, "sorbate_limit_mg_kg": 200}
SCENARIOS = {
    "Еда": {"food": {**NORMAL_FOOD, "sulfites_mg_kg": 32, "sorbate_mg_kg": 240}},
    "Биометрия": {"bio": {"baseline_hrv_ms": 60, "hrv_ms": [54, 48, 42], "skin_temp_delta_c": 0.4}},
    "Норма": {"food": NORMAL_FOOD,
              "bio": {"baseline_hrv_ms": 60, "hrv_ms": [60, 61, 60], "skin_temp_delta_c": 0.1},
              "signals": {"air": True, "water": True, "pulse": True, "posture": True}}}


async def demo():
    for name, packet in SCENARIOS.items():
        print(f"\n{name}", flush=True)
        result = await request("analyze_telemetry", {"packet": packet}, os.getenv("OPENAI_API_KEY", ""))
        report = SimpleNamespace(**result["value"])
        print(f"{report.color}: {report.verdict}")
        if report.articles or report.color != "Зеленый":
            print(report.trace["Исследователь"])
        for paper in report.articles:
            origin = "сохранённая подборка" if paper.get("saved") else "онлайн"
            print(f"  {paper['source']} ({origin}): {paper['title']} {paper['url']}")


if __name__ == "__main__":
    asyncio.run(demo())
