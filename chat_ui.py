import json
import os
import ssl
import httpx
import streamlit as st
from harness.runner import Harness, TRACE
from rag.engine import search, check_citations


def answer(chunks, api_key, articles=None):
    current = [c for c in chunks if c["usable_for_answer"]]
    if not current:
        if not articles:
            return "Нет в базе"
        article = articles[0]
        identifier = "PMID " + article["pmid"] if article.get("pmid") else "DOI " + article["doi"]
        return f"Найдена публикация по запросу: {article['title']}. Аннотация доступна по ссылке [{identifier}]({article['url']})."
    if api_key:
        try:
            response = httpx.post("https://api.openai.com/v1/chat/completions",
                headers={"Authorization": "Bearer " + api_key}, timeout=15, verify=ssl.create_default_context(),
                json={"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"), "messages": [
                    {"role": "system", "content": "Ответь кратко по фрагментам. Каждый факт снабди ссылкой [id]. При отсутствии ответа скажи Нет в базе."},
                    {"role": "user", "content": json.dumps({"question": st.session_state.question, "chunks": current}, ensure_ascii=False)}]})
            response.raise_for_status()
            return check_citations(response.json()["choices"][0]["message"]["content"], current)
        except (httpx.HTTPError, KeyError, ValueError):
            st.warning("Модель недоступна. Показан текст источника.")
    chunk = current[0]
    return check_citations(chunk["text"] + " [" + chunk["id"] + "]", current)


def chat_screen(key):
    threshold = st.sidebar.slider("Порог сходства RAG", 0.0, 1.0, 0.12, 0.01)
    top_k = st.sidebar.slider("Количество фрагментов top_k", 1, 10, 5)
    mode = st.selectbox("Действие", ["Ответ по базе", "Расчёт продукта", "Расчёт биометрии", "Скрипт биометрии с подтверждением"])
    args = {}
    tool = "search"
    if mode == "Расчёт продукта":
        tool = "evaluate_product_safety"
        args = {"product": st.selectbox("Продукт", ["свежий шпинат", "замороженный шпинат"]),
                "nitrates_mg_kg": st.number_input("Нитраты, мг/кг", min_value=0.0, value=1000.0),
                "sulfites_mg_kg": st.number_input("Сульфиты, мг/кг", min_value=0.0, value=5.0),
                "sulfite_reference_mg_kg": st.number_input("Ориентир сульфитов, мг/кг", min_value=0.01, value=10.0)}
    elif mode in ("Расчёт биометрии", "Скрипт биометрии с подтверждением"):
        inputs = {"hrv_baseline_ms": st.number_input("Базовый HRV, мс", min_value=0.1, value=60.0),
                  "hrv_ms": st.number_input("Текущий HRV, мс", min_value=0.1, value=45.0),
                  "skin_baseline_c": st.number_input("Базовая температура кожи, °C", min_value=15.0, max_value=45.0, value=32.0),
                  "skin_c": st.number_input("Текущая температура кожи, °C", min_value=15.0, max_value=45.0, value=32.4)}
        tool = "run_script" if mode.startswith("Скрипт") else "evaluate_biometry_trend"
        args = {"skill": "biometry-prevention", "inputs": inputs} if tool == "run_script" else inputs
    for msg in st.session_state.get("chat_history", []):
        with st.chat_message(msg["role"]):
            st.write(msg["content"])
    prompt = st.chat_input("Задайте вопрос", disabled=bool(st.session_state.get("pending_harness")))
    if prompt:
        st.session_state.question = prompt
        st.session_state.chat_history = st.session_state.get("chat_history", []) + [{"role": "user", "content": prompt}]
        harness = Harness()
        result = harness.start(prompt, tool, args, top_k=top_k, similarity_threshold=threshold)
        st.session_state.chunks = harness.chunks
        st.session_state.articles = harness.articles
        st.session_state.source_errors = harness.source_errors
        st.session_state.harness_status = {"reason": result["stop_reason"], "step": harness.step, "pending": bool(harness.pending)}
        if harness.pending:
            st.session_state.pending_harness = harness
        elif result["stop_reason"]:
            st.session_state.chat_history.append({"role": "assistant", "content": "Нет в базе" if result["stop_reason"] == "out_of_scope" else "Источники недоступны, поиск не завершён." if result["stop_reason"] == "sources_unavailable" else "Обработка остановлена."})
        elif isinstance(result["result"], dict) and "error" in result["result"]:
            st.session_state.chat_history.append({"role": "assistant", "content": str(result["result"]["error"])})
        else:
            text = answer(st.session_state.chunks, key.strip(), st.session_state.articles)
            if tool != "search":
                text = "Результат MCP: " + json.dumps(result["result"], ensure_ascii=False) + "\n\n" + text
            st.session_state.chat_history.append({"role": "assistant", "content": text})
        st.rerun()
    status = st.session_state.get("harness_status")
    if status and (status["reason"] or status["pending"]):
        st.warning(f"Шаг {status['step']}. " + ("Ожидается подтверждение запуска скрипта." if status["pending"] else f"Причина остановки: {status['reason']}"))
    if st.session_state.get("pending_harness"):
        left, right = st.columns(2)
        approved = left.button("Разрешить")
        denied = right.button("Отклонить")
        if approved or denied:
            harness = st.session_state.pop("pending_harness")
            result = harness.confirm(approved)
            st.session_state.harness_status = {"reason": result["stop_reason"], "step": harness.step, "pending": False}
            if approved and not result["stop_reason"]:
                st.session_state.chat_history.append({"role": "assistant", "content": "Результат MCP: " + json.dumps(result["result"], ensure_ascii=False) + "\n\n" + answer(st.session_state.chunks, key.strip(), st.session_state.articles)})
            st.rerun()
    with st.expander("Найденные фрагменты"):
        if not any(c["usable_for_answer"] for c in st.session_state.get("chunks", [])):
            st.caption("В локальном RAG близких актуальных фрагментов нет.")
        for chunk in st.session_state.get("chunks", []):
            st.write(f"{chunk['id']} · {chunk['source']} · {chunk['year']} · {chunk['similarity']:.3f}" + (" · устарела, исключена из ответа" if chunk["outdated"] else ""))
            st.caption(chunk["text"])
        for article in st.session_state.get("articles", []):
            identifier = "PMID " + article["pmid"] if article.get("pmid") else "DOI " + article["doi"]
            st.markdown(f"[{article['title']} · {identifier}]({article['url']})")
            st.caption(article["abstract"])
        if st.session_state.get("source_errors"):
            st.caption("Недоступны источники: " + ", ".join(st.session_state.source_errors))
    with st.expander("Трасса Harness"):
        if TRACE.exists():
            lines = TRACE.read_text(encoding="utf-8").splitlines()
            st.json([json.loads(line) for line in lines if line.strip()])
