"""MOCK Meko: an in-memory stand-in for offline development and CI.

*** THIS IS NOT MEKO. *** It exists so the code and tests run with no server and no
key. It implements the same ContextLayer interface with a small BM25-style keyword
ranker. It has no embeddings, no learning, no traces and no persistence. Every
benchmark number produced with it is labeled MOCK and must not be presented as a
Meko result. Real results need MEKO_BACKEND=local or cloud.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
import uuid
from collections import Counter

from .base import ContextLayer, Hit, SearchResult

_TOK = re.compile(r"[a-z0-9]+(?:[-.:][a-z0-9]+)*")


def _tokens(s: str) -> list[str]:
    return _TOK.findall(s.lower().replace("$", ""))


class _Index:
    def __init__(self) -> None:
        self.docs: dict[str, tuple[str, list[str], dict]] = {}

    def add(self, text: str, meta: dict | None = None, did: str | None = None) -> str:
        did = did or str(uuid.uuid4())
        self.docs[did] = (text, _tokens(text), meta or {})
        return did

    def remove(self, did: str) -> None:
        self.docs.pop(did, None)

    def query(self, q: str, limit: int) -> list[tuple[str, float, str, dict]]:
        qt = _tokens(q)
        n = len(self.docs) or 1
        df: Counter[str] = Counter()
        for _, toks, _ in self.docs.values():
            for t in set(toks):
                df[t] += 1
        avg = sum(len(t) for _, t, _ in self.docs.values()) / n or 1
        out = []
        for did, (text, toks, meta) in self.docs.items():
            tf = Counter(toks)
            s = 0.0
            for t in set(qt):
                if t not in tf:
                    continue
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * (tf[t] * 2.2) / (tf[t] + 1.2 * (0.25 + 0.75 * len(toks) / avg))
            if s > 0:
                out.append((did, s / (s + 6.0), text, meta))
        out.sort(key=lambda r: -r[1])
        return out[:limit]


class MockContextLayer(ContextLayer):
    kind = "mock"
    label = "MOCK Meko (in-memory, offline, NOT Meko)"
    is_mock = True

    def __init__(self) -> None:
        super().__init__()
        self.mem = _Index()
        self.kb = _Index()
        self.artifacts: dict[str, bytes] = {}
        self.turns: list[dict] = []
        self.cases: dict[str, list[tuple[str, str]]] = {}

    def add_memory(self, agent_id: str, text: str) -> str:
        self.calls["memory_add"] += 1
        return self.mem.add(text, {"agent_id": agent_id})

    def search(self, agent_id: str, query: str, source: str = "memory", limit: int = 5) -> SearchResult:
        self._count_search()
        t0 = time.perf_counter()
        hits: list[Hit] = []
        if source in ("memory", "all"):
            hits += [Hit(i, t, s, "memory", m.get("agent_id", "")) for i, s, t, m in self.mem.query(query, limit)]
        if source in ("knowledge_base", "all"):
            hits += [Hit(i, t, s, "knowledge_base", m.get("agent_id", "")) for i, s, t, m in self.kb.query(query, limit)]
        res = SearchResult(query, hits, (time.perf_counter() - t0) * 1000)
        self._emit(type="search", agent=agent_id, query=query, source=source, hits=[h.id for h in hits], band=res.band)
        return res

    def promote(self, agent_id: str, memory_ids: list[str]) -> None:
        self.calls["promote"] += 1
        for mid in memory_ids:
            if mid in self.mem.docs:
                text, _, meta = self.mem.docs[mid]
                self.mem.remove(mid)
                self.kb.add(text, meta, mid)

    def add_document(self, agent_id: str, filename: str, text: str) -> None:
        self.calls["document"] += 1
        for sec in re.split(r"\n(?=## )", text):
            if sec.strip():
                self.kb.add(f"Document: {filename}\n{sec.strip()}", {"agent_id": agent_id})

    def put_artifact(self, agent_id: str, filename: str, data: bytes, content_type: str) -> str:
        self.calls["artifact"] += 1
        h = hashlib.sha256(data).hexdigest()
        self.artifacts[h] = data
        return h

    def get_artifact(self, agent_id: str, content_hash: str) -> bytes:
        return self.artifacts[content_hash]

    def write_case(self, agent_id: str, case: str, task_input: str, output: str, reasoning: str, plan: list[str]) -> None:
        self.calls["turn"] += 1
        self.cases.setdefault(case, []).extend((agent_id, ln) for ln in output.split("\n") if ln.strip())
        self.turns.append({"agent": agent_id, "case": case, "input": task_input, "output": output, "reasoning": reasoning, "plan": plan})

    def open_case(self, case: str) -> list[tuple[str, str]]:
        self._count_search()
        return list(self.cases.get(case, []))

    def record_turn(self, agent_id: str, user_input: str, output: str, reasoning: str, plan: list[str]) -> None:
        self.calls["turn"] += 1
        self.turns.append({"agent": agent_id, "input": user_input, "output": output, "reasoning": reasoning, "plan": plan})

    def list_memories(self, agent_id: str = "") -> list[dict]:
        return [{"id": i, "text": t, "agent_id": m.get("agent_id", "")} for i, (t, _, m) in self.mem.docs.items() if not agent_id or m.get("agent_id") == agent_id]
