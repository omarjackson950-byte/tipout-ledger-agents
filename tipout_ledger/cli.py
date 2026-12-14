"""Command line: info, demo, bench, serve."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .app import Session
from .bench import benchmark, to_markdown
from .config import Settings
from .meko import connect
from .llm import make_reasoner
from .synth import BANNER

RESULTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "results")


def _hr(t: str) -> None:
    print("\n" + "=" * 8 + " " + t + " " + "=" * 8)


def cmd_info(args) -> int:
    s = Settings.from_env()
    layer = connect(s)
    print("backend:", layer.label, "(MOCK, not Meko)" if layer.is_mock else "")
    print("llm provider:", s.llm_provider)
    print(BANNER)
    return 0


def cmd_demo(args) -> int:
    s = Settings.from_env()
    sess = Session(s, seed=args.seed, n_shifts=args.shifts)
    print(BANNER)
    print("Backend:", sess.layer.label, "| reasoner:", sess.reasoner.name)
    _hr("0. Import the synthetic ledger (policies and rulings are promoted to shared knowledge)")
    print(sess.seed())
    ex = sess.example()
    _hr("1. Shift-log agent reads a close-out note")
    print(ex["note"])
    r = sess.ingest(ex["note"])
    print(r["message"][:300]); print("tokens in:", r["tokens_in"], "| whole notebook would be:", r["notebook_tokens"])
    _hr("2. Pool-calc agent is given only the date and service")
    r = sess.calc(ex["date"], ex["service"])
    print(r["message"]); print("tokens in:", r["tokens_in"])
    _hr("3. Dispute explainer reads what the other two wrote")
    print(ex["question"])
    r = sess.explain(ex["question"])
    print(r["message"]); print("tokens in:", r["tokens_in"], "| searches:", r["searches"])
    for e in r["events"]:
        if e["kind"] == "read":
            print("  read:", e["lines"], "lines written by", e["written_by"])
    _hr("4. Same question again: reused, not recomputed")
    r = sess.explain(ex["question"])
    print("reused:", r["reused"], "| tokens in:", r["tokens_in"])
    _hr("5. Self-learning loop: ask about a shift nobody has logged yet")
    late = sess.example()
    q = late["question"]
    r = sess.explain(q)
    print(q); print(r["message"]); print("gap flagged:", r["gap"])
    print("-> the manager's note arrives, the two other agents catch up:")
    sess.ingest(late["note"]); sess.calc(late["date"], late["service"])
    r = sess.explain(q)
    print(r["message"][:260]); print("gap flagged now:", r["gap"])
    _hr("6. Why did a weight change? (policy + ruling from shared knowledge)")
    r = sess.explain(ex["weight_question"])
    print(r["message"])
    r2 = sess.explain(ex["weight_question"].replace(ex["weight_question"].split()[0], "Zoe", 1))
    print("second asker, reused:", r2["reused"], "| tokens in:", r2["tokens_in"])
    sl = getattr(sess.layer, "selflearning_status", lambda: None)()
    if sl:
        _hr("7. Meko Self-learning (Cloud): how well did this datapack answer the agents' searches?")
        q = sl.get("quality", {})
        print(f"search quality: {q.get('pct')}% of {q.get('searches')} searches found a strong match ({q.get('high')} high)")
        for t in sl.get("todos", []):
            if t.get("state") == "todo" and t.get("group") == "improve":
                print("  to-do:", t.get("title"), "-", [e.get("label") for e in t.get("examples", [])][:3])
    m = getattr(sess.layer, "metrics", lambda: None)()
    if m:
        print("\nMeko datapack metrics (its own numbers):", json.dumps(m)[:400])
    return 0


def cmd_bench(args) -> int:
    s = Settings.from_env()
    if args.backend:
        s.backend = args.backend
    reasoner = make_reasoner(s)
    scales = [int(x) for x in args.scales.split(",")]

    def mk(name: str):
        return connect(s, name if s.backend != "cloud" else s.datapack)

    t0 = time.time()
    res = benchmark(s, mk, reasoner, runs=args.runs, scales=scales, seed=args.seed, progress=lambda m: print("  ", m, flush=True) if args.verbose else None)
    md = to_markdown(res)
    print(md)
    print(f"finished in {time.time() - t0:.1f}s")
    if args.save:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        slim = {k: v for k, v in res.items() if k != "rows"}
        tag = "cloud" if res["backend"].get("kind") == "cloud" else "latest"
        with open(os.path.join(RESULTS_DIR, f"benchmark-{tag}.json"), "w") as fh:
            json.dump(slim, fh, indent=1)
        with open(os.path.join(RESULTS_DIR, f"benchmark-{tag}-rows.json" if tag == "cloud" else "benchmark-rows.json"), "w") as fh:
            json.dump(res["rows"], fh)
        with open(os.path.join(RESULTS_DIR, f"benchmark-{tag}.md"), "w") as fh:
            fh.write(md)
        print("saved to", RESULTS_DIR)
    return 0


def cmd_serve(args) -> int:
    from .server import serve

    s = Settings.from_env()
    sess = Session(s, seed=args.seed, n_shifts=args.shifts)
    serve(sess, args.host, args.port)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="tipout-ledger", description="Three agents, one shared Meko memory. Synthetic data only.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="show which Meko backend would be used").set_defaults(fn=cmd_info)
    d = sub.add_parser("demo", help="scripted walk-through of all three agents (good for the screen recording)")
    d.add_argument("--seed", type=int, default=7); d.add_argument("--shifts", type=int, default=120); d.set_defaults(fn=cmd_demo)
    b = sub.add_parser("bench", help="token + quality benchmark, with vs without Meko")
    b.add_argument("--runs", type=int, default=20); b.add_argument("--scales", default="120"); b.add_argument("--seed", type=int, default=7)
    b.add_argument("--backend", choices=["auto", "cloud", "local", "mock"]); b.add_argument("--save", action="store_true"); b.add_argument("--verbose", action="store_true")
    b.set_defaults(fn=cmd_bench)
    s = sub.add_parser("serve", help="web UI")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8080); s.add_argument("--seed", type=int, default=7); s.add_argument("--shifts", type=int, default=120)
    s.set_defaults(fn=cmd_serve)
    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except Exception as e:  # friendly errors for setup problems
        print(f"error: {e}", file=sys.stderr)
        return 1
