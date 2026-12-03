import logging
import os
import sys
from dataclasses import asdict
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from agents import check_label, run_pipeline
from clinical import Age, Sex, GREEN, YELLOW, RED, card, measure
from food_profile import ALLERGIES, CONDITIONS, custom_rule
from mcp_server import search_medrxiv, search_pubmed
from products import find_product

mcp = FastMCP("Алмас stdio")
mcp.tool()(search_pubmed)
mcp.tool()(search_medrxiv)


@mcp.tool()
def assess_food_toxin_risk(
    nitrates: Annotated[float, measure("Нитраты, мг/кг", 0, 100000)],
    nitrate_limit: Annotated[float, measure("Предел нитратов для этого продукта, мг/кг", 0.01, 100000)],
    sulfites: Annotated[float, measure("Сульфиты, мг/кг", 0, 100000)],
    sulfite_limit: Annotated[float, measure("Предел сульфитов, мг/кг", 0.01, 100000)],
    preservative: Annotated[float, measure("Другой консервант, мг/кг", 0, 100000)],
    preservative_limit: Annotated[float, measure("Предел этого консерванта, мг/кг", 0.01, 100000)],
    allergen_present: Annotated[bool, Field(description="В составе подтверждён ваш аллерген")],
) -> dict:
    """Пищевая нагрузка: отношение концентрации к заданному пределу и отметка аллергена."""
    ratios = {"нитраты": nitrates/nitrate_limit, "сульфиты": sulfites/sulfite_limit,
              "консервант": preservative/preservative_limit}
    peak = max(ratios.values())
    return card("Максимальная доля предела", f"{peak:.2f} ×", RED if peak > 1 or allergen_present else GREEN,
                ", ".join(f"{k} {v:.2f} ×" for k,v in ratios.items()) + (". Отмечен аллерген." if allergen_present else "."),
                "При превышении или известном аллергене выберите альтернативу. Пределы задаются для конкретной категории продукта.", "3379229")


@mcp.tool()
def calculate_bmi_metabolic_risk(weight_kg: Annotated[float, measure("Вес взрослого, кг", 15, 500)],
                                height_cm: Annotated[float, measure("Рост, см", 80, 250)]) -> dict:
    """Индекс массы тела (BMI) у взрослых. Скрининговый показатель для обсуждения метаболического риска."""
    bmi = weight_kg / (height_cm / 100) ** 2
    return card("ИМТ, кг/м²", round(bmi, 1), GREEN if 18.5 <= bmi < 25 else YELLOW,
                "Масса в килограммах разделена на квадрат роста в метрах.",
                "Оцените показатель вместе с окружностью талии и анамнезом. При беременности применяют другую интерпретацию.", "27423262")


@mcp.tool()
def calculate_ckd_epi(age: Age, sex: Sex, creatinine: Annotated[float, measure("Креатинин сыворотки, мкмоль/л", 5, 3000)]) -> dict:
    """Расчёт СКФ по CKD-EPI 2021 для взрослых со стабильным креатинином."""
    female = sex == "женский"
    ratio = creatinine / 88.4 / (0.7 if female else 0.9)
    gfr = 142 * min(ratio, 1)**(-0.241 if female else -0.302) * max(ratio, 1)**-1.2 * 0.9938**age * (1.012 if female else 1)
    return card("рСКФ, мл/мин/1,73 м²", round(gfr, 1), RED if gfr < 15 else YELLOW if gfr < 60 else GREEN,
                "Оценка фильтрации по возрасту, полу и креатинину; одно значение не устанавливает хроническую болезнь почек.",
                "Сопоставьте с предыдущими анализами и альбуминурией вместе с врачом.", "34554658")


@mcp.tool()
async def list_calculators() -> dict:
    """Справочник методик, границ и единиц измерения калькуляторов stdio."""
    return {t.name: {"method": t.description, "parameters": t.inputSchema["properties"]}
            for t in await mcp.list_tools() if t.name.startswith(("assess_", "calculate_"))}


@mcp.tool()
def lookup_product(code: str) -> dict:
    """Поиск состава продукта по штрихкоду Open Food Facts."""
    name, label = find_product(code)
    return {"name": name, "label": label}


@mcp.tool()
async def inspect_label(name: str, ingredients: str, allergies: list[str], conditions: list[str],
                        personal: dict[str, list[str]]) -> dict:
    """Проверка этикетки с личным пищевым профилем."""
    rules = [ALLERGIES.get(a) or custom_rule("Аллергия: " + a, a) for a in allergies]
    rules.extend(CONDITIONS[c] for c in conditions if c in CONDITIONS)
    rules.extend(custom_rule(reason, term) for reason, terms in personal.items() for term in terms)
    try:
        return asdict(await check_label(name, ingredients, os.getenv("OPENAI_API_KEY", ""), rules))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool()
async def analyze_telemetry(packet: dict) -> dict:
    """Анализ телеметрии тремя ролями Алмаса, с поиском через MCP."""
    try:
        return asdict(await run_pipeline(packet, os.getenv("OPENAI_API_KEY", "")))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    logging.basicConfig(stream=sys.stderr)
    mcp.run(transport="stdio")

