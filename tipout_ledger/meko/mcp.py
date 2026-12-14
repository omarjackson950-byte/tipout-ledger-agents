"""Real Meko over MCP (streamable HTTP, JSON-RPC 2.0). Standard library only.

Works against Meko Cloud (https://mcp.mekodata.ai/mcp, Bearer mko_tkn_ API key from
Settings > API Keys) and against open-source Meko running locally
(http://127.0.0.1:7777/mcp, token from the "meko token" command).

Tool names and arguments follow https://docs.mekodata.ai/reference/mcp-server/ .
Local Meko was verified end to end (see tests/test_live_meko.py). Cloud-only paths
(track_token_usage, knowledgebase_upload_document, selflearning_*) are written to
the docs and are skipped gracefully when a server does not offer them.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Optional

from .base import ContextLayer, Hit, MekoError, MekoQuotaError, SearchResult

CLOUD_URL = "https://mcp.mekodata.ai/mcp"
LOCAL_URL = "http://127.0.0.1:7777/mcp"
UA = "tipout-ledger-agents/0.1 (+contextcon)"
CASE_OWNER = "ledger-cases"  # registry identity that owns every case-file conversation


def local_token() -> str:
    """Token for a local Meko: MEKO_LOCAL_TOKEN or the output of "meko token"."""
    tok = os.environ.get("MEKO_LOCAL_TOKEN", "")
    if tok:
        return tok
    exe = shutil.which("meko") or os.path.expanduser("~/.local/bin/meko")
    if not os.path.exists(exe):
        raise MekoError("No local Meko found (install: curl -fsSL https://mekodata.ai/install.sh | sh).")
    out = subprocess.run([exe, "token"], capture_output=True, text=True, timeout=20)
    if out.returncode != 0 or not out.stdout.strip():
        raise MekoError("Could not read the local Meko token (is Meko running? try: meko start).")
    return out.stdout.strip().splitlines()[-1].strip()


def local_available(url: str = LOCAL_URL) -> bool:
    try:
        base = url.rsplit("/mcp", 1)[0]
        with urllib.request.urlopen(urllib.request.Request(base + "/", headers={"User-Agent": UA}), timeout=1.5):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


_USAGE_CLIENTS: list = []


def _register_usage_log(client) -> None:
    """If MEKO_USAGE_LOG is set, append this process's per-tool call counts to that file at exit
    (a local ledger so Cloud free-plan usage can be budgeted; it holds no keys or content)."""
    path = os.environ.get("MEKO_USAGE_LOG")
    if not path:
        return
    import atexit

    _USAGE_CLIENTS.append(client)
    if len(_USAGE_CLIENTS) == 1:
        def _dump() -> None:
            tot: dict[str, int] = {}
            for c in _USAGE_CLIENTS:
                for k, v in getattr(c, "tool_calls", {}).items():
                    tot[k] = tot.get(k, 0) + v
            try:
                with open(path, "a") as fh:
                    fh.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "url": client.url.split("//")[-1].split("/")[0], "argv": " ".join(sys.argv[1:4]), "calls": tot}) + "\n")
            except OSError:
                pass
        atexit.register(_dump)


class McpClient:
    def __init__(self, url: str, token: str, timeout: float = 90.0) -> None:
        self.url, self.token, self.timeout = url, token, timeout
        self.session: Optional[str] = None
        self._id = 0
        self.tools: set[str] = set()

    def _post(self, body: dict, retries: int = 3) -> Optional[dict]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + self.token,
            "User-Agent": UA,
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        data = json.dumps(body).encode()
        last: Exception | None = None
        for attempt in range(retries):
            try:
                req = urllib.request.Request(self.url, data=data, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    sid = r.headers.get("Mcp-Session-Id")
                    if sid:
                        self.session = sid
                    text = r.read().decode()
                    ctype = r.headers.get("Content-Type", "")
                if "id" not in body or not text.strip():
                    return None
                if "event-stream" in ctype:
                    for line in text.splitlines():
                        if line.startswith("data:"):
                            return json.loads(line[5:].strip())
                    return None
                return json.loads(text)
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                if e.code in (401, 403):
                    raise MekoError(f"Meko rejected the credentials (HTTP {e.code}). Check MEKO_API_KEY / local token. {detail}") from e
                if e.code == 404 and self.session and attempt < retries - 1:
                    self.session = None
                    self.initialize()
                    headers.pop("Mcp-Session-Id", None)
                    continue
                if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                    time.sleep(1.5 * (attempt + 1))
                    last = e
                    continue
                raise MekoError(f"Meko HTTP {e.code}: {detail}") from e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = e
                time.sleep(1.0 * (attempt + 1))
        raise MekoError(f"Could not reach Meko at {self.url}: {last}")

    def initialize(self) -> None:
        if not hasattr(self, "tool_calls"):
            self.tool_calls: dict[str, int] = {}
            _register_usage_log(self)
        self.session = None
        self._id += 1
        r = self._post({"jsonrpc": "2.0", "id": self._id, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "tipout-ledger-agents", "version": "0.1.0"}}})
        if r and "error" in r:
            raise MekoError(f"initialize failed: {r['error']}")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._id += 1
        tl = self._post({"jsonrpc": "2.0", "id": self._id, "method": "tools/list", "params": {}})
        self.tools = {t["name"] for t in (tl or {}).get("result", {}).get("tools", [])}

    def call(self, name: str, args: dict, _retry: int = 0) -> Any:
        if not self.session:
            self.initialize()
        if _retry == 0:
            self.tool_calls[name] = self.tool_calls.get(name, 0) + 1
        self._id += 1
        r = self._post({"jsonrpc": "2.0", "id": self._id, "method": "tools/call", "params": {"name": name, "arguments": args}})
        if not r:
            raise MekoError(f"{name}: empty response")
        if "error" in r:
            raise MekoError(f"{name}: {r['error'].get('message', r['error'])}")
        res = r.get("result", {})
        text = ""
        for c in res.get("content", []):
            if c.get("type") == "text":
                text += c.get("text", "")
        try:
            payload = json.loads(text) if text else res.get("structuredContent")
        except json.JSONDecodeError:
            payload = text
        if (res.get("isError") or (isinstance(payload, dict) and payload.get("error"))) and isinstance(payload, dict) and payload.get("retryable") and _retry < 3:
            time.sleep(2.0 * (_retry + 1))  # Meko flagged it as transient (e.g. a dropped upstream connection)
            return self.call(name, args, _retry + 1)
        if res.get("isError") or (isinstance(payload, dict) and payload.get("error")):
            err = payload if isinstance(payload, dict) else {"error": text}
            if "free_tier_limit" in json.dumps(err):
                raise MekoQuotaError(f"{name}: Meko free-tier limit reached: {err}")
            raise MekoError(f"{name}: {err}")
        return payload


class McpContextLayer(ContextLayer):
    def __init__(self, url: str, token: str, datapack: str, kind: str, max_searches: int = 600) -> None:
        super().__init__()
        self.kind = kind
        self.label = "Meko Cloud (cloud.mekodata.ai)" if kind == "cloud" else "Meko local (open source, 127.0.0.1)"
        self.client = McpClient(url, token)
        self.datapack_name = datapack
        self.max_searches = max_searches
        self._conv: dict[str, str] = {}
        self.datapack_id = ""
        self._boot = ""
        self.last_error = ""
        self.sync_writes = True  # wait until each case-file message is readable (Cloud takes ~5 s)
        self._unsynced: dict[str, str] = {}
        self.client.initialize()
        self._resolve_datapack()

    # -- helpers
    def conv(self, agent_id: str) -> str:
        """One stored conversation per agent, tied to the datapack (this is the agent's trace thread)."""
        if agent_id not in self._conv:
            r = self.client.call("conversation_create", {"agent_id": agent_id, "title": f"{agent_id} (tipout-ledger)", "session_id": f"tipout-{agent_id}-{uuid.uuid4().hex[:8]}", "datapack_id": self.datapack_id or None} if self.datapack_id else {"agent_id": agent_id, "title": f"{agent_id} (bootstrap)", "session_id": f"tipout-{agent_id}-{uuid.uuid4().hex[:8]}"})
            self._conv[agent_id] = r["id"]
        return self._conv[agent_id]

    def _resolve_datapack(self) -> None:
        boot = self.conv("orchestrator")
        r = self.client.call("datapack_list", {"conversation_id": boot, "query": self.datapack_name})
        items = r if isinstance(r, list) else (r.get("datapacks") or r.get("items") or []) if isinstance(r, dict) else []
        for it in items:
            if it.get("datapack_name") == self.datapack_name or it.get("name") == self.datapack_name:
                self.datapack_id = it.get("datapack_id") or it.get("id")
                break
        if not self.datapack_id:
            c = self.client.call("datapack_create", {"conversation_id": boot, "name": self.datapack_name})
            self.datapack_id = c.get("datapack_id") or c.get("id")
        self._conv.clear()  # re-create conversations bound to the datapack

    def _args(self, agent_id: str, **kw: Any) -> dict:
        return {"conversation_id": self.conv(agent_id), "agent_id": agent_id, "datapack_id": self.datapack_id, **kw}

    # -- ContextLayer
    def write_case(self, agent_id: str, case: str, task_input: str, output: str, reasoning: str, plan: list[str]) -> None:
        self.calls["turn"] += 1
        r = self.client.call("conversation_add_message", {
            "conversation_id": self.case_conv(case), "agent_id": CASE_OWNER, "datapack_id": self.datapack_id,
            "input": f"[{agent_id}] {task_input}"[:4000], "output": output[:8000], "reasoning": reasoning[:4000], "plan": plan,
            "metadata": json.dumps({"agent": agent_id, "case": case})})
        # Meko answers "accepted" and stores the message asynchronously. Wait until it is readable so the
        # next agent that opens this case file sees it (read-your-writes), bounded at ~5 seconds.
        mid = r.get("message_id") if isinstance(r, dict) else None
        if mid and not self.sync_writes:
            self._unsynced[mid] = case  # bulk import: settle() waits once at the end
        elif mid:
            for _ in range(100 if self.kind == "local" else 40):
                g = self.client.call("conversation_get", {"conversation_id": self.case_conv(case), "agent_id": CASE_OWNER, "datapack_id": self.datapack_id, "include_messages": True, "limit": 200})
                if any(m.get("message_id") == mid for m in (g.get("messages", []) if isinstance(g, dict) else [])):
                    break
                time.sleep(0.05 if self.kind == "local" else 0.8)

    def settle(self, timeout: float = 60.0) -> int:
        """After a bulk import with sync_writes off: wait until every pending case-file message is readable."""
        t0 = time.time()
        while self._unsynced and time.time() - t0 < timeout:
            for case in sorted(set(self._unsynced.values())):
                g = self.client.call("conversation_get", {"conversation_id": self.case_conv(case), "agent_id": CASE_OWNER, "datapack_id": self.datapack_id, "include_messages": True, "limit": 200})
                seen = {m.get("message_id") for m in (g.get("messages", []) if isinstance(g, dict) else [])}
                for mid in [k for k, v in self._unsynced.items() if v == case and k in seen]:
                    del self._unsynced[mid]
            if self._unsynced:
                time.sleep(1.0)
        return len(self._unsynced)

    def open_case(self, case: str) -> list[tuple[str, str]]:
        """Exact fetch of a case file by id (conversation_get): no similarity cutoff, no ranking, ~ms."""
        self.calls["case_open"] += 1
        t0 = time.perf_counter()
        g = self.client.call("conversation_get", {"conversation_id": self.case_conv(case), "agent_id": CASE_OWNER, "datapack_id": self.datapack_id, "include_messages": True, "limit": 200})
        out: list[tuple[str, str]] = []
        for m in (g.get("messages", []) if isinstance(g, dict) else []):
            md = m.get("metadata") or {}
            if isinstance(md, str):  # Cloud takes and returns metadata as a JSON string
                try:
                    md = json.loads(md)
                except json.JSONDecodeError:
                    md = {}
            who = md.get("agent", "?")
            for ln in str(m.get("output", "")).split("\n"):
                if ln.strip():
                    out.append((who, ln))
        self._emit(type="open_case", case=case, lines=len(out), ms=round((time.perf_counter() - t0) * 1000, 1))
        return out

    def case_conv(self, case: str) -> str:
        """One Meko conversation (= run) per case file, opened under a shared registry identity so every
        agent resolves the same id. Any agent can then write into it under its own agent_id."""
        key = "case:" + case
        if key not in self._conv:
            r = self.client.call("conversation_create", {"agent_id": CASE_OWNER, "title": f"Case file {case}", "session_id": f"case-{case}", "datapack_id": self.datapack_id})
            self._conv[key] = r["id"]
        return self._conv[key]

    def add_memory(self, agent_id: str, text: str) -> str:
        self.calls["memory_add"] += 1
        r = self.client.call("memory_add", self._args(agent_id, text=text))
        results = r.get("results", []) if isinstance(r, dict) else []
        if not results:
            return ""
        return results[0].get("id", "")

    def search(self, agent_id: str, query: str, source: str = "memory", limit: int = 5) -> SearchResult:
        self._count_search()
        t0 = time.perf_counter()
        args = self._args(agent_id, query=query, limit=limit)
        if source in ("memory", "knowledge_base"):
            args["force_source"] = source
        if self.kind == "cloud" and source == "knowledge_base":
            # On Cloud, context_search drops promoted one-line policies below its distance cutoff, while the
            # dedicated KB search returns them reranked (score ~1.0). Use it for exact policy/ruling lookup.
            kr = self.client.call("knowledgebase_search", {"conversation_id": self.conv(agent_id), "agent_id": agent_id, "datapack_id": self.datapack_id, "query": query, "limit": limit})
            r = {"results": {"knowledge_base": (kr.get("results", []) if isinstance(kr, dict) else [])}}
        else:
            r = self.client.call("context_search", args)
        res = r.get("results", {}) if isinstance(r, dict) else {}
        savings = r.get("token_savings") if isinstance(r, dict) else None
        ms = (time.perf_counter() - t0) * 1000
        hits: list[Hit] = []
        for m in res.get("memory", []) or []:
            hits.append(Hit(m.get("id", ""), m.get("memory", ""), float(m.get("score", 0.0)), "memory", m.get("agent_id", "")))
        for k in res.get("knowledge_base", []) or []:
            score = k.get("rerank_score")
            if score is None:
                score = 1.0 - float(k.get("distance", 1.0))
            meta = k.get("metadata_filters", {}) or {}
            hits.append(Hit(k.get("id", ""), k.get("chunk_text", ""), float(score), "knowledge_base", meta.get("agent_id", "")))
        hits.sort(key=lambda h: -h.score)
        out = SearchResult(query, hits[: limit * (2 if source == "all" else 1)], ms, savings)
        self._emit(type="search", agent=agent_id, query=query, source=source, hits=[h.id for h in out.hits], band=out.band, ms=round(ms, 1))
        return out

    def promote(self, agent_id: str, memory_ids: list[str]) -> None:
        ids = [i for i in memory_ids if i]
        if not ids:
            return
        self.calls["promote"] += 1
        self.client.call("memory_promote", self._args(agent_id, memory_ids=ids))

    def add_document(self, agent_id: str, filename: str, text: str) -> None:
        self.calls["document"] += 1
        data = text.encode()
        if "knowledgebase_upload_file" in self.client.tools and self.kind == "local":
            d = tempfile.mkdtemp(prefix="tipout-kb-")
            path = os.path.join(d, filename)
            with open(path, "wb") as fh:
                fh.write(data)
            r = self.client.call("knowledgebase_upload_file", self._args(agent_id, path=path))
        else:
            h = hashlib.sha256(data).hexdigest()
            r = self.client.call("knowledgebase_upload_document", self._args(agent_id, filename=filename, size=len(data), content_hash=h, content_head_base64=base64.b64encode(data[:3072]).decode()))
            if isinstance(r, dict) and not r.get("already_uploaded"):
                self._send_to_presigned(r, data, filename)
        key = r.get("document_key") if isinstance(r, dict) else None
        for _ in range(40):  # wait for indexing
            if not key or (isinstance(r, dict) and r.get("already_uploaded")):
                return
            st = self.client.call("knowledgebase_document_status", self._args(agent_id, document_key=key))
            state = st.get("state") if isinstance(st, dict) else ""
            if state == "completed":
                return
            if state in ("failed", "abandoned", "oversized"):
                raise MekoError(f"Document {filename} not indexed: {st}")
            time.sleep(1.0)

    def _send_to_presigned(self, r: dict, data: bytes, filename: str) -> None:
        """Cloud upload: POST/PUT the bytes to the URL Meko returned.

        The exact response shape is documented only loosely, so this follows the
        common presigned patterns. UNVERIFIED against Meko Cloud until a key exists.
        """
        url = r.get("upload_url") or r.get("url") or r.get("presigned_url")
        if not url:
            raise MekoError(f"No upload URL in response keys {sorted(r)}")
        headers = dict(r.get("headers") or {})
        fields = r.get("fields")
        if fields:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in fields.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n\r\n'.encode() + data + f"\r\n--{boundary}--\r\n".encode())
            body, headers["Content-Type"] = b"".join(parts), f"multipart/form-data; boundary={boundary}"
            method = "POST"
        else:
            body, method = data, (r.get("method") or "PUT")
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        urllib.request.urlopen(req, timeout=60).read()

    def put_artifact(self, agent_id: str, filename: str, data: bytes, content_type: str) -> str:
        self.calls["artifact"] += 1
        r = self.client.call("artifact_put", self._args(agent_id, filename=filename, content_base64=base64.b64encode(data).decode(), content_type=content_type))
        return r.get("content_hash", "")

    def get_artifact(self, agent_id: str, content_hash: str) -> bytes:
        r = self.client.call("artifact_get", self._args(agent_id, content_hash=content_hash))
        if isinstance(r, dict):
            b64 = r.get("content_base64") or r.get("content")
            if b64:
                try:
                    return base64.b64decode(b64)
                except Exception:
                    return str(b64).encode()
        return json.dumps(r).encode()

    def record_turn(self, agent_id: str, user_input: str, output: str, reasoning: str, plan: list[str]) -> None:
        self.calls["turn"] += 1
        self.client.call("conversation_add_message", self._args(agent_id, input=user_input[:4000], output=output[:4000], reasoning=reasoning[:4000], plan=plan))

    def list_memories(self, agent_id: str = "") -> list[dict]:
        out, page = [], 1
        while page <= 20:
            r = self.client.call("memory_get_all", self._args(agent_id or "orchestrator", **({"page": page} if page > 1 else {})))
            for m in (r.get("memories", []) if isinstance(r, dict) else []):
                out.append({"id": m["id"], "text": m.get("data", ""), "agent_id": m.get("agent_id", "")})
            if not isinstance(r, dict) or page >= int(r.get("total_pages", 1) or 1):
                break
            page += 1
        return [m for m in out if not agent_id or m["agent_id"] == agent_id]

    def report_tokens(self, agent_id: str, name: str, input_tokens: int, output_tokens: int, model: str) -> None:
        if "track_token_usage" not in self.client.tools:
            return
        try:
            self.client.call("track_token_usage", {"conversation_id": self.conv(agent_id), "datapack_id": self.datapack_id, "name": name, "input_tokens": input_tokens,
                                                   "output_tokens": output_tokens, "total_tokens": input_tokens + output_tokens, "model": model})
        except MekoError as e:
            self.last_error = str(e)

    def selflearning_status(self, agent_id: str = "orchestrator") -> Optional[dict]:
        """Cloud only: how well recent searches matched and the open to-dos."""
        if "selflearning_status" not in self.client.tools:
            return None
        try:
            return self.client.call("selflearning_status", {"conversation_id": self.conv(agent_id), "datapack_id": self.datapack_id})
        except MekoError as e:
            self.last_error = str(e)
            return None

    def selflearning(self, tool: str, **kw: Any) -> Any:
        """Cloud only: selflearning_shortfalls / selflearning_query_log / selflearning_verify."""
        return self.client.call(tool, {"conversation_id": self.conv("orchestrator"), "datapack_id": self.datapack_id, **kw})

    def metrics(self) -> Optional[dict]:
        if "datapack_metrics" not in self.client.tools:
            return None
        try:
            return self.client.call("datapack_metrics", {"conversation_id": self.conv("orchestrator"), "datapack_id": self.datapack_id, "days": 30})
        except MekoError:
            return None

    def reset_private(self, agent_ids: list[str]) -> None:
        """Delete this app's private memories (promoted knowledge is not touched)."""
        for a in agent_ids:
            for _ in range(20):
                r = self.client.call("memory_delete_all", self._args(a))
                if not isinstance(r, dict) or r.get("complete", True):
                    break

    def delete_datapack(self) -> None:
        if self.datapack_id:
            self.client.call("datapack_delete", {"conversation_id": self.conv("orchestrator"), "datapack_id": self.datapack_id})
            self.datapack_id = ""
