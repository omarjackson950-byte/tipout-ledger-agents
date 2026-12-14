"""Runs against a REAL Meko (local open-source install, or Cloud if MEKO_API_KEY is set).
Skipped automatically when none is reachable. Uses a throwaway datapack on local Meko."""

import os
import time
import uuid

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
    # Cloud free plans cap datapacks (10, ever): reuse one fixed test datapack. Local gets a throwaway one.
    name = "tipout-ledger-test" if s.backend == "cloud" else f"tipout-test-{int(time.time())}"
    lay = connect(s, name)
    assert isinstance(lay, McpContextLayer)
    yield lay
    if lay.kind == "local":
        lay.delete_datapack()


def test_roundtrip_memory_across_agents(layer):
    nm = uuid.uuid4().hex[:6]
    # Cloud memory search is semantic, and memory_add de-duplicates near-identical facts (a re-run of this test
    # may update an existing memory instead of adding a new one), so assert on the distinctive words, not the id.
    layer.add_memory("shift-log-agent", f"Quillfeather the sommelier works the mezzanine wine bar on Tuesdays (test {nm})")
    hits = []
    for _ in range(12):  # Meko indexes memories asynchronously (Cloud: seconds, sometimes tens of seconds)
        res = layer.search("dispute-explainer-agent", "Who is the sommelier on the mezzanine wine bar, Quillfeather?", "memory", 5)
        hits = [h for h in res.hits if "Quillfeather" in h.text]
        if hits:
            break
        time.sleep(3)
    assert hits
    assert any(h.agent_id == "shift-log-agent" for h in hits)  # written by one agent, read by another

def test_case_file_is_exact_and_visible_to_every_agent(layer):
    cid = "S" + uuid.uuid4().hex[:8].upper()
    layer.write_case("shift-log-agent", cid, "ingest", "SHIFT 2026-01-01 lunch | x", "r", ["a"])
    layer.write_case("pool-calc-agent", cid, "calc", "PAYOUT 2026-01-01 lunch | y", "r", ["b"])
    pairs = layer.open_case(cid)
    assert [a for a, _ in pairs] == ["shift-log-agent", "pool-calc-agent"]


def test_promote_moves_memory_into_shared_knowledge(layer):
    tag = "P" + uuid.uuid4().hex[:5].upper()
    mid = layer.add_memory("house-manager", f"POLICY {tag} effective 2030-01-01: weights server 1 | ruling R9 | reason: test")
    layer.promote("house-manager", [mid])
    for _ in range(20):  # promotion indexes into the knowledge base asynchronously
        res = layer.search("pool-calc-agent", f"POLICY {tag} effective weights", "knowledge_base", 5)
        if any(tag in h.text for h in res.hits):
            break
        time.sleep(3)
    assert any(tag in h.text for h in res.hits)


def test_artifact_roundtrip(layer):
    h = layer.put_artifact("pool-calc-agent", "t.csv", b"a,b\n1,2\n", "text/csv")
    assert len(h) == 64
    assert b"a,b" in layer.get_artifact("dispute-explainer-agent", h)


@pytest.mark.skipif(os.environ.get("MEKO_CLOUD_FULL_TEST") != "1" and _real() == "cloud", reason="spends ~50 Cloud free-plan turns and needs a clean datapack; set MEKO_CLOUD_FULL_TEST=1 (the demo and benchmark cover this path)")
def test_full_pipeline_on_real_meko(layer):
    n = 12 if layer.kind == "cloud" else 40  # keep the Cloud free-plan spend small
    world = build_world(7, n)
    L = meko_ledger(layer, TemplateReasoner())
    L.bootstrap(world)
    s = next_shift(world, n)
    assert L.ingest(raw_note(s)).ok
    cr = L.calc(s.date, s.service)
    assert cr.ok and cr.payout.shares == world.truth[s.key].shares
    e = s.entries[0]
    d = L.explain(f"{e.name} asks: why is my share for the {s.key} shift ${cr.payout.shares[e.name] / 100:.2f}? I expected more.")
    assert not d.gap and "policy" in d.message
