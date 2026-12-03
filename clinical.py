from typing import Annotated, Literal
from pydantic import Field

GREEN, YELLOW, RED = "Зеленый", "Желтый", "Красный"


def measure(unit, low, high):
    return Field(description=unit, ge=low, le=high, allow_inf_nan=False)


Age = Annotated[int, Field(description="Возраст взрослого, лет", ge=18, le=120)]
Sex = Literal["мужской", "женский"]


def card(label, value, color, detail, action, pmid):
    return dict(label=label, value=value, color=color, detail=detail, action=action,
                source=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/")


def warning(message):
    return dict(label="Проверка ввода", value="Нет оценки", color=YELLOW, detail=message,
                action="Проверьте единицы измерения и повторите ввод.")

