"""Token and quality benchmark: the same three-agent workload with and without Meko.

Arm "baseline": no context layer. All agents share one notebook and each is handed the
  WHOLE notebook (history, policies, rulings, handbook) in its prompt, the usual
  context-stuffing handoff.
Arm "meko": identical agents, but each one recalls only what a Meko search returns.

Both arms receive the same synthetic inputs in the same order. Quality is scored against
the generator's ground truth (exact payouts, planted role changes, facts an explanation
must contain), not by a model. Tokens are the size of the prompt each agent would send
(see tokens.py and llm.py for what is estimated and what is measured).
"""

from __future__ import annotations

import json
import os
import random
import statistics
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from .config import Settings
from .ledger import Shift
from .meko.base import ContextLayer
from .pipeline import AGENT_IDS, Ledger, baseline_ledger, meko_ledger
from .synth import Dispute, World, build_world, make_disputes, next_shift, raw_note
from .trace import Tracer


@dataclass
class RunInput:
    run: int
    shift: Shift
    raw: str
    disputes: list[Dispute]
    repeat: bool = False  # last dispute repeats an earlier one (reuse test)


def make_inputs(world: World, n_runs: int, seed: int) -> list[RunInput]:
    rng = random.Random(seed * 1009 + 3)
    out: list[RunInput] = []
    prev_old: Optional[Dispute] = None
    for k in range(n_runs):
        s = next_shift(world, world.n_shifts + k)
        ds = make_disputes(world, rng, s, n_amount=2, with_weight=(k % 4 == 3))
        repeat = False
        if k % 3 == 2 and prev_old is not None:
            ds.append(prev_old)
            repeat = True
        prev_old = next((d for d in ds if d.kind == "amount" and d.shift_key != s.key), prev_old)
        out.append(RunInput(k, s, raw_note(s), ds, repeat))
    return out


def _facts_score(text: str, expected: list[str]) -> float:
    low = text.lower()
    return sum(1 for e in expected if e.lower() in low) / max(1, len(expected))


def run_arm(arm: str, ledger: Ledger, world: World, inputs: list[RunInput], scale: int, progress: Optional[Callable[[str], None]] = None) -> list[dict]:
    rows: list[dict] = []

    def rec(run: int, agent: str, task: str, usage, quality: float, **extra) -> None:
        rows.append({"arm": arm, "scale": scale, "run": run, "agent": agent, "task": task, "in_tokens": usage.in_tokens, "out_tokens": usage.out_tokens,
                     "latency_ms": round(usage.latency_ms, 2), "searches": usage.searches, "quality": round(quality, 4), **extra})

    for ri in inputs:
        s = ri.shift
        truth = world.truth[s.key]
        ig = ledger.ingest(ri.raw)
        q = 0.0
        if ig.ok and ig.shift:
            struct = ig.shift.entries == s.entries and ig.shift.card == s.card and ig.shift.cash == s.cash
            flags = set(ig.flags) == set(truth.flags)
            q = 0.5 * struct + 0.5 * flags
        rec(ri.run, "shift-log-agent", "ingest", ig.usage, q)
        cr = ledger.calc(s.date, s.service)
        q = 0.0
        if cr.ok and cr.payout:
            right = sum(1 for n, c in truth.shares.items() if cr.payout.shares.get(n) == c)
            q = right / max(1, len(truth.shares)) if cr.payout.policy_id == truth.policy_id else 0.0
        rec(ri.run, "pool-calc-agent", "calc", cr.usage, q)
        for j, d in enumerate(ri.disputes):
            dr = ledger.explain(d.text)
            q = 0.0 if dr.gap else _facts_score(dr.message, d.expected)
            missing = [e for e in d.expected if e.lower() not in dr.message.lower()]
            kind = "dispute-repeat" if (ri.repeat and j == len(ri.disputes) - 1) else f"dispute-{d.kind}"
            rec(ri.run, "dispute-explainer-agent", kind, dr.usage, q, reused=dr.reused, gap=dr.gap, reason=dr.reason, missing=missing, question=d.text)
        if progress:
            progress(f"{arm} scale={scale} run {ri.run + 1}/{len(inputs)}")
    return rows


def summarize(rows: list[dict], price_in: float, price_out: float) -> dict:
    out: dict = {}
    for arm in sorted({r["arm"] for r in rows}):
        rs = [r for r in rows if r["arm"] == arm]
        runs = sorted({r["run"] for r in rs})
        per_run_tokens = [sum(r["in_tokens"] + r["out_tokens"] for r in rs if r["run"] == k) for k in runs]
        tin = sum(r["in_tokens"] for r in rs)
        tout = sum(r["out_tokens"] for r in rs)
        by_task: dict = {}
        for t in sorted({r["task"] for r in rs}):
            tr = [r for r in rs if r["task"] == t]
            by_task[t] = {
                "n": len(tr),
                "mean_in_tokens": round(statistics.mean(r["in_tokens"] for r in tr), 1),
                "mean_latency_ms": round(statistics.mean(r["latency_ms"] for r in tr), 2),
                "quality": round(statistics.mean(r["quality"] for r in tr), 4),
            }
        out[arm] = {
            "runs": len(runs),
            "tasks": len(rs),
            "total_in_tokens": tin,
            "total_out_tokens": tout,
            "total_tokens": tin + tout,
            "tokens_per_run_mean": round(statistics.mean(per_run_tokens), 1),
            "tokens_per_run_min": min(per_run_tokens),
            "tokens_per_run_max": max(per_run_tokens),
            "tokens_per_task_mean": round((tin + tout) / max(1, len(rs)), 1),
            "latency_ms_per_task_mean": round(statistics.mean(r["latency_ms"] for r in rs), 2),
            "searches_total": sum(r["searches"] for r in rs),
            "cost_usd": round((tin * price_in + tout * price_out) / 1e6, 4),
            "quality_mean": round(statistics.mean(r["quality"] for r in rs), 4),
            "gaps": sum(1 for r in rs if r.get("gap")),
            "reused_explanations": sum(1 for r in rs if r.get("reused")),
            "by_task": by_task,
        }
    if "baseline" in out and "meko" in out and out["meko"]["total_tokens"]:
        out["reduction_factor"] = round(out["baseline"]["total_tokens"] / out["meko"]["total_tokens"], 2)
        out["token_reduction_pct"] = round(100 * (1 - out["meko"]["total_tokens"] / out["baseline"]["total_tokens"]), 1)
        out["quality_delta"] = round(out["meko"]["quality_mean"] - out["baseline"]["quality_mean"], 4)
    return out


def benchmark(settings: Settings, make_layer: Callable[[str], ContextLayer], reasoner, runs: int = 20, scales: Optional[list[int]] = None, seed: int = 7,
              progress: Optional[Callable[[str], None]] = None, cleanup: bool = True) -> dict:
    scales = scales or [120]
    result: dict = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "seed": seed, "runs_per_arm": runs, "scales": [], "data": "SYNTHETIC",
                    "reasoner": reasoner.name, "token_counter": os.environ.get("TOKEN_COUNTER", "chars/4 heuristic"),
                    "prices_usd_per_mtok": {"in": settings.price_in, "out": settings.price_out}}
    all_rows: list[dict] = []
    for scale in scales:
        world = build_world(seed, scale)
        inputs = make_inputs(world, runs, seed)
        base = baseline_ledger(reasoner)
        base.bootstrap(world)
        rows_b = run_arm("baseline", base, world, inputs, scale, progress)
        layer = make_layer(f"tipout-bench-{scale}-{int(time.time())}")
        try:
            tracer = Tracer()
            mk = meko_ledger(layer, reasoner, tracer)
            setup = mk.bootstrap(world)
            rows_m = run_arm("meko", mk, world, inputs, scale, progress)
            desc = layer.describe()
            sl = getattr(layer, "selflearning_status", lambda: None)()
            if isinstance(sl, dict) and sl.get("quality"):
                desc["selflearning"] = {"quality": sl.get("quality"), "open_fixes": [t.get("title") for t in sl.get("todos", []) if t.get("state") == "todo" and t.get("group") == "improve"]}
            if getattr(layer, "kind", "") == "cloud":
                desc["tool_calls"] = dict(getattr(getattr(layer, "client", None), "tool_calls", {}))
        finally:
            if cleanup and hasattr(layer, "delete_datapack") and layer.kind == "local":
                try:
                    layer.delete_datapack()  # type: ignore[attr-defined]
                except Exception:
                    pass
        summ = summarize(rows_b + rows_m, settings.price_in, settings.price_out)
        result["scales"].append({"ledger_shifts": scale, "setup": setup, "summary": summ, "backend": desc})
        all_rows += rows_b + rows_m
    result["rows"] = all_rows
    result["backend"] = desc
    return result


def to_markdown(res: dict) -> str:
    b = res["backend"]
    lines = [f"# Benchmark results ({res['generated_at']})", "",
             f"- Backend for the Meko arm: **{b['label']}**" + (" **(MOCK: not a Meko result)**" if b.get("is_mock") else ""),
             f"- Data: {res['data']} (seed {res['seed']}); {res['runs_per_arm']} runs per arm per scale; each run = 1 ingest + 1 pool split + 2 to 4 dispute explanations",
             f"- Reasoner: {res['reasoner']}; token counter: {res['token_counter']}; assumed prices: ${res['prices_usd_per_mtok']['in']}/M in, ${res['prices_usd_per_mtok']['out']}/M out", ""]
    lines += ["| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |", "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for sc in res["scales"]:
        for arm in ("baseline", "meko"):
            a = sc["summary"][arm]
            lines.append(f"| {sc['ledger_shifts']} | {arm} | {a['tokens_per_run_mean']:,.0f} | {a['tokens_per_task_mean']:,.0f} | {a['total_tokens']:,} | ${a['cost_usd']:.4f} | {a['latency_ms_per_task_mean']:.1f} ms | {a['quality_mean']:.3f} | {a['searches_total']} |")
    lines += ["", "| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |", "|---:|---:|---:|---:|"]
    for sc in res["scales"]:
        s = sc["summary"]
        lines.append(f"| {sc['ledger_shifts']} | {s.get('token_reduction_pct', 0)}% | {s.get('reduction_factor', 0)}x | {s.get('quality_delta', 0):+.3f} |")
    return "\n".join(lines) + "\n"
