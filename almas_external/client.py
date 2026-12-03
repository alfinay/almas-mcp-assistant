import asyncio
import ssl
import httpx
import streamlit as st
from mcp.client.streamable_http import streamable_http_client
from mcp_transport import exchange, checked
from mcp.server.fastmcp.exceptions import ToolError

URL = "https://biocontext-kb.fastmcp.app/mcp/"
CATALOG = "https://glama.ai/mcp/servers/biocontext-ai/knowledgebase-mcp"


def literature(name):
    return any(word in name.lower() for word in ("europepmc", "europe_pmc", "medrxiv", "pubmed", "clinicaltrials", "clinical_trials"))


async def request(name=None, arguments=None):
    if name and not literature(name):
        raise ValueError("Выберите инструмент поиска литературы или клинических исследований.")
    packets = {}
    try:
        async with asyncio.timeout(15), httpx.AsyncClient(verify=ssl.create_default_context(), timeout=12, follow_redirects=True) as client:
            async with streamable_http_client(URL, http_client=client) as streams:
                result = await exchange(streams, name, arguments, packets=packets)
    except Exception as exc:
        failure = ConnectionError("BioContextAI не вернул ответ. Повторите запрос или выберите поиск PubMed/medRxiv через локальный stdio.")
        failure.packets = packets
        raise failure from exc
    if not name:
        return [t for t in result if literature(t["name"])]
    result = checked(result)
    payload = result["value"]
    if isinstance(payload, dict) and payload.get("error"):
        exc = ToolError(str(payload["error"]))
        exc.packets = result["packets"]
        raise exc
    if name == "get_europepmc_articles" and isinstance(payload, dict) and "resultList" in payload:
        papers = []
        for row in payload["resultList"]["result"]:
            pmid, doi = row.get("pmid"), row.get("doi")
            url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else f"https://doi.org/{doi}" if doi else ""
            papers.append(dict(title=row.get("title"), abstract=row.get("abstractText", ""), url=url))
        result["value"] = {"articles": papers}
    return result


@st.cache_data(ttl=300, max_entries=64, show_spinner=False)
def cached_request(name=None, arguments=None):
    return asyncio.run(request(name, arguments))

