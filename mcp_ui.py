import asyncio
import json

import streamlit as st
from almas_stdio import client as local
from almas_sse import client as network
from almas_external import client as remote

STDIO, SSE, EXTERNAL = "Локальный stdio", "Локальный сетевой (порт 8000)", "Внешний сервис Glama.ai"
TITLES = {
    "assess_food_toxin_risk": "Пищевая нагрузка и аллергены",
    "calculate_bmi_metabolic_risk": "Индекс массы тела · BMI",
    "calculate_ckd_epi": "Скорость клубочковой фильтрации · CKD-EPI",
    "screen_early_infection_hrv": "Изменения HRV, пульса и температуры",
    "assess_air_hypoxia_risk": "Качество воздуха и сатурация",
    "assess_posture_strain": "Осанка и нагрузка на шею",
    "calculate_glasgow_coma_scale": "Шкала комы Глазго · GCS",
    "calculate_cha2ds2_vasc": "Риск инсульта при ФП · CHA₂DS₂-VASc",
    "get_europepmc_articles": "Поиск статей Europe PMC",
    "get_europepmc_fulltext": "Полный текст статьи Europe PMC",
    "list_calculators": "Справочник методик", "search_pubmed": "Поиск статей PubMed",
    "search_medrxiv": "Поиск препринтов medRxiv",
}


def dispatch(source, name=None, args=None, key=""):
    if source == EXTERNAL:
        return remote.cached_request(name, args)
    if source == SSE:
        return asyncio.run(network.request(name, args))
    return asyncio.run(local.request(name, args, key))


def call(source, name, args, key=""):
    st.session_state.pop("packets", None)
    try:
        result = dispatch(source, name, args, key)
    except Exception as exc:
        if hasattr(exc, "packets"):
            st.session_state.packets = exc.packets
        raise
    st.session_state.packets = result["packets"]
    return result["value"]


@st.cache_data(ttl=120, show_spinner=False)
def catalog(source):
    return dispatch(source)


def field(name, spec, schema, prefix):
    if "$ref" in spec:
        spec = schema["$defs"][spec["$ref"].split("/")[-1]]
    choices = spec.get("anyOf", [])
    if choices:
        spec = {**spec, **next((v for v in choices if v.get("type") != "null"), {})}
    kind = spec.get("type", "string")
    opts = dict(key=prefix + name, help=spec.get("description"))
    label = spec.get("description", name)
    if len(label) > 75:
        label = name
    default = spec.get("default")
    if "enum" in spec:
        values = spec["enum"]
        return st.selectbox(label, values, index=values.index(default) if default in values else None, **opts)
    if kind == "boolean":
        return st.checkbox(label, value=bool(default), **opts)
    if kind in ("integer", "number"):
        cast = int if kind == "integer" else float
        bounds = {dest: cast(spec[src]) for src,dest in [("minimum","min_value"),("maximum","max_value")] if src in spec}
        return st.number_input(label, value=cast(default) if default is not None else None,
                               step=cast(spec.get("multipleOf", 1 if kind == "integer" else 0.1)), **bounds, **opts)
    if kind in ("array", "object"):
        raw = st.text_area(label + " · JSON", value=json.dumps(default) if default is not None else "", **opts)
        return json.loads(raw) if raw.strip() else None
    return st.text_input(label, value=default or "", **opts) or None


def render_value(data):
    if isinstance(data, dict) and "color" in data and "value" in data:
        st.metric(data["label"], data["value"])
        {"Красный": st.error, "Желтый": st.warning, "Зеленый": st.success}[data["color"]](data["color"] + " · " + data["detail"])
        st.write(data["action"])
        if data.get("source"):
            st.link_button("Первоисточник · PubMed", data["source"])
    elif isinstance(data, dict) and "articles" in data and isinstance(data["articles"], list):
        st.metric("Публикации", len(data["articles"]))
        for paper in data["articles"]:
            st.write(paper.get("title", "Публикация"))
            if paper.get("url"):
                st.link_button("Открыть публикацию", paper["url"])
            st.caption(paper.get("abstract", ""))
        if data.get("note"):
            st.caption(data["note"])
    else:
        st.json(data) if isinstance(data, (dict, list)) else st.text(data)


def open_glasgow():
    st.session_state.mcp_source = SSE
    st.session_state.tool_search = "Глазго"


def dashboard():
    source = st.radio("MCP Source Selector", [STDIO, SSE, EXTERNAL], horizontal=True, key="mcp_source")
    if source == EXTERNAL:
        st.caption(f"[BioContextAI в каталоге Glama]({remote.CATALOG}) · Ответы поиска кэшируются на 5 минут.")
    search = st.text_input("Поиск инструмента", placeholder="Например, СКФ, Глазго или BMI", key="tool_search").strip()
    if source != SSE and any(word in search.casefold() for word in ("глазго", "glasgow", "gcs")):
        st.info("Шкала комы Глазго (GCS) доступна на локальном сетевом сервере.")
        st.button("Открыть шкалу Глазго", on_click=open_glasgow)
        if source == EXTERNAL:
            st.caption("Для поиска статей очистите поле «Поиск инструмента», выберите «Поиск статей Europe PMC» и введите Glasgow Coma Scale в поле General search query.")
        return
    with st.spinner("Запрашиваем tools/list…"):
        tools = catalog(source)
    candidates = {t["name"]: t for t in tools if search.casefold() in
                  (t["name"] + " " + TITLES.get(t["name"], "") + " " + (t.get("description") or "")).casefold()}
    if not candidates:
        st.info("Инструменты по запросу не найдены.")
        return
    names = list(candidates)
    default_index = names.index("calculate_bmi_metabolic_risk") if "calculate_bmi_metabolic_risk" in names else 0
    name = st.selectbox("Инструмент", names, index=default_index, format_func=lambda n: TITLES.get(n, n) + " · " + n)
    tool = candidates[name]
    st.write(tool.get("description", ""))
    schema = tool["inputSchema"]
    required = schema.get("required", [])
    args = {}
    for param, spec in schema.get("properties", {}).items():
        value = field(param, spec, schema, source + name)
        if value is not None:
            args[param] = value
    signature = (source, name, args)
    if st.button("Вызвать инструмент", type="primary"):
        st.session_state.pop("calc_result", None)
        missing = [k for k in required if k not in args]
        if missing:
            st.warning("Заполните поля: " + ", ".join(missing))
            return
        with st.spinner("Выполняем tools/call…"):
            st.session_state.calc_result = (signature, call(source, name, args))
    if "calc_result" in st.session_state and st.session_state.calc_result[0] == signature:
        render_value(st.session_state.calc_result[1])


def inspector():
    with st.expander("MCP Packet Inspector · последний вызов"):
        packets = st.session_state.get("packets", {})
        if not packets:
            st.caption("Выполните вызов инструмента для просмотра пакетов.")
        for label, payload in packets.items():
            st.caption("Запрос" if label == "request" else "Ответ")
            st.json(payload)

