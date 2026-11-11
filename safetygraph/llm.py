"""Local language model (Ollama) used only to explain facts the engine computed.

The model never decides whether something is compliant, missing or affected.
It receives computed findings and retrieved clauses, and every clause it cites
is checked against the ones it was given.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from .regs import Clause

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
DEFAULT_MODEL = os.environ.get("SAFETYGRAPH_MODEL", "qwen3:8b")


class LLMUnavailable(Exception):
    pass


def _post(path: str, payload: dict, timeout: int = 300) -> dict:
    req = urllib.request.Request(
        OLLAMA_URL + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
        raise LLMUnavailable(f"Ollama not reachable at {OLLAMA_URL} ({exc}); start it with `ollama serve`") from None


def installed_models() -> list[str]:
    req = urllib.request.Request(OLLAMA_URL + "/api/tags")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return [m["name"] for m in json.loads(resp.read()).get("models", [])]
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        raise LLMUnavailable(f"Ollama not reachable at {OLLAMA_URL}; start it with `ollama serve`") from None


def pick_model(wanted: str | None = None) -> str:
    wanted = wanted or DEFAULT_MODEL
    models = installed_models()
    if not models:
        raise LLMUnavailable("no Ollama models installed; try `ollama pull qwen3:8b`")
    if wanted in models or f"{wanted}:latest" in models:
        return wanted
    return models[0]


def chat(system: str, user: str, model: str, json_mode: bool = False) -> str:
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_ctx": 16384},
    }
    if json_mode:
        payload["format"] = "json"
    data = _post("/api/chat", payload)
    text = data.get("message", {}).get("content", "")
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


# -- answering questions over public regulations --------------------------------

ANSWER_SYSTEM = """You answer questions about regulations using ONLY the numbered passages provided.
Rules:
- Cite every statement with the passage number in square brackets, e.g. [2].
- If the passages do not answer the question, reply exactly: NOT FOUND IN THE PROVIDED PASSAGES.
- Do not use outside knowledge. Do not invent clause numbers, limits or dates.
- Be concise: at most 6 sentences."""


def answer(question: str, hits: list[Clause], model: str) -> tuple[str, list[int], list[int]]:
    """Return (answer text, valid citation numbers, invalid citation numbers)."""
    blocks = []
    for i, c in enumerate(hits, 1):
        ctx = f" (part of: {c.context})" if c.context else ""
        blocks.append(f"[{i}] {c.citation} — {c.heading}{ctx}\n{c.text}")
    user = f"Passages:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"
    text = chat(ANSWER_SYSTEM, user, model)
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)})
    valid = [n for n in cited if 1 <= n <= len(hits)]
    invalid = [n for n in cited if n not in valid]
    return text, valid, invalid


# -- explaining computed findings -----------------------------------------------

EXPLAIN_SYSTEM = """You help safety engineers understand findings produced by a traceability checker.
The findings are FACTS computed by the tool. Do not question, add or remove findings.
For each finding, write a short plain-English explanation of why it matters for safety and one concrete next step.
Return JSON: {"explanations": [{"id": "<finding id>", "why": "...", "next_step": "..."}]}.
Keep each field under 40 words. Do not cite standards clause numbers that are not given to you."""


def explain_findings(findings: list[dict], model: str) -> dict[str, dict]:
    """findings: [{'id','rule','artifact','message','context'}] -> {id: {'why','next_step'}}"""
    if not findings:
        return {}
    user = "Findings:\n" + json.dumps(findings, indent=1)
    raw = chat(EXPLAIN_SYSTEM, user, model, json_mode=True)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    out: dict[str, dict] = {}
    known = {f["id"] for f in findings}
    for e in data.get("explanations", []) if isinstance(data, dict) else []:
        if isinstance(e, dict) and e.get("id") in known:
            out[e["id"]] = {"why": str(e.get("why", "")).strip(), "next_step": str(e.get("next_step", "")).strip()}
    return out
