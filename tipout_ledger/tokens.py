"""Token estimation.

The default estimator is the common ~4 characters per token heuristic. It is an
ESTIMATE, applied identically to both benchmark arms. Set TOKEN_COUNTER=tiktoken
(and pip install tiktoken) for a closer number. When a real LLM provider returns
usage, the benchmark records the provider's own counts as well.
"""

from __future__ import annotations

import math
import os

_enc = None


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    if os.environ.get("TOKEN_COUNTER") == "tiktoken":
        global _enc
        try:
            if _enc is None:
                import tiktoken  # type: ignore

                _enc = tiktoken.get_encoding("cl100k_base")
            return len(_enc.encode(text))
        except Exception:  # fall back silently to the heuristic
            pass
    return max(1, math.ceil(len(text) / 4))
