"""Three roles shared by the Streamlit and console entry points."""
import asyncio
import json
import os
import re
import ssl
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import httpx
from food_profile import label_hits
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class SensorModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Food(SensorModel):
    sulfites_mg_kg: float = Field(ge=0)
    sulfites_limit_mg_kg: float = Field(gt=0)
    sorbate_mg_kg: float = Field(ge=0)
    sorbate_limit_mg_kg: float = Field(gt=0)


class Bio(SensorModel):
    baseline_hrv_ms: float = Field(gt=0)
    hrv_ms: list[float] = Field(min_length=3, max_length=3)
    skin_temp_delta_c: float


class Packet(SensorModel):
    food: Food | None = None
    bio: Bio | None = None
    signals: dict[Literal["air", "water", "pulse", "posture"], bool] = Field(default_factory=dict)


async def check_label(name, ingredients, key="", rules=()):
    if not name.strip() or not ingredients.strip():
        raise ValueError("Для проверки заполните название и состав с упаковки.")
    patterns = {
        "сульфиты": r"\b(?:[eе][\s-]*22[0-8]\b|\w*сульфит\w*|диоксид\s+серы|\w*sul(?:f|ph)it\w*|sul(?:f|ph)ur dioxide)",
        "сорбаты": r"\b(?:[eе][\s-]*20[0-3]\b|сорбат\w*|сорбинов\w*\s+кислот\w*|sorbates?\b|sorbic acid)",
    }
    matches = [group for group, pattern in patterns.items() if re.search(pattern, ingredients, re.I)]
    hits = label_hits(ingredients, rules)
    if hits:
        details = "\n".join(f"{rule.reason} → «{word}»" for rule, word in hits)
        if matches:
            details += "\nТакже упомянуты добавки: " + ", ".join(matches) + "."
        finding = Finding("Желтый", "Есть совпадения с вашим профилем.",
                          hits[0][0].query, "Сверьте отмеченные слова и предупреждения о следах с упаковкой.")
        articles, log = await research(finding, key)
        report = safety_filter([finding], articles, log)
        report.trace["Аналитик телеметрии"] = details
        report.trace["Фильтр безопасности и этики"] = "Отмечены слова этикетки, включая возможные следы и отрицания. Количество вещества и индивидуальная переносимость по тексту не определяются."
        report.label_details = details
        return report
    if rules and not matches:
        return Report("Сверьте этикетку", "Совпадений со словарём профиля и двумя группами добавок не найдено. Проверьте также предупреждения о следах на упаковке.",
                      {"Аналитик телеметрии": "Проверены правила профиля и добавки.",
                       "Исследователь": "Поиск не требовался.",
                       "Фильтр безопасности и этики": "Состав карточки или словарь могут быть неполными."})
    if not matches:
        return Report("Зеленый", "В тексте состава не распознаны обозначения сульфитов или сорбатов.",
                      {"Аналитик телеметрии": "Проверены названия на русском и английском и E-коды.",
                       "Исследователь": "Поиск не требовался.",
                       "Фильтр безопасности и этики": "Вывод относится только к введённому тексту и двум группам добавок."})
    sulfites = "сульфиты" in matches
    finding = Finding("Желтый", "В составе есть упоминание: " + ", ".join(matches) + ".",
                      "(sulfites OR sulphites) AND food AND sensitivity" if sulfites else "sorbate AND food preservatives",
                      "Сверьте формулировку с упаковкой. По перечню ингредиентов нельзя установить превышение.",
                      "food" if sulfites else "")
    articles, log = await research(finding, key)
    result = safety_filter([finding], articles, log)
    result.trace["Фильтр безопасности и этики"] = "Проверено упоминание добавки. Для сравнения с пределом требуется измеренная концентрация."
    return result


@dataclass
class Finding:
    color: str
    observation: str
    query: str
    action: str
    reference_topic: str = ""


@dataclass
class Report:
    color: str
    verdict: str
    trace: dict[str, str]
    articles: list[dict] = field(default_factory=list)
    label_details: str = ""


def analyze(data):
    try:
        packet = Packet.model_validate(data)
    except ValidationError as exc:
        issue = exc.errors()[0]
        raise ValueError(f"Проверьте поле {'.'.join(map(str, issue['loc'])) or 'JSON'}: {issue['msg']}") from exc
    if not (packet.food or packet.bio or packet.signals):
        raise ValueError("Добавьте хотя бы один блок измерений: food, bio или signals.")
    findings = []
    if food := packet.food:
        excess = []
        if food.sulfites_mg_kg > food.sulfites_limit_mg_kg:
            excess.append("сульфиты")
        if food.sorbate_mg_kg > food.sorbate_limit_mg_kg:
            excess.append("сорбат")
        if excess:
            sulfites = "сульфиты" in excess
            findings.append(Finding("Красный", "Выше заданного предела: " + ", ".join(excess) + ".",
                "(sulfites OR sulphites) AND food AND sensitivity" if sulfites else "sorbate AND food preservatives",
                "Пока состав уточняется, можно выбрать другую выпечку.", "food" if sulfites else ""))
    if bio := packet.bio:
        a, b, c = bio.hrv_ms
        if min(a, b, c) <= 0:
            raise ValueError("Значения HRV в миллисекундах должны быть положительными.")
        changes = []
        if bio.baseline_hrv_ms > a > b > c:
            changes.append("HRV снижается три дня подряд")
        if bio.skin_temp_delta_c >= 0.3:
            changes.append(f"температура кожи выше личной базы на {bio.skin_temp_delta_c:g} °C")
        if changes:
            findings.append(Finding("Желтый", "; ".join(changes) + ".",
                'wearable AND ("heart rate variability" OR "skin temperature")',
                "Повторите измерение в привычных условиях. Если изменения сохранятся, обсудите с врачом, нужны ли анализы.", "bio"))
    channels = {"air": ("воздух", "indoor air quality monitoring"), "water": ("вода", "drinking water quality monitoring"),
                "pulse": ("пульс", "wearable heart rate monitoring"), "posture": ("осанка", "wearable posture monitoring")}
    for name, within_range in packet.signals.items():
        if not within_range:
            label, query = channels[name]
            findings.append(Finding("Желтый", f"Канал «{label}» вне настроенного диапазона.",
                                    query, "Проверьте показание повторным измерением."))
    return findings


# Verified reading for the two demo topics when a remote service is unavailable.
READING = {
    "food": [
        ("3379229", "Sensitivity to sulfited foods among sulfite-sensitive subjects with asthma.",
         "Авторы изучали реакции на продукты у людей с установленной чувствительностью к сульфитам."),
        ("15330554", "Sulfites—a food and drug administration review of recalls and reported adverse events.",
         "Авторы анализировали отзывы продуктов и сообщения о реакциях на сульфиты.")],
    "bio": [
        ("35236896", "Detection of COVID-19 using multimodal data from a wearable device: results from the first TemPredict Study.",
         "В исследовании сравнивали несколько сигналов носимого устройства, включая температуру."),
        ("38380580", "Using a wearable patch to develop a digital monitoring biomarker of inflammation in response to LPS challenge.",
         "В контролируемом исследовании пластырь регистрировал HRV, пульс и температуру кожи.")]}


async def research(finding, key):
    params = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).with_name("mcp_server.py").resolve())],
        env={k: os.environ[k] for k in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE") if k in os.environ})
    notes, groups = [], []
    async def lookup(session, name):
        try:
            reply = await asyncio.wait_for(session.call_tool(name, {"query": finding.query}), 20)
            if reply.isError:
                raise RuntimeError("tool error")
            payload = reply.structuredContent or json.loads(reply.content[0].text)
            rows = payload["articles"]
            return rows, f"{name}: найдено {len(rows)}. " + payload.get("note", "")
        except Exception:
            return [], f"{name}: сервис недоступен."
    try:
        async with asyncio.timeout(30), stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            for rows, note in await asyncio.gather(lookup(session, "search_pubmed"), lookup(session, "search_medrxiv")):
                groups.append(rows)
                notes.append(note)
    except Exception:
        notes.append("Соединение с MCP прервано.")
    # Interleave both sources before selecting up to three articles.
    pool = [rows[i] for i in range(3) for rows in groups if i < len(rows)]
    if len(pool) < 2 and any("недоступен" in n or "прервано" in n for n in notes):
        for pmid, title, summary in READING.get(finding.reference_topic, []):
            if not any(row.get("pmid") == pmid for row in pool):
                pool.append(dict(pmid=pmid, title=title, abstract=summary, source="PubMed",
                                 saved=True, url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"))
    if key and len(pool) > 1:
        try:
            async with httpx.AsyncClient(timeout=10, verify=ssl.create_default_context()) as client:
                response = await client.post("https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": "Bearer " + key}, json={
                        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                        "messages": [{"role": "system", "content": "Rank these papers by relevance to the query. Return only a JSON array of all zero-based indices, best first."},
                                     {"role": "user", "content": json.dumps([finding.query,
                                        [(r["title"], r["abstract"][:800]) for r in pool]])}]})
                response.raise_for_status()
                order = json.loads(response.json()["choices"][0]["message"]["content"])
                if not isinstance(order, list) or not all(type(i) is int for i in order) or sorted(order) != list(range(len(pool))):
                    raise ValueError("Invalid ranking")
                pool = [pool[i] for i in order]
                notes.append("LLM упорядочила статьи по релевантности.")
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            notes.append("Ранжирование LLM недоступно. Использован порядок поиска.")
    if any(r.get("saved") for r in pool):
        notes.append("Добавлены материалы из сохранённой подборки.")
    return pool[:3], " ".join(notes)


def safety_filter(findings, articles, log):
    primary = findings[0]
    observation = " ".join(f.observation for f in findings)
    verdict = primary.observation + " " + primary.action + " Выбор за вами."
    if not articles:
        verdict += " Публикации по запросу получить не удалось."
    trace = {"Аналитик телеметрии": observation,
             "Исследователь": f"Поиск по приоритетному сигналу: {primary.query}\n{log}",
             "Фильтр безопасности и этики": "Цвет отражает правило датчика. Публикации дают контекст для сигнала; решения об обследовании обсуждаются с врачом."}
    return Report(primary.color, verdict, trace, articles)


async def run_pipeline(data, key=""):
    findings = analyze(data)
    if not findings:
        return Report("Зеленый", "Всё в порядке", {
            "Аналитик телеметрии": "В переданных каналах правила отклонений не сработали.",
            "Исследователь": "Пропущен. Поиск не запускался.",
            "Фильтр безопасности и этики": "Пропущен. Уведомление не требуется."})
    articles, log = await research(findings[0], key)
    return safety_filter(findings, articles, log)
