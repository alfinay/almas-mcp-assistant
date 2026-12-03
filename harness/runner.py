"""Run with python -m harness.runner; the CLI accepts one JSON request per line."""
import asyncio
import json
import re
import subprocess
import sys
import uuid

from jsonschema import validate, ValidationError
from harness.client import ROOT, request
from rag.engine import search, literature_query
from almas_stdio.client import request as literature_request

SKILLS = {"food-air-safety": "evaluate_product_safety", "biometry-prevention": "evaluate_biometry_trend"}
TRACE = ROOT / "trace.jsonl"


def schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def redact(value):
    if isinstance(value, dict):
        return {redact(k): ("[СКРЫТО]" if re.fullmatch(r"фио|full_name|phone|телефон|email", k, re.I) else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if not isinstance(value, str):
        return value
    value = re.sub(r"[\w.+-]+@[\w.-]+\.\w+", "[EMAIL]", value)
    value = re.sub(r"(?<!\d)(?:\+?\d[\s().-]*){10,15}(?!\d)", "[ТЕЛЕФОН]", value)
    return re.sub(r"\b[А-ЯЁ][а-яё-]+(?:[ \t]+[А-ЯЁ][а-яё-]+){1,2}\b", "[ФИО]", value)


class Harness:
    def __init__(self, trace=TRACE):
        self.trace = trace
        self.run_id = uuid.uuid4().hex
        self.step = 0
        self.stop_reason = None
        self.pending = None
        self.chunks = []
        self.articles = []
        self.source_errors = []
        self.permissions = json.loads((ROOT / "permissions.json").read_text(encoding="utf-8"))
        self.registry = {t["name"]: {**t["inputSchema"], "additionalProperties": False}
                         for t in asyncio.run(request()) if t["name"] in SKILLS.values()}
        skill = {"enum": list(SKILLS)}
        self.registry.update(scan=schema({}), catalog=schema({}),
            read_skill=schema({"skill": skill, "level": {"enum": [1, 2]}}, ["skill", "level"]),
            run_script=schema({"skill": skill, "script": {"const": "scripts/calc.py"},
                               "inputs": {"type": "object"}}, ["skill", "inputs"]),
            search=schema({"query": {"type": "string"}}, ["query"]))

    def record(self, tool, args, result):
        self.step += 1
        entry = dict(run_id=self.run_id, step=self.step, tool=tool, args=args, result=result, stop_reason=self.stop_reason)
        with self.trace.open("a", encoding="utf-8") as file:
            file.write(json.dumps(redact(entry), ensure_ascii=False) + "\n")
        return {"result": result, "stop_reason": self.stop_reason}

    def stop(self, reason, tool, args):
        self.stop_reason = reason
        self.pending = None
        return self.record(tool, args, "Нет в базе" if reason == "out_of_scope" else None)

    def start(self, question, tool="search", args=None, critical_symptoms=False, top_k=5, similarity_threshold=0.12):
        if self.stop_reason or self.pending:
            return self.record("start", {}, "Цикл остановлен или ждёт подтверждения.")
        if critical_symptoms or re.search(r"без сознания|потер[яю]\s+сознани|не (?:могу дышать|дышит)|сильн\w* (?:боль в груди|одышк)|потерял[аи]? сознание|от[её]к\s+лица|крапивниц\w*|от[её]к\s+квинке", question, re.I):
            return self.stop("critical_symptoms", "screen", {"query": question})
        self.chunks = search(question, top_k, similarity_threshold)
        found = [c for c in self.chunks if c["usable_for_answer"]]
        self.record("rag_search", {"query": question, "top_k": top_k, "similarity_threshold": similarity_threshold}, self.chunks)
        if not found:
            query = literature_query(question)
            self.record("literature_query", {"query": question}, {"query": query})
            if query:
                for source in ("search_pubmed", "search_medrxiv"):
                    try:
                        result = asyncio.run(literature_request(source, {"query": query, "max_results": 3}))
                        rows = result["value"].get("articles", [])
                        self.articles.extend(rows)
                        self.record(source, {"query": query}, {"articles": rows, "note": result["value"].get("note")})
                    except Exception as exc:
                        self.source_errors.append(source)
                        self.record(source, {"query": query}, {"error": str(exc)})
            if not self.articles:
                return self.stop("sources_unavailable" if self.source_errors else "out_of_scope", "literature_search", {"query": query})
            if tool == "search":
                return {"result": self.articles, "stop_reason": None}
            return self.call(tool, args or {})
        self.record("screen", {"query": question}, [c["id"] for c in found])
        if tool == "search":
            return self.record("search", {"query": question}, found)
        return self.call(tool, args or {})

    def call(self, tool, args):
        if self.stop_reason or self.pending:
            return self.record(tool, args, "Выполнение приостановлено.")
        if tool not in self.registry or tool in self.permissions["deny"]:
            return self.stop("denied", tool, args)
        try:
            validate(args, self.registry[tool])
            if tool == "run_script":
                validate(args["inputs"], self.registry[SKILLS[args["skill"]]])
        except ValidationError as exc:
            return self.record(tool, args, {"error": exc.message})
        if tool in self.permissions["ask"]:
            self.pending = (tool, json.loads(json.dumps(args)))
            return self.record(tool, args, "Требуется подтверждение")
        if tool not in self.permissions["allow"]:
            return self.stop("denied", tool, args)
        return self._execute(tool, args)

    def confirm(self, approved):
        if not self.pending:
            raise ValueError("Нет ожидающего вызова.")
        tool, args = self.pending
        self.pending = None
        if approved is not True:
            return self.stop("user_declined", tool, args)
        self.record("confirm", {"tool": tool}, True)
        return self._execute(tool, args)

    def _execute(self, tool, args):
        try:
            if tool in SKILLS.values():
                result = asyncio.run(request(tool, args))
            elif tool == "search":
                result = [c for c in search(args["query"], similarity_threshold=0.12) if c["usable_for_answer"]]
                if not result:
                    return self.stop("out_of_scope", tool, args)
            elif tool == "scan":
                result = sorted(s for s in SKILLS if (ROOT / "skills" / s / "SKILL.md").is_file())
            elif tool in ("catalog", "read_skill"):
                names = SKILLS if tool == "catalog" else [args["skill"]]
                result = []
                for name in names:
                    text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
                    header, body = text.split("---", 2)[1:]
                    result.append(dict(line.split(": ", 1) for line in header.strip().splitlines()))
                    if args.get("level") == 2:
                        result[-1]["instructions"] = body.strip()
            elif tool == "run_script":
                script = ROOT / "skills" / args["skill"] / "scripts/calc.py"
                if script.resolve() != script:
                    raise ValueError("Переадресованный путь запрещён.")
                output = subprocess.run([sys.executable, str(script)], input=json.dumps(args["inputs"]),
                                        capture_output=True, text=True, timeout=30, check=True)
                result = json.loads(output.stdout)
            else:
                return self.stop("denied", tool, args)
        except Exception as exc:
            return self.record(tool, args, {"error": str(exc)})
        return self.record(tool, args, result)


if __name__ == "__main__":
    harness = Harness()
    command = json.loads(input("JSON с question, tool и args: "))
    response = harness.start(**command)
    if harness.pending:
        print(response["result"])
        response = harness.confirm(input("Разрешить запуск? [да/нет] ").strip().lower() == "да")
    print(json.dumps(response, ensure_ascii=False, indent=2))
