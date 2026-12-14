"""Wires the three agents to one memory backend and imports the synthetic history."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from .agents import CalcResult, DisputeExplainerAgent, DisputeResult, IngestResult, PoolCalcAgent, ShiftLogAgent
from .meko.base import ContextLayer
from .ledger import case_id
from .memory import MekoMemory, MemoryBackend, NotebookMemory
from .synth import World, history_lines
from .trace import Tracer

AGENT_IDS = ["ledger-import", "house-manager", "shift-log-agent", "pool-calc-agent", "dispute-explainer-agent"]


class Ledger:
    def __init__(self, mem: MemoryBackend, reasoner, tracer: Optional[Tracer] = None) -> None:
        self.mem = mem
        self.tracer = tracer or Tracer()
        self.shift_log = ShiftLogAgent(mem, reasoner, self.tracer)
        self.pool_calc = PoolCalcAgent(mem, reasoner, self.tracer)
        self.dispute = DisputeExplainerAgent(mem, reasoner, self.tracer)

    # The three public tasks. Handoffs happen ONLY through memory: the calculator is given a
    # date and a service, never the shift; the explainer is given a question, never the payout.
    def ingest(self, raw_note: str) -> IngestResult:
        return self.shift_log.ingest(raw_note)

    def calc(self, date: str, service: str) -> CalcResult:
        return self.pool_calc.calc(date, service)

    def explain(self, question: str) -> DisputeResult:
        return self.dispute.explain(question)

    def bootstrap(self, world: World, progress=None) -> dict:
        """Import the pre-existing synthetic ledger. Setup cost, reported separately from task cost."""
        t0 = time.perf_counter()
        h = history_lines(world)
        n = 0
        layer = getattr(self.mem, "layer", None)
        if layer is not None and layer.kind == "cloud":
            layer.sync_writes = False  # Cloud makes a written message readable after ~5 s: wait once at the end, not per shift
        # Institutional knowledge (policies, rulings, handbook) is promoted: the manager's decision to share it.
        for line in h["POLICY"] + h["RULING"]:
            self.mem.write("house-manager", line, promote=True)
            n += 1
        self.mem.add_document("house-manager", "handbook.md", world.handbook)
        for line in h["STAFF"]:
            self.mem.write("ledger-import", line)
            n += 1
        for i, (s, p) in enumerate(zip(h["SHIFT"], h["PAYOUT"])):
            cs = case_id(" ".join(s.split()[1:3]))
            self.mem.write("ledger-import", s, case=cs)
            self.mem.write("ledger-import", p, case=cs)
            self.mem.record_turn("ledger-import", f"import history for {cs}", "", "Imported from the pre-existing synthetic ledger.", ["import"], case=cs)
            n += 2
            if progress and i % 20 == 0:
                progress(i, len(h["SHIFT"]))
        for line in h["OPS"]:
            self.mem.write("ledger-import", line)
            n += 1
        if layer is not None:
            layer.sync_writes = True
            left = layer.settle()
            if left:
                raise RuntimeError(f"{left} imported case-file messages are still not readable after 60 s; retry.")
        return {"memories_written": n, "seconds": round(time.perf_counter() - t0, 2)}


def meko_ledger(layer: ContextLayer, reasoner, tracer: Optional[Tracer] = None) -> Ledger:
    tr = tracer or Tracer()
    layer.listener = lambda ev: tr.emit(ev.get("agent", "meko"), "meko_" + ev.get("type", "call"), **{k: v for k, v in ev.items() if k not in ("type", "agent")})
    return Ledger(MekoMemory(layer), reasoner, tr)


def baseline_ledger(reasoner, tracer: Optional[Tracer] = None) -> Ledger:
    return Ledger(NotebookMemory(), reasoner, tracer)
