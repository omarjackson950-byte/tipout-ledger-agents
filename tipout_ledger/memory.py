"""One memory interface, two ways to feed an agent its context.

MekoMemory: writes lines into Meko; an agent RECALLS only what a search returns.
NotebookMemory: the usual way without Meko. Everything every agent has written is
  one shared notebook, and each agent is handed ALL of it in its prompt.

The three agents are identical in both arms. Only recall() differs, which is what
makes the token benchmark a fair comparison.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .meko.base import ContextLayer


@dataclass
class Query:
    text: str
    source: str = "memory"  # memory | knowledge_base
    limit: int = 5
    case: str = ""  # if set: open this shift's case file by id instead of searching


@dataclass
class Recall:
    lines: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    agents: list[str] = field(default_factory=list)  # which agent wrote each recalled line
    searches: list[dict] = field(default_factory=list)  # per-query summary for the trace


class MemoryBackend(ABC):
    name = ""
    uses_meko = False

    @abstractmethod
    def write(self, agent: str, line: str, promote: bool = False, case: str = "") -> str: ...

    @abstractmethod
    def recall(self, agent: str, queries: list[Query]) -> Recall: ...

    @abstractmethod
    def add_document(self, agent: str, filename: str, text: str) -> None: ...

    @abstractmethod
    def put_artifact(self, agent: str, filename: str, data: bytes, content_type: str) -> str: ...

    def record_turn(self, agent: str, user_input: str, output: str, reasoning: str, plan: list[str], case: str = "") -> None:
        pass

    def report_usage(self, agent: str, name: str, in_tokens: int, out_tokens: int, model: str) -> None:
        pass


class MekoMemory(MemoryBackend):
    name = "meko"
    uses_meko = True

    def __init__(self, layer: ContextLayer) -> None:
        self.layer = layer
        self.pending: dict[str, list[str]] = {}  # lines waiting to be saved into a case file

    def write(self, agent: str, line: str, promote: bool = False, case: str = "") -> str:
        mid = self.layer.add_memory(agent, line)  # searchable memory, attributed to the writing agent
        if promote:
            self.layer.promote(agent, [mid])
        if case:
            self.pending.setdefault(case, []).append(line)  # also goes into the shift's case file
        return mid

    def recall(self, agent: str, queries: list[Query]) -> Recall:
        out = Recall()
        seen: set[str] = set()
        for q in queries:
            if q.case:
                pairs = self.layer.open_case(q.case)
                out.searches.append({"query": f"open case file {q.case}", "source": "case_file", "band": "exact", "best": 1.0, "n": len(pairs), "ms": 0.0})
                for who, text in pairs:
                    if text not in seen:
                        seen.add(text)
                        out.lines.append(text)
                        out.ids.append(q.case)
                        out.agents.append(who)
                continue
            res = self.layer.search(agent, q.text, source=q.source, limit=q.limit)
            out.searches.append({"query": q.text, "source": q.source, "band": res.band, "best": round(res.best, 3), "n": len(res.hits), "ms": round(res.latency_ms, 1)})
            for h in res.hits:
                if h.id in seen:
                    continue
                seen.add(h.id)
                out.lines.append(h.text)
                out.ids.append(h.id)
                out.agents.append(h.agent_id)
        return out

    def add_document(self, agent: str, filename: str, text: str) -> None:
        self.layer.add_document(agent, filename, text)

    def put_artifact(self, agent: str, filename: str, data: bytes, content_type: str) -> str:
        return self.layer.put_artifact(agent, filename, data, content_type)

    def report_usage(self, agent: str, name: str, in_tokens: int, out_tokens: int, model: str) -> None:
        """Tell Meko (Cloud) what this agent task cost, so its Observe screen shows token use per agent."""
        if getattr(self.layer, "kind", "") == "cloud":
            self.layer.report_tokens(agent, name, in_tokens, out_tokens, model)

    def record_turn(self, agent: str, user_input: str, output: str, reasoning: str, plan: list[str], case: str = "") -> None:
        if case:
            lines = self.pending.pop(case, [])
            self.layer.write_case(agent, case, user_input, "\n".join(lines) or output, reasoning, plan)
        else:
            self.layer.record_turn(agent, user_input, output, reasoning, plan)


class NotebookMemory(MemoryBackend):
    """Baseline: no context layer. Whatever was written is passed along in full."""

    name = "baseline"

    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []  # (agent, line)
        self.docs: list[str] = []
        self.artifacts: dict[str, bytes] = {}

    def write(self, agent: str, line: str, promote: bool = False, case: str = "") -> str:
        self.lines.append((agent, line))
        return str(len(self.lines))

    def recall(self, agent: str, queries: list[Query]) -> Recall:
        r = Recall()
        r.lines = [l for _, l in self.lines] + list(self.docs)
        r.agents = [a for a, _ in self.lines] + ["handbook"] * len(self.docs)
        r.searches.append({"query": "(whole notebook)", "source": "all", "band": "n/a", "best": 1.0, "n": len(r.lines), "ms": 0.0})
        return r

    def add_document(self, agent: str, filename: str, text: str) -> None:
        self.docs.append(text)

    def put_artifact(self, agent: str, filename: str, data: bytes, content_type: str) -> str:
        import hashlib

        h = hashlib.sha256(data).hexdigest()
        self.artifacts[h] = data
        return h
