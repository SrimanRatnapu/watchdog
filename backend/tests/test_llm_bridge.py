"""Bridge mode (deadlang/llm_bridge.py): model calls become files to answer, answers land in the response cache, and the
same calls later replay with no API key and no bridge."""
import asyncio
import json
from pathlib import Path

import anthropic
import pytest
from PIL import Image

from deadlang import config, llm, llm_cache
from deadlang.agntcy import transport

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_BRIDGE_DIR", str(tmp_path / "bridge"))
    monkeypatch.setattr(config, "LLM_CACHE", True)
    monkeypatch.setattr(config, "LLM_CACHE_REPLAY_TIMING", False)
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "_client_is_fake", False)
    return tmp_path / "bridge"


async def answer_next(root: Path, out: dict) -> dict:
    for _ in range(200):
        pending = sorted((root / "pending").glob("*.json"))
        if pending:
            req = json.loads(pending[0].read_text())
            Path(req["answer_path"]).write_text(json.dumps(out))
            return req
        await asyncio.sleep(0.05)
    raise AssertionError("no pending request")


async def test_a_call_waits_for_its_answer_file_and_is_cached_for_replay_without_a_key(bridge, monkeypatch):
    call = asyncio.create_task(llm.call_json(model="claude-sonnet-5-5", system="You are Counsel.", user="Listing L1 text",
                                             schema_name="post_position", schema=SCHEMA, case_id="C-1"))
    req = await answer_next(bridge, {"x": 7})
    assert await call == {"x": 7}
    assert req["model"] == "claude-sonnet-5-5" and req["tool"]["name"] == "post_position"
    assert req["tool"]["input_schema"] == SCHEMA and "Listing L1 text" in json.dumps(req["messages"])
    assert not list((bridge / "pending").glob("*.json")) and list((bridge / "done").glob("*.json"))
    assert llm_cache.for_path(config.LLM_CACHE_FILE).count() == 1

    # Later, with no bridge and no key: the same call is a cache hit and no client is ever made.
    monkeypatch.setattr(config, "LLM_BRIDGE_DIR", "")
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(anthropic, "AsyncAnthropic", lambda *a, **k: (_ for _ in ()).throw(AssertionError("API used")))
    assert await llm.call_json(model="claude-sonnet-5-5", system="You are Counsel.", user="Listing L1 text",
                               schema_name="post_position", schema=SCHEMA, case_id="C-2") == {"x": 7}


async def test_a_bridged_answer_is_stored_with_a_realistic_duration(bridge, monkeypatch):
    monkeypatch.setattr(config, "LLM_BRIDGE_REPLAY_MS", 1234.0)
    call = asyncio.create_task(llm.call_json(model="m", system="s", user="u", schema_name="t", schema=SCHEMA, case_id=None))
    await answer_next(bridge, {"x": 1})
    await call
    k = llm_cache.key(llm._request("m", "s", "u", "t", SCHEMA, 2000, 0.0), 0.0)
    assert llm_cache.for_path(config.LLM_CACHE_FILE).get(k) == ({"x": 1}, 1234.0)


async def test_photos_are_saved_as_files_the_answerer_can_open(bridge, tmp_path):
    img = tmp_path / "p.jpg"
    Image.new("RGB", (8, 8), "white").save(img)
    call = asyncio.create_task(llm.call_vision_json(model="m", system="s", user="look", image_paths=[img],
                                                    schema_name="report_material", schema=SCHEMA, case_id=None))
    req = await answer_next(bridge, {"x": 2})
    await call
    assert len(req["images"]) == 1 and Path(req["images"][0].replace("/pending/", "/done/")).exists()
    assert '"base64"' not in json.dumps(req["messages"])


def test_timeouts_are_off_only_in_bridge_mode(monkeypatch):
    monkeypatch.setattr(config, "LLM_BRIDGE_DIR", "")
    assert transport.timeout_for("x", 45.0) == 45.0
    monkeypatch.setattr(config, "LLM_BRIDGE_DIR", "/tmp/x")
    assert transport.timeout_for("x", 45.0) is None
