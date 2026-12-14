"""Reasoners: how an agent's prompt becomes text.

template (default): deterministic and free. It does NOT call a model. The agent builds
  the exact prompt it WOULD send (system + retrieved context + task), the tokens of
  that prompt are counted, and the answer is the agent's own deterministic draft.
  This makes the benchmark reproducible offline, and it measures context size and
  retrieval quality, not model quality.

openai: any OpenAI-compatible /chat/completions endpoint (Ollama, Groq or OpenRouter
  free models, or a paid API). The model rewrites the agent's draft into plain
  language, and the provider's own token usage is recorded. Cost is whatever the
  provider charges; the default needs no key and costs nothing.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import Settings
from .tokens import estimate_tokens


@dataclass
class Completion:
    text: str
    in_tokens: int
    out_tokens: int
    sent: bool  # True if a real model call was made
    model: str


def build_prompt(system: str, context: list[str], task: str, draft: str) -> str:
    ctx = "\n".join(f"- {c}" for c in context) if context else "(no context retrieved)"
    return f"{system}\n\nCONTEXT:\n{ctx}\n\nTASK: {task}\n\nDRAFT TO FINALIZE (keep every number and id exactly):\n{draft}"


class TemplateReasoner:
    name = "template"
    model = "template-offline"

    def complete(self, system: str, context: list[str], task: str, draft: str) -> Completion:
        prompt = build_prompt(system, context, task, draft)
        return Completion(draft, estimate_tokens(prompt), estimate_tokens(draft), False, self.model)


class OpenAIReasoner:
    name = "openai"

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base, self.key, self.model = base_url.rstrip("/"), api_key, model

    def complete(self, system: str, context: list[str], task: str, draft: str) -> Completion:
        prompt = build_prompt(system, context, task, draft)
        body = json.dumps({"model": self.model, "messages": [{"role": "user", "content": prompt}], "temperature": 0}).encode()
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        try:
            req = urllib.request.Request(self.base + "/chat/completions", data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read().decode())
            text = data["choices"][0]["message"]["content"].strip()
            u = data.get("usage") or {}
            return Completion(text or draft, int(u.get("prompt_tokens") or estimate_tokens(prompt)), int(u.get("completion_tokens") or estimate_tokens(text)), True, self.model)
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError) as e:
            # Never fail a payout explanation because a model is down: fall back to the draft.
            return Completion(draft + f"  [LLM unavailable, deterministic text used: {type(e).__name__}]", estimate_tokens(prompt), estimate_tokens(draft), False, self.model)


def make_reasoner(s: Settings):
    if s.llm_provider == "openai":
        if not (s.llm_base_url and s.llm_model):
            raise ValueError("LLM_PROVIDER=openai needs LLM_BASE_URL and LLM_MODEL (LLM_API_KEY if the endpoint wants one).")
        return OpenAIReasoner(s.llm_base_url, s.llm_api_key, s.llm_model)
    return TemplateReasoner()
