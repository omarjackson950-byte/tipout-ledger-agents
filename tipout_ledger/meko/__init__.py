from __future__ import annotations

from ..config import Settings
from .base import ContextLayer, Hit, MekoError, MekoQuotaError, SearchResult
from .mcp import CLOUD_URL, LOCAL_URL, McpContextLayer, local_available, local_token
from .mock import MockContextLayer

__all__ = ["ContextLayer", "Hit", "MekoError", "MekoQuotaError", "SearchResult", "connect", "MockContextLayer", "McpContextLayer"]


def connect(settings: Settings | None = None, datapack: str | None = None) -> ContextLayer:
    """Pick a backend. auto = Cloud if MEKO_API_KEY is set, else local Meko if it is running, else MOCK."""
    s = settings or Settings.from_env()
    dp = datapack or s.datapack
    backend = s.backend
    if backend == "auto":
        if s.meko_api_key:
            backend = "cloud"
        elif local_available(s.meko_url or LOCAL_URL):
            backend = "local"
        else:
            backend = "mock"
    if backend == "mock":
        return MockContextLayer()
    if backend == "cloud":
        if not s.meko_api_key:
            raise MekoError("MEKO_BACKEND=cloud needs MEKO_API_KEY (Meko Cloud > Settings > API Keys).")
        return McpContextLayer(s.meko_url or CLOUD_URL, s.meko_api_key, dp, "cloud", s.max_searches)
    if backend == "local":
        return McpContextLayer(s.meko_url or LOCAL_URL, local_token(), dp, "local", s.max_searches)
    raise MekoError(f"Unknown MEKO_BACKEND {backend!r}")
