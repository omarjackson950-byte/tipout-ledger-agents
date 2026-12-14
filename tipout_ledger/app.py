"""A live session: one Meko connection, the three agents, a synthetic world, and a trace."""

from __future__ import annotations

import threading
from typing import Any, Optional

from .bench import benchmark, to_markdown
from .config import Settings
from .ledger import case_id, money
from .llm import make_reasoner
from .meko import ContextLayer, connect
from .pipeline import AGENT_IDS, Ledger, meko_ledger
from .synth import BANNER, RESTAURANT, World, build_world, history_lines, next_shift, raw_note
from .tokens import estimate_tokens
from .trace import Tracer


class Session:
    def __init__(self, settings: Optional[Settings] = None, seed: int = 7, n_shifts: int = 120, datapack: Optional[str] = None) -> None:
        self.settings = settings or Settings.from_env()
        self.reasoner = make_reasoner(self.settings)
        self.layer: ContextLayer = connect(self.settings, datapack)
        self.tracer = Tracer()
        self.ledger: Ledger = meko_ledger(self.layer, self.reasoner, self.tracer)
        self.seed_value, self.n_shifts = seed, n_shifts
        self.world: World = build_world(seed, n_shifts)
        self.next_index = n_shifts
        self.seeded = False
        self.notebook: list[str] = []  # what a no-Meko system would have to hand every agent
        self.pending_examples: dict[str, Any] = {}
        self.bench_state: dict[str, Any] = {"running": False, "progress": "", "result": None, "error": ""}
        self.lock = threading.Lock()

    # -- setup
    def seed(self) -> dict:
        with self.lock:
            if self.seeded:
                return {"already": True}
            info = self.ledger.bootstrap(self.world)
            h = history_lines(self.world)
            self.notebook = [l for k in ("POLICY", "RULING", "STAFF", "SHIFT", "PAYOUT", "OPS") for l in h[k]] + [self.world.handbook]
            self.seeded = True
            return info

    def notebook_tokens(self) -> int:
        return estimate_tokens("\n".join(self.notebook))

    # -- tasks
    def _run(self, fn, *a) -> dict:
        with self.lock:
            if not self.seeded:
                raise RuntimeError("Seed the synthetic ledger first.")
            start = len(self.tracer.events)
            res = fn(*a)
            events = self.tracer.events[start:]
            for e in events:
                if e["kind"] == "write" and e.get("line"):
                    self.notebook.append(e["line"])
            u = res.usage
            return {"ok": getattr(res, "ok", True), "message": res.message, "events": events, "tokens_in": u.in_tokens, "tokens_out": u.out_tokens,
                    "searches": u.searches, "latency_ms": round(u.latency_ms, 1), "notebook_tokens": self.notebook_tokens(),
                    "reused": getattr(res, "reused", False), "gap": getattr(res, "gap", False), "extra": getattr(res, "line", "")}

    def ingest(self, note: str) -> dict:
        return self._run(self.ledger.ingest, note)

    def calc(self, date: str, service: str) -> dict:
        out = self._run(self.ledger.calc, date, service)
        return out

    def explain(self, q: str) -> dict:
        return self._run(self.ledger.explain, q)

    def example(self) -> dict:
        """Draft the next synthetic close-out note (not yet logged) plus two sample questions."""
        with self.lock:
            s = next_shift(self.world, self.next_index)
            self.next_index += 1
            self.pending_examples[s.key] = s
            e = s.entries[0]
            return {"note": raw_note(s), "date": s.date, "service": s.service,
                    "question": f"{e.name} asks: why is my share for the {s.key} shift {money(self.world.truth[s.key].shares[e.name])}? I expected more.",
                    "weight_question": f"{sorted(self.world.staff)[0]} asks: why did the busser weight change, and when?"}

    # -- panels
    def state(self) -> dict:
        d = self.layer.describe()
        mem = []
        try:
            mem = self.layer.list_memories()[:40] if not self.layer.is_mock else self.layer.list_memories()[-40:][::-1]  # type: ignore[attr-defined]
        except Exception:
            pass
        return {"banner": BANNER, "restaurant": RESTAURANT, "backend": d, "seeded": self.seeded, "llm": self.reasoner.name,
                "agents": [a for a in AGENT_IDS], "memories": mem, "notebook_tokens": self.notebook_tokens() if self.seeded else 0,
                "policies": [{"id": p.id, "effective": p.effective, "weights": p.weights} for p in self.world.policies],
                "bench": {k: v for k, v in self.bench_state.items() if k != "result"}, "has_bench": bool(self.bench_state["result"])}

    def start_bench(self, runs: int, scales: list[int]) -> None:
        if self.bench_state["running"]:
            return

        def work() -> None:
            self.bench_state.update(running=True, progress="starting", error="")
            try:
                res = benchmark(self.settings, lambda name: connect(self.settings, name), self.reasoner, runs=runs, scales=scales, seed=self.seed_value,
                                progress=lambda m: self.bench_state.update(progress=m))
                self.bench_state["result"] = {k: v for k, v in res.items() if k != "rows"}
                self.bench_state["markdown"] = to_markdown(res)
            except Exception as e:  # surfaced in the UI
                self.bench_state["error"] = f"{type(e).__name__}: {e}"
            finally:
                self.bench_state["running"] = False

        threading.Thread(target=work, daemon=True).start()
