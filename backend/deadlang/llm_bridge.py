"""Answer model calls from files instead of the API, to record the response cache when no API key is available.

With DL_LLM_BRIDGE_DIR set, every model call that misses the response cache is written to <dir>/pending/<id>.json and
waits for <dir>/answers/<id>.json. Something outside the app writes the answer: a person, or a Claude Code subagent on the
same model family (scripts/bridge_answerer.md says how). The request file has the model, system prompt, messages (photos
saved next to it as image files), the tool to call and its JSON schema. The answer file is the tool input, as JSON.

Answers go through llm.py's normal response cache, so a later run with no key and no bridge replays them. Because a person
or subagent takes minutes, bridge mode turns off the transport and case timeouts, and the cache stores a fixed, realistic
duration (DL_LLM_BRIDGE_REPLAY_MS) instead of the real wait. Record with DL_DYNAMIC=0 so the order of calls does not
depend on timing, and replay with DL_DYNAMIC=0 too.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

log = logging.getLogger("deadlang.llm_bridge")

POLL_S = 0.5
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


def request_id(req: dict) -> str:
    return hashlib.sha256(json.dumps(req, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _readable(req: dict, rid: str, pending: Path) -> dict:
    """The request as a person reads it: photos written to files and referenced by path, the tool and its schema."""
    images: list[str] = []
    messages = []
    for m in req.get("messages", []):
        content = m["content"]
        if isinstance(content, list):
            parts = []
            for block in content:
                if block.get("type") == "image" and block.get("source", {}).get("type") == "base64":
                    path = pending / f"{rid}_photo{len(images)}.{_EXT.get(block['source'].get('media_type'), 'jpg')}"
                    path.write_bytes(base64.b64decode(block["source"]["data"]))
                    images.append(str(path))
                    parts.append({"type": "image", "path": str(path)})
                else:
                    parts.append(block)
            content = parts
        messages.append({"role": m["role"], "content": content})
    tool = (req.get("tools") or [{}])[0]
    return {"id": rid, "model": req.get("model"), "max_tokens": req.get("max_tokens"), "system": req.get("system"),
            "messages": messages, "images": images, "tool": {"name": tool.get("name"), "input_schema": tool.get("input_schema")},
            "answer_path": str(pending.parent / "answers" / f"{rid}.json")}


class BridgeClient:
    """Stands in for anthropic.AsyncAnthropic: messages.create(**req) waits for an answer file."""

    def __init__(self, root: Path | str, timeout_s: float = 3 * 3600):
        self.root, self.timeout_s = Path(root), timeout_s
        self.messages = self
        for sub in ("pending", "answers", "done"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    async def create(self, **req: Any) -> Any:
        rid = request_id(req)
        pending, answers = self.root / "pending", self.root / "answers"
        answer = answers / f"{rid}.json"
        if not answer.exists():
            (pending / f"{rid}.json").write_text(json.dumps(_readable(req, rid, pending), indent=1, default=str))
            log.info("bridge: waiting for %s (%s, %s)", answer, req.get("model"), (req.get("tools") or [{}])[0].get("name"))
        deadline = time.monotonic() + self.timeout_s
        while not answer.exists():
            if time.monotonic() > deadline:
                raise TimeoutError(f"bridge: no answer for {rid} after {self.timeout_s:.0f}s")
            await asyncio.sleep(POLL_S)
        await asyncio.sleep(0.2)                                   # let a writer finish the file
        out = json.loads(answer.read_text())
        if not isinstance(out, dict):
            raise ValueError(f"bridge: answer {rid} is not a JSON object")
        for f in pending.glob(f"{rid}*"):
            f.rename(self.root / "done" / f.name)
        tool = (req.get("tools") or [{}])[0].get("name")
        return SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", name=tool, input=out)], stop_reason="tool_use", model=req.get("model"),
            usage=SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0))
