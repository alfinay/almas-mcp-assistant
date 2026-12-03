"""Dedicated two-tool stdio server. Launch by file path beside legacy mcp_server.py."""
from typing import Annotated, Literal
from pydantic import Field
from mcp.server.fastmcp import FastMCP

server = FastMCP("Алмас Harness")
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Concentration = Annotated[float, Field(ge=0, allow_inf_nan=False)]


@server.tool()
def evaluate_product_safety(product: Literal["свежий шпинат", "замороженный шпинат"],
                            nitrates_mg_kg: Concentration, sulfites_mg_kg: Concentration,
                            sulfite_reference_mg_kg: Positive) -> dict:
    """Максимальное отношение измерения к ориентиру. Сульфитный ориентир задаёт пользователь."""
    limit = {"свежий шпинат": 3500, "замороженный шпинат": 2000}[product]
    row = dict(product=product, nitrate_limit=limit, sulfite_reference=sulfite_reference_mg_kg,
               units="мг/кг", nitrate_source="ЕС 2023/915, приложение I, 6.1; розничный продукт",
               sulfite_source="Пользовательский ориентир для демонстрации")
    return {"risk_index": max(nitrates_mg_kg / limit, sulfites_mg_kg / sulfite_reference_mg_kg),
            "norm_row": row}


@server.tool()
def evaluate_biometry_trend(hrv_baseline_ms: Positive, hrv_ms: Positive,
                            skin_baseline_c: Annotated[float, Field(ge=15, le=45)],
                            skin_c: Annotated[float, Field(ge=15, le=45)]) -> dict:
    """Учебный сигнал относительно личной базы. Цвет отражает сочетание изменений."""
    change = (hrv_ms - hrv_baseline_ms) / hrv_baseline_ms * 100
    delta = round(skin_c - skin_baseline_c, 6)
    flags = int(change <= -20) + int(delta >= 0.3)
    return dict(hrv_change_percent=round(change, 2), skin_delta_c=delta,
                code=("Зеленый", "Желтый", "Красный")[flags], method="Учебный сигнал; цвет не определяет заболевание.")


if __name__ == "__main__":
    server.run(transport="stdio")
