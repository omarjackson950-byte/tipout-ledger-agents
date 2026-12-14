from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from ..llm import Completion
from ..memory import MemoryBackend, Query, Recall
from ..trace import Tracer


@dataclass
class Usage:
    in_tokens: int = 0
    out_tokens: int = 0
    llm_calls: int = 0
    searches: int = 0
    latency_ms: float = 0.0

    def add(self, c: Completion) -> None:
        self.in_tokens += c.in_tokens
        self.out_tokens += c.out_tokens
        self.llm_calls += 1


class Agent:
    """Shared plumbing. Subclasses set name and system and implement one public task method."""

    name = "agent"
    system = ""

    def __init__(self, mem: MemoryBackend, reasoner, tracer: Tracer) -> None:
        self.mem, self.reasoner, self.tracer = mem, reasoner, tracer

    def recall(self, queries: list[Query], usage: Usage) -> Recall:
        t0 = time.perf_counter()
        r = self.mem.recall(self.name, queries)
        usage.latency_ms += (time.perf_counter() - t0) * 1000
        usage.searches += len(queries) if self.mem.uses_meko else 0
        for s in r.searches:
            self.tracer.emit(self.name, "search", **s)
        by_agent: dict[str, int] = {}
        for a in r.agents:
            by_agent[a or "?"] = by_agent.get(a or "?", 0) + 1
        if self.mem.uses_meko:
            self.tracer.emit(self.name, "read", lines=len(r.lines), written_by=by_agent)
        return r

    def think(self, context: list[str], task: str, draft: str, usage: Usage) -> str:
        context = list(dict.fromkeys(context))  # the same line retrieved twice is only sent once
        t0 = time.perf_counter()
        c = self.reasoner.complete(self.system, context, task, draft)
        usage.latency_ms += (time.perf_counter() - t0) * 1000
        usage.add(c)
        self.tracer.emit(self.name, "llm", in_tokens=c.in_tokens, out_tokens=c.out_tokens, sent=c.sent, model=c.model)
        return c.text

    def finish(self, task_input: str, output: str, reasoning: str, plan: list[str], usage: Usage, case: str = "") -> None:
        """Save the decision trace into Meko (a no-op for the baseline notebook)."""
        t0 = time.perf_counter()
        self.mem.record_turn(self.name, task_input, output, reasoning, plan, case=case)
        if usage.in_tokens or usage.out_tokens:
            model = getattr(self.reasoner, "name", "template")
            self.mem.report_usage(self.name, "LLM Response" if model != "template" else "Agent task (token estimate, no model call)", usage.in_tokens, usage.out_tokens, model)
        usage.latency_ms += (time.perf_counter() - t0) * 1000
