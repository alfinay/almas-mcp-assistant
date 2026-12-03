"""Almas literature tools. stdout is reserved for MCP."""
import asyncio
import html
import re
import ssl
import xml.etree.ElementTree as ET

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("Almas")
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def validate(query, limit):
    if not query.strip() or len(query) > 500 or not 1 <= limit <= 10:
        raise ValueError("Укажите запрос длиной 1–500 символов и лимит 1–10.")


def node_text(node):
    return "".join(node.itertext()).strip() if node is not None else ""


@mcp.tool()
async def search_pubmed(query: str, max_results: int = 3) -> dict:
    """Find relevant PubMed records with titles, abstracts and PMID."""
    validate(query, max_results)
    return await ncbi_search(query, max_results)


async def ncbi_search(query, max_results, preprints=False):
    term = f"({query}) AND hasabstract[text]"
    if preprints:
        term += " AND medRxiv[jour]"
    async with httpx.AsyncClient(timeout=8, verify=ssl.create_default_context()) as client:
        search = await client.get(NCBI + "esearch.fcgi", params={
            "db": "pubmed", "term": term, "retmode": "json",
            "sort": "pub date" if preprints else "relevance", "retmax": max_results})
        search.raise_for_status()
        ids = search.json()["esearchresult"]["idlist"]
        if not ids:
            return {"articles": []}
        await asyncio.sleep(0.35)
        fetch = await client.get(NCBI + "efetch.fcgi", params={
            "db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
        fetch.raise_for_status()
    articles = []
    for item in ET.fromstring(fetch.content).findall("PubmedArticle"):
        record = item.find("MedlineCitation")
        if record is None:
            continue
        pmid = record.findtext("PMID", "")
        abstract = " ".join(node_text(n) for n in record.findall("Article/Abstract/AbstractText"))
        title = node_text(record.find("Article/ArticleTitle"))
        if title and abstract and pmid.isdigit():
            if preprints:
                doi = item.findtext("PubmedData/ArticleIdList/ArticleId[@IdType='doi']")
                if doi:
                    articles.append(dict(title=title, abstract=abstract, doi=doi, source="medRxiv",
                                         url=f"https://doi.org/{doi}"))
            else:
                articles.append(dict(title=title, abstract=abstract, pmid=pmid, source="PubMed",
                                     url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"))
    return {"articles": articles}


@mcp.tool()
async def search_medrxiv(query: str, max_results: int = 3) -> dict:
    """Find the newest matching medRxiv preprints in Europe PMC with abstracts and DOI."""
    validate(query, max_results)
    try:
        return await europe_preprints(query, max_results)
    except httpx.HTTPError:
        result = await ncbi_search(query, max_results, preprints=True)
        result["note"] = "Europe PMC недоступен. Поиск выполнен по записям medRxiv в PubMed."
        return result


async def europe_preprints(query, max_results):
    async with httpx.AsyncClient(timeout=8, verify=ssl.create_default_context()) as client:
        response = await client.get(EUROPE_PMC, params={
            "query": f'({query}) AND SRC:PPR AND PUBLISHER:"medRxiv" AND HAS_ABSTRACT:Y',
            "format": "json", "resultType": "core", "sort": "P_PDATE_D desc",
            "pageSize": max_results})
        response.raise_for_status()
    articles = []
    for row in response.json()["resultList"]["result"]:
        doi = row.get("doi", "")
        abstract = html.unescape(re.sub(r"<[^>]+>", " ", row.get("abstractText", "")))
        if row.get("title") and abstract.strip() and re.fullmatch(r"10\.\d{4,9}/[^\s<>]+", doi):
            articles.append(dict(title=row["title"], abstract=" ".join(abstract.split()),
                                 doi=doi, source="medRxiv", date=row.get("firstPublicationDate", ""),
                                 url=f"https://doi.org/{doi}"))
    return {"articles": articles}


if __name__ == "__main__":
    mcp.run(transport="stdio")
