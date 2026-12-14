"""The three agents, end to end, on the MOCK context layer (offline, free). These tests prove the agent
logic and handoffs. They say nothing about real Meko retrieval quality: see test_live_meko.py for that."""

import pytest

from tipout_ledger.bench import benchmark, make_inputs, run_arm, summarize
from tipout_ledger.config import Settings
from tipout_ledger.llm import TemplateReasoner
from tipout_ledger.meko import MockContextLayer
from tipout_ledger.pipeline import baseline_ledger, meko_ledger
from tipout_ledger.synth import build_world, make_disputes, next_shift, raw_note


@pytest.fixture()
def setup():
    world = build_world(7, 60)
    ledger = meko_ledger(MockContextLayer(), TemplateReasoner())
    ledger.bootstrap(world)
    return world, ledger


def test_handoff_through_memory_only(setup):
    world, L = setup
    s = next_shift(world, world.n_shifts)
    ig = L.ingest(raw_note(s))
    assert ig.ok and set(ig.flags) == set(world.truth[s.key].flags)
    cr = L.calc(s.date, s.service)  # only date + service: the shift must come from shared memory
    assert cr.ok and cr.payout.shares == world.truth[s.key].shares
    e = s.entries[0]
    q = f"{e.name} asks: why is my share for the {s.key} shift ${cr.payout.shares[e.name] / 100:.2f}? I expected more."
    dr = L.explain(q)
    assert dr.ok and not dr.gap and "policy" in dr.message
    who = {ev["agent"] for ev in L.tracer.events if ev["kind"] == "read"}
    assert "dispute-explainer-agent" in who


def test_gap_when_shift_missing_then_resolved(setup):
    world, L = setup
    s = next_shift(world, world.n_shifts)
    e = s.entries[0]
    q = f"{e.name} asks: why is my share for the {s.key} shift $1.00? I expected more."
    dr = L.explain(q)
    assert dr.gap and "logged the gap" in dr.message
    L.ingest(raw_note(s)); L.calc(s.date, s.service)
    dr2 = L.explain(q)
    assert not dr2.gap


def test_never_solve_it_twice(setup):
    world, L = setup
    import random

    d = make_disputes(world, random.Random(3), None, 1)[0]
    first = L.explain(d.text)
    second = L.explain(d.text)
    assert not first.reused and second.reused
    assert second.usage.in_tokens < first.usage.in_tokens


def test_weight_question_reused_for_next_asker(setup):
    world, L = setup
    a = L.explain("Ana asks: why did the busser weight change, and when?")
    b = L.explain("Leo asks: why did the busser weight change, and when?")
    assert "ruling R1" in a.message and b.reused and b.message.startswith("Leo,")


def test_bad_note_is_rejected(setup):
    _, L = setup
    r = L.ingest("lol the shift went ok")
    assert not r.ok


def test_benchmark_structure_and_fairness():
    s = Settings(backend="mock")
    res = benchmark(s, lambda name: MockContextLayer(), TemplateReasoner(), runs=10, scales=[60], seed=3)
    summ = res["scales"][0]["summary"]
    assert summ["baseline"]["runs"] == summ["meko"]["runs"] == 10
    assert summ["baseline"]["tasks"] == summ["meko"]["tasks"]
    assert summ["meko"]["total_tokens"] < summ["baseline"]["total_tokens"]
    assert summ["baseline"]["quality_mean"] == 1.0
    assert res["backend"]["is_mock"]


def test_baseline_gets_the_whole_notebook():
    world = build_world(7, 30)
    L = baseline_ledger(TemplateReasoner())
    L.bootstrap(world)
    s = next_shift(world, 30)
    r = L.ingest(raw_note(s))
    assert r.usage.in_tokens > 3000
