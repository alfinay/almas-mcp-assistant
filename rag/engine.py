"""Локальный векторный поиск по учебным документам."""
from pathlib import Path
import re
import threading

from sklearn.feature_extraction.text import TfidfVectorizer

DOCS = Path(__file__).resolve().parents[1] / "data" / "docs"
_lock = threading.RLock()
_index = None


def build_index():
    """Перестроить индекс и вернуть количество проиндексированных фрагментов."""
    global _index
    chunks = []
    for path in sorted(DOCS.glob("*.md")):
        content = path.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", content, re.S)
        if not match:
            raise ValueError(f"Нет метаданных в {path.name}")
        metadata, body = match.groups()
        year = re.search(r"(?m)^year:\s*(\d{4})\s*$", metadata)
        outdated = re.search(r"(?m)^outdated:\s*(true|false)\s*$", metadata)
        if not year or not outdated:
            raise ValueError(f"Некорректные метаданные в {path.name}")
        title = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), path.stem)
        sections = re.split(r"(?m)^##\s+", body)
        for section in sections[1:]:
            heading, _, text = section.partition("\n")
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
            for paragraph in paragraphs:
                # Stable identifiers survive changes in other files and sections.
                import hashlib
                digest = hashlib.sha256((heading + "\n" + paragraph).encode("utf-8")).hexdigest()[:12]
                chunks.append({"id": f"{path.stem}-{digest}", "source": path.name,
                               "year": int(year.group(1)), "outdated": outdated.group(1) == "true",
                               "text": f"{title}\n{heading}\n{paragraph}"})
    if not chunks:
        raise ValueError("В data/docs нет фрагментов для индексации.")
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), lowercase=True, sublinear_tf=True)
    matrix = vectorizer.fit_transform([c["text"] for c in chunks])
    with _lock:
        _index = (chunks, vectorizer, matrix)
    return len(chunks)


def search(query, top_k=5, similarity_threshold=0.1):
    """Вернуть похожие фрагменты с cosine similarity, включая архивные."""
    if not isinstance(query, str) or not query.strip():
        return []
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise ValueError("top_k должен быть положительным целым числом.")
    if not 0 <= similarity_threshold <= 1:
        raise ValueError("similarity_threshold должен быть от 0 до 1.")
    with _lock:
        if _index is None:
            build_index()
        chunks, vectorizer, matrix = _index
    scores = (matrix @ vectorizer.transform([query]).T).toarray().ravel()
    order = sorted(range(len(chunks)), key=lambda i: (-scores[i], chunks[i]["id"]))
    return [{**chunks[i], "similarity": float(scores[i]), "usable_for_answer": not chunks[i]["outdated"]}
            for i in order if scores[i] > 0 and scores[i] >= similarity_threshold][:top_k]


def literature_query(question):
    """Translate supported medical search terms without sending personal data."""
    text = question.casefold()
    terms = []
    for pattern, term in (
        (r"сульфит|sulfi|sulphit", "(sulfites OR sulphites)"),
        (r"астм|asthma", "asthma"),
        (r"hrv|вариабельност|variability", '"heart rate variability"'),
        (r"пульс|сердц|heart", "heart"),
        (r"сон|sleep", "sleep"),
        (r"стресс|stress", "stress"),
        (r"аллерги|allerg|чувствительност", "hypersensitivity"),
        (r"диабет|diabet", "diabetes"),
        (r"нитрат|nitrate", "nitrates"),
        (r"migraine|мигрен", "migraine"),
    ):
        if re.search(pattern, text):
            terms.append(term)
    if terms:
        return " AND ".join(dict.fromkeys(terms))
    if re.fullmatch(r"[a-zA-Z0-9\s-]{3,150}", question.strip()):
        return question.strip()
    return None


def check_citations(answer, valid_chunks):
    """Вернуть ответ при корректных ссылках, иначе отказ «Нет в базе»."""
    current = {c["id"] for c in valid_chunks if not c.get("outdated", True) and c.get("id")}
    if not current or not isinstance(answer, str) or not answer.strip():
        return "Нет в базе"
    if answer.strip() == "Нет в базе":
        return "Нет в базе"
    citations = re.findall(r"\[([^\[\]]+)\]", answer)
    if not citations or any(citation not in current for citation in citations):
        return "Нет в базе"
    return answer
