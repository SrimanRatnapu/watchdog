"""The scripted demo replays (scripts/record_scripted_demo.py -> fixtures/replays, frontend/public/replays) show ACCORD on
every case and CONCORD where the debate ends in conflict, stay valid for the UI, and are exactly what the recorder makes."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

from deadlang import config, llm
from deadlang.agntcy import discovery as discovery_mod, transport as transport_mod
from deadlang.cognition import accord
from deadlang.schemas import CaseFile, Event, Evidence, StancePost
import deadlang.marketplace.client as market_mod

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "replays"
PUBLIC = ROOT / "frontend" / "public" / "replays"
CONTRACT = Path(__file__).parent / "fixtures" / "accord" / "intent_contract.json"
NAMES = ["d1_network", "d2_tagua", "d3_removed", "d4_ambiguous"]
FORBIDDEN = re.compile(r"\b(court|trial|verdict|jury|judge|prosecutor|guilty)", re.I)


def events(name: str) -> list[dict]:
    return [json.loads(line) for line in (FIXTURES / f"{name}.jsonl").read_text().splitlines() if line.strip()]


def case_file(name: str) -> dict:
    return events(name)[-1]["payload"]["case_file"]


def frontend_event_types() -> set[str]:
    ts = (ROOT / "frontend" / "src" / "lib" / "types.ts").read_text()
    block = re.search(r"EVENT_TYPES: EventType\[\] = \[(.*?)\];", ts, re.S).group(1)
    return set(re.findall(r'"([a-z_.]+)"', block))


@pytest.mark.parametrize("name", NAMES)
def test_every_event_validates_and_the_ui_knows_its_type(name):
    evs = events(name)
    known = frontend_event_types()
    assert [e["seq"] for e in evs] == list(range(len(evs)))
    assert evs[0]["type"] == "case.started" and evs[-1]["type"] == "case.ended"
    for e in evs:
        Event.model_validate(e)
        assert e["type"] in known, e["type"]
        if e["type"] == "stance.posted":
            StancePost.model_validate(e["payload"]["post"])
        elif e["type"] == "evidence.added":
            Evidence.model_validate(e["payload"]["evidence"])
    CaseFile.model_validate(evs[-1]["payload"]["case_file"])


@pytest.mark.parametrize("name", NAMES)
def test_every_case_carries_the_accord_contract(name):
    c = accord.load_contract(CONTRACT)
    cf = case_file(name)
    assert cf["intent_contract_id"] == c.contract_id and not cf["intent_stale"]
    assert cf["intent_gaps"] == [g.item for g in c.gaps]
    if cf["outcome"] != "DISMISS":                                    # a dismissed case has no tip to draft
        assert f"ACCORD contract {c.short_id}" in cf["tip_draft"]


@pytest.mark.parametrize("name,outcome", [("d1_network", "FILE"), ("d2_tagua", "DISMISS"), ("d3_removed", "FILE")])
def test_unanimous_cases_keep_the_rule_and_run_no_concord(name, outcome):
    cf = case_file(name)
    assert (cf["outcome"], cf["stop_reason"], cf.get("disposition")) == (outcome, "unanimous", None)
    assert not any(e["type"].startswith("concord.") for e in events(name))


def test_the_ambiguous_case_is_decided_by_concord_after_a_repair_round():
    evs = events("d4_ambiguous")
    kinds = [e["type"] for e in evs]
    assert kinds.index("concord.started") < kinds.index("concord.round") < kinds.index("concord.result") < kinds.index(
        "case.ended")
    finals = {p["agent"]: p["stance"] for p in case_file("d4_ambiguous")["final_positions"]}
    assert finals == {"undercover": "file", "counsel": "dismiss", "case_officer": "need_more"}     # a real conflict
    rounds = [e["payload"] for e in evs if e["type"] == "concord.round"]
    seeds = {c["from"]: c["candidate"].split(":")[0] for c in rounds[0]["candidates"]}
    assert seeds == {"undercover": "FILE", "counsel": "DISMISS", "case_officer": "WATCHLIST"}
    assert rounds[0]["worst_off"] < 0.6 and rounds[-1]["round"] == 1          # no seed clears the floor: one repair
    d = case_file("d4_ambiguous")["disposition"]
    assert d["outcome"] == "SUCCESS" and d["winner"]["action"] == "REVIEW" and d["rounds"] == 1
    assert d["case_outcome"] == "CONTESTED" == case_file("d4_ambiguous")["outcome"]
    assert min(d["satisfaction"].values()) >= d["floor"] == 0.6 and set(d["satisfaction"]) == set(finals)
    assert "base" in d["winner"]["candidate"]                                 # the request that settles the material


@pytest.mark.parametrize("name", NAMES)
def test_concord_candidates_cite_only_evidence_on_that_board(name):
    board = {ev["id"] for ev in case_file(name)["evidence"]}
    for e in events(name):
        if e["type"] == "concord.round":
            for c in e["payload"]["candidates"]:
                cited = set(re.findall(r"\bE\d+\b", c["candidate"]))
                assert cited and cited <= board, (c["id"], cited - board)


@pytest.mark.parametrize("name", NAMES)
def test_no_courtroom_words(name):
    assert not FORBIDDEN.search((FIXTURES / f"{name}.jsonl").read_text())


def test_public_copies_index_and_provenance():
    for name in NAMES:
        assert (PUBLIC / f"{name}.jsonl").read_bytes() == (FIXTURES / f"{name}.jsonl").read_bytes()
    assert json.loads((PUBLIC / "index.json").read_text()) == NAMES               # the UI reads a plain list
    for folder in (FIXTURES, PUBLIC):
        meta = json.loads((folder / "provenance.json").read_text())
        c = meta["intent_contract"]
        assert c["id"] == accord.load_contract(CONTRACT).contract_id and c["origin"] == "scripted"
        assert "SCRIPTED model" in c["built_with"] and meta["replays"] == NAMES


@pytest.fixture
def recorder(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(discovery_mod, "_discovery", None, raising=False)
    monkeypatch.setattr(transport_mod, "_transport", None)
    monkeypatch.setattr(market_mod, "_client", None, raising=False)
    spec = importlib.util.spec_from_file_location("record_scripted_demo", ROOT / "scripts" / "record_scripted_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    llm.set_client_for_tests(None)


async def test_the_recorder_reproduces_the_checked_in_replays(recorder, tmp_path):
    """No model calls; the same files byte for byte. If this fails after a change to the stack, re-run
    `uv run --project backend python scripts/record_scripted_demo.py` and review the diff."""
    await recorder.main(["--fixtures-dir", str(tmp_path / "f"), "--public-dir", str(tmp_path / "p")])
    for name in NAMES:
        assert (tmp_path / "f" / f"{name}.jsonl").read_text() == (FIXTURES / f"{name}.jsonl").read_text(), name
    for meta in ("index.json", "provenance.json"):
        assert (tmp_path / "p" / meta).read_text() == (PUBLIC / meta).read_text()
