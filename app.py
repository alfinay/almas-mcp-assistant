import json
import os
from types import SimpleNamespace

import streamlit as st

from main import SCENARIOS
from products import EXAMPLES
from food_profile import ALLERGIES, CONDITIONS
from mcp_ui import STDIO, call, dashboard, inspector

st.set_page_config(page_title="Алмас · Мониторинг", page_icon="🟢", layout="centered")
st.sidebar.header("Настройки")
key = st.sidebar.text_input("API-ключ OpenAI", type="password",
    help="Необязательно. Ключ включает ранжирование статей по теме сигнала.")
st.sidebar.caption("Поиск по научным базам работает без ключа. При включении LLM ей передаются поисковый запрос и описания статей.")
st.title("Алмас")
st.write("Мониторинг здоровья и среды")


def load_example(name):
    st.session_state.packet = json.dumps(SCENARIOS[name], ensure_ascii=False, indent=2)
    st.session_state.run_example = True


def render_report(report):
    banner, light = {"Зеленый": (st.success, "🟢"), "Желтый": (st.warning, "🟡"),
                     "Красный": (st.error, "🔴"), "Сверьте этикетку": (st.info, "🔎")}[report.color]
    st.subheader("Результат")
    banner(f"**{light} {report.color}** · {report.verdict}")
    if report.label_details:
        st.text(report.label_details)
    for paper in report.articles:
        label = "PMID " + paper["pmid"] if "pmid" in paper else "DOI " + paper["doi"]
        provenance = " · сохранённая подборка" if paper.get("saved") else ""
        st.markdown(f"[{label}]({paper['url']}) · {paper['source']}{provenance}")
    with st.expander("Работа агентов и научные публикации"):
        for role, detail in report.trace.items():
            st.markdown(f"**{role}**")
            st.text(detail)
            if role == "Исследователь":
                for paper in report.articles:
                    st.write(paper["title"])
                    source = "medRxiv · препринт" if paper["source"] == "medRxiv" else "PubMed"
                    kind = "Сохранённое краткое описание" if paper.get("saved") else "Аннотация"
                    st.caption(f"{source} · {paper.get('date', '')} {kind}")
                    st.text(paper["abstract"])


def profile_editor():
    preview, personal = [], {}
    with st.expander("Мой пищевой профиль"):
        st.caption("Профиль действует в текущей сессии для всех продуктов. В научные базы передаются только общие поисковые запросы.")
        allergies = st.multiselect("На что у вас аллергия?", list(ALLERGIES), accept_new_options=True,
            placeholder="Выберите аллерген или введите свой и нажмите Enter")
        for name in allergies:
            preview.append("Аллергия: " + name + " → " + (ALLERGIES[name].words if name in ALLERGIES else name))
        conditions = st.multiselect("Диагнозы и другие ограничения", list(CONDITIONS), accept_new_options=True,
            placeholder="Выберите из списка или введите своё ограничение")
        ready = True
        for condition in conditions:
            if condition in CONDITIONS:
                preview.append(condition + " → " + CONDITIONS[condition].words)
            else:
                words = st.text_input(f"Какие ингредиенты отслеживать для «{condition}»?",
                    key="restriction_" + condition, help="Укажите через запятую ингредиенты из вашего плана питания.")
                terms = [w.strip() for w in words.split(",") if w.strip()]
                if not terms:
                    st.info("Для этого ограничения добавьте хотя бы один ингредиент.")
                    ready = False
                personal[condition] = terms
        words = st.text_input("Другие ингредиенты для проверки", placeholder="Например: кофеин, caffeine")
        personal.setdefault("Личная отметка", []).extend(term.strip() for term in words.split(",") if term.strip())
        preview.extend(reason + " → " + ", ".join(terms) for reason, terms in personal.items() if terms)
        if preview:
            st.text("\n".join(preview))
        st.caption("Для собственных слов укажите также варианты написания и переводы, встречающиеся на упаковке.")
    return dict(allergies=allergies, conditions=conditions, personal=personal), ready


def product_screen():
    rules, ready = profile_editor()
    mode = st.radio("Как добавить продукт?", ["Из списка", "Вручную", "По штрихкоду"], horizontal=True)
    initial_name, initial_label = "", ""
    identity = mode
    if mode == "Из списка":
        initial_name = st.selectbox("Продукт · демонстрационные этикетки", list(EXAMPLES))
        initial_label = EXAMPLES[initial_name]
        identity = initial_name
    elif mode == "По штрихкоду":
        with st.form("barcode_search"):
            code = st.text_input("Штрихкод с упаковки", placeholder="3017620422003",
                help="Введите цифры или поставьте сюда курсор и используйте USB/Bluetooth-сканер в режиме клавиатуры.").strip()
            submitted = st.form_submit_button("Найти в Open Food Facts")
        if submitted:
            st.session_state.pop("off_record", None)
            try:
                with st.spinner("Ищем продукт…"):
                    product = call(STDIO, "lookup_product", {"code": code})
                    st.session_state.off_record = (code, product["name"], product["label"])
            except (ValueError, LookupError) as exc:
                st.warning(str(exc))
        record = st.session_state.get("off_record")
        if not record or record[0] != code:
            return
        identity, initial_name, initial_label = record
        st.markdown(f"[Карточка Open Food Facts · {code}](https://world.openfoodfacts.org/product/{code})")
        if not initial_label:
            st.info("В карточке нет состава. Перепишите его с упаковки.")
    name = st.text_input("Название продукта", value=initial_name, key=f"name_{identity}")
    label = st.text_area("Состав с этикетки", value=initial_label, key=f"label_{identity}", height=100)
    signature = (mode, identity, name, label, rules)
    if st.button("Проверить состав", type="primary", disabled=not ready):
        st.session_state.pop("label_report", None)
        try:
            with st.spinner("Проверяем состав…"):
                report = SimpleNamespace(**call(STDIO, "inspect_label", dict(name=name, ingredients=label, **rules), api_key))
            st.session_state.label_report = (signature, report)
        except ValueError as exc:
            st.error(str(exc))
    if ready and "label_report" in st.session_state and st.session_state.label_report[0] == signature:
        render_report(st.session_state.label_report[1])


def sensor_screen():
    st.subheader("Сценарии")
    for column, name in zip(st.columns(3), SCENARIOS):
        column.button(name, on_click=load_example, args=(name,), use_container_width=True)
    if "packet" not in st.session_state:
        st.session_state.packet = json.dumps(SCENARIOS["Еда"], indent=2)
    raw = st.text_area("Данные датчиков · JSON", key="packet", height=210)
    clicked = st.button("Проверить данные", type="primary")
    if st.session_state.pop("run_example", False) or clicked:
        st.session_state.pop("report", None)
        try:
            data = json.loads(raw)
            with st.spinner("Анализируем сигналы…"):
                report = SimpleNamespace(**call(STDIO, "analyze_telemetry", {"packet": data}, api_key))
            st.session_state.report = (raw, report)
        except json.JSONDecodeError as exc:
            st.error(f"Ошибка JSON. Строка {exc.lineno}, столбец {exc.colno}: {exc.msg}")
        except ValueError as exc:
            st.error(str(exc))
    if "report" in st.session_state and st.session_state.report[0] == raw:
        render_report(st.session_state.report[1])


api_key = key.strip() or os.getenv("OPENAI_API_KEY", "")
section = st.radio("Раздел", ["Справочный чат", "Инструменты MCP", "Продукты", "Датчики и демо"], horizontal=True)
try:
    if section == "Справочный чат":
        from chat_ui import chat_screen
        chat_screen(key)
    else:
        {"Инструменты MCP": dashboard, "Продукты": product_screen, "Датчики и демо": sensor_screen}[section]()
except Exception as exc:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    st.error(f"Не удалось выполнить операцию. {exc}")
inspector()
