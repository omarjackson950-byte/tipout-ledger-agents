"""Settings, read from environment variables only. No secrets live in code."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _load_dotenv(path: str = ".env") -> None:
    """Tiny .env loader (no dependency). Existing environment variables win."""
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


@dataclass
class Settings:
    backend: str = "auto"  # auto | cloud | local | mock
    meko_api_key: str = ""
    meko_url: str = ""
    meko_local_token: str = ""
    datapack: str = "tipout-ledger"
    max_searches: int = 600
    llm_provider: str = "template"  # template | openai
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    price_in: float = 3.0
    price_out: float = 15.0

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        e = os.environ.get
        return cls(
            backend=e("MEKO_BACKEND", "auto").lower(),
            meko_api_key=e("MEKO_API_KEY", ""),
            meko_url=e("MEKO_MCP_URL", ""),
            meko_local_token=e("MEKO_LOCAL_TOKEN", ""),
            datapack=e("MEKO_DATAPACK", "tipout-ledger"),
            max_searches=int(e("MEKO_MAX_SEARCHES", "600")),
            llm_provider=e("LLM_PROVIDER", "template").lower(),
            llm_base_url=e("LLM_BASE_URL", ""),
            llm_api_key=e("LLM_API_KEY", ""),
            llm_model=e("LLM_MODEL", ""),
            price_in=float(e("PRICE_IN_PER_MTOK", "3.0")),
            price_out=float(e("PRICE_OUT_PER_MTOK", "15.0")),
        )
