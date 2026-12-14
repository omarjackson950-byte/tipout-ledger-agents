"""Runs against a REAL Meko (local open-source install, or Cloud if MEKO_API_KEY is set).
Skipped automatically when none is reachable. Uses a throwaway datapack on local Meko."""

import os
import time

import pytest

from tipout_ledger.config import Settings
from tipout_ledger.llm import TemplateReasoner
from tipout_ledger.meko import McpContextLayer, connect
from tipout_ledger.meko.mcp import LOCAL_URL, local_available
from tipout_ledger.pipeline import meko_ledger
from tipout_ledger.synth import build_world, next_shift, raw_note


def _real():
    s = Settings.from_env()
    if s.meko_api_key:
        return "cloud"
    if local_available(LOCAL_URL):
        return "local"
    return None


pytestmark = pytest.mark.skipif(_real() is None, reason="no Meko reachable (start one: curl -fsSL https://mekodata.ai/install.sh | sh)")


@pytest.fixture(scope="module")
def layer():
    s = Settings.from_env()
    s.backend = _real()
    name = f"tipout-test-{int(time.time())}"
    lay = connect(s, name)
    assert isinstance(lay, McpContextLayer)
    yield lay
    if lay.kind == "local":
        lay.delete_datapack()


def test_roundtrip_memory_across_agents(layer):
    layer.add_memory("shift-log-agent", "STAFF Zed: usual role server; on the roster since 2026-01-05")
    for _ in range(10):  # Meko indexes memories asynchronously
        res = layer.search("dispute-explainer-agent", "STAFF usual role Zed", "memory", 3)
        if any("Zed" in h.text for h in res.hits):
            break
        time.sleep(1)
    assert any("Zed" in h.text for h in res.hits)
    assert any(h.agent_id == "shift-log-agent" for h in res.hits)  # written by one agent, read by another


def test_case_file_is_exact_and_visible_to_every_agent(layer):
    layer.write_case("shift-log-agent", "S20260101L", "ingest", "SHIFT 2026-01-01 lunch | x", "r", ["a"])
    layer.write_case("pool-calc-agent", "S20260101L", "calc", "PAYOUT 2026-01-01 lunch | y", "r", ["b"])
    pairs = layer.open_case("S20260101L")
    assert [a for a, _ in pairs] == ["shift-log-agent", "pool-calc-agent"]


def test_promote_moves_memory_into_shared_knowledge(layer):
    mid = layer.add_memory("house-manager", "POLICY P9 effective 2030-01-01: weights server 1 | ruling R9 | reason: test")
    layer.promote("house-manager", [mid])
    res = layer.search("pool-calc-agent", "POLICY P9 effective weights", "knowledge_base", 3)
    assert any("P9" in h.text for h in res.hits)


def test_artifact_roundtrip(layer):
    h = layer.put_artifact("pool-calc-agent", "t.csv", b"a,b\n1,2\n", "text/csv")
    assert len(h) == 64
    assert b"a,b" in layer.get_artifact("dispute-explainer-agent", h)


def test_full_pipeline_on_real_meko(layer):
    world = build_world(7, 40)
    L = meko_ledger(layer, TemplateReasoner())
    L.bootstrap(world)
    s = next_shift(world, 40)
    assert L.ingest(raw_note(s)).ok
    cr = L.calc(s.date, s.service)
    assert cr.ok and cr.payout.shares == world.truth[s.key].shares
    e = s.entries[0]
    d = L.explain(f"{e.name} asks: why is my share for the {s.key} shift ${cr.payout.shares[e.name] / 100:.2f}? I expected more.")
    assert not d.gap and "policy" in d.message
