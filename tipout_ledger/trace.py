"""A small decision-trace recorder. Every agent step (search, hit, decision, token count)
is appended here so the UI, the benchmark and the demo video can answer "why did the
agent do that?". The same story is also saved into Meko conversations (record_turn)."""

from __future__ import annotations

import json
import time
from typing import Any, Optional


class Tracer:
    def __init__(self, path: Optional[str] = None) -> None:
        self.events: list[dict[str, Any]] = []
        self.path = path
        self.task = ""
        self.seq = 0

    def begin(self, task: str) -> None:
        self.task = task

    def emit(self, agent: str, kind: str, **data: Any) -> dict:
        self.seq += 1
        ev = {"seq": self.seq, "t": round(time.time(), 3), "task": self.task, "agent": agent, "kind": kind, **data}
        self.events.append(ev)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(ev) + "\n")
        return ev

    def for_task(self, task: str) -> list[dict]:
        return [e for e in self.events if e["task"] == task]
