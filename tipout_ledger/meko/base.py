"""The context-layer interface every agent talks to.

Agents never import an HTTP client. They use ContextLayer, which has two
implementations: McpContextLayer (real Meko, local or Cloud, over MCP) and
MockContextLayer (in-memory, clearly labeled MOCK, offline dev and CI only).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Optional


class MekoError(RuntimeError):
    pass


class MekoQuotaError(MekoError):
    """Meko reported a free-tier limit (free_tier_limit_reached) or our own search cap was hit."""


@dataclass
class Hit:
    id: str
    text: str
    score: float
    source: str  # memory | knowledge_base | conversation
    agent_id: str = ""


@dataclass
class SearchResult:
    query: str
    hits: list[Hit]
    latency_ms: float = 0.0
    meko_reported: Optional[dict] = None  # Meko's own token_savings estimate, if returned

    @property
    def best(self) -> float:
        return max((h.score for h in self.hits), default=0.0)

    @property
    def band(self) -> str:
        """Meko's documented bands: high >= 0.75, mid >= 0.50, else low."""
        if not self.hits:
            return "none"
        b = self.best
        return "high" if b >= 0.75 else "mid" if b >= 0.5 else "low"


Listener = Callable[[dict], None]


class ContextLayer(ABC):
    kind: str = "abstract"  # mock | local | cloud
    label: str = ""
    is_mock: bool = False

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.listener: Optional[Listener] = None
        self.max_searches: int = 10**9
        self.sync_writes = True

    def _emit(self, **ev: object) -> None:
        if self.listener:
            self.listener(dict(ev))

    def _count_search(self) -> None:
        self.calls["search"] += 1
        if self.calls["search"] > self.max_searches:
            raise MekoQuotaError(
                f"Search cap reached ({self.max_searches}). Raise MEKO_MAX_SEARCHES or use a local Meko; "
                "Meko Cloud Free allows 1,000 context searches for the life of the account."
            )

    # --- memory ---
    @abstractmethod
    def add_memory(self, agent_id: str, text: str) -> str: ...

    @abstractmethod
    def search(self, agent_id: str, query: str, source: str = "memory", limit: int = 5) -> SearchResult:
        """source: memory | knowledge_base | all"""

    @abstractmethod
    def promote(self, agent_id: str, memory_ids: list[str]) -> None: ...

    @abstractmethod
    def add_document(self, agent_id: str, filename: str, text: str) -> None: ...

    @abstractmethod
    def put_artifact(self, agent_id: str, filename: str, data: bytes, content_type: str) -> str: ...

    @abstractmethod
    def get_artifact(self, agent_id: str, content_hash: str) -> bytes: ...

    @abstractmethod
    def write_case(self, agent_id: str, case: str, task_input: str, output: str, reasoning: str, plan: list[str]) -> None:
        """Append one agent step to a shift's CASE FILE: a Meko conversation every agent writes into
        under its own name. It is both the shared record and that step's decision trace."""

    @abstractmethod
    def open_case(self, case: str) -> list[tuple[str, str]]:
        """Return (agent, line) for every line in a case file, exactly, by id (no ranking)."""

    @abstractmethod
    def record_turn(self, agent_id: str, user_input: str, output: str, reasoning: str, plan: list[str]) -> None:
        """Save one decision-trace turn (input, output, reasoning, plan) to Meko conversations."""

    @abstractmethod
    def list_memories(self, agent_id: str = "") -> list[dict]: ...

    def report_tokens(self, agent_id: str, name: str, input_tokens: int, output_tokens: int, model: str) -> None:
        """Optional: Meko Cloud's track_token_usage. A no-op where unsupported."""

    def describe(self) -> dict:
        return {"kind": self.kind, "label": self.label, "is_mock": self.is_mock, "calls": dict(self.calls)}

    def settle(self, timeout: float = 60.0) -> int:
        """Wait for bulk-imported writes to become readable (only Meko needs this). Returns how many are still pending."""
        return 0

    def close(self) -> None:
        pass
