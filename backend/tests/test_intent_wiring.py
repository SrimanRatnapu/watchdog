"""ACCORD in the review: the Facilitator loads the Intent Contract, gives its brief to every agent turn and to CONCORD, and
records the contract on the case file. A stale or damaged contract is never used as if it were current."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from deadlang import config
from deadlang.api.events import EventBus
from deadlang.api.server import create_app
from deadlang.cognition import accord
from deadlang.deliberation.facilitator import Facilitator, load_intent
from tests.fakes import FakeDiscovery, FakeMarket, FakeTransport, post
from tests.test_concord import Model, Transport, conflict_posts

FIXTURE = Path(__file__).parent / "fixtures" / "accord" / "intent_contract.json"


def contract():
    return accord.load_contract(FIXTURE)


def stale(c):
    return c.model_copy(update={"inputs_hash": "0" * 64})


def test_fixture_contract_is_current_and_has_a_gap():
    c = contract()
    assert c is not None and not accord.is_stale(c) and c.gaps


async def test_every_turn_carries_the_brief_and_the_case_file_records_the_contract(monkeypatch):
    c = contract()
    t = Transport(posts={(a, 1): post(a, 1, "dismiss", 0.9) for a in ("undercover", "counsel", "case_officer")})
    fac = Facilitator(FakeMarket(), t, FakeDiscovery(), EventBus(runs_dir=None), intent=c)
    cf = await fac.run_case("C-1", "L0101")
    assert t.turns and all(turn.intent_brief == accord.contract_brief(c) for _, turn in t.turns)
    assert cf.intent_contract_id == c.contract_id and not cf.intent_stale
    assert cf.intent_gaps == [g.item for g in c.gaps]


async def test_the_tip_names_the_contract_and_what_no_agent_can_verify(monkeypatch):
    monkeypatch.setattr(config, "DISPOSITION", "concord")
    c = contract()
    model = Model()
    fac = Facilitator(FakeMarket(), Transport(posts=conflict_posts()), FakeDiscovery(), EventBus(runs_dir=None),
                      concord_call=model, intent=c)
    cf = await fac.run_case("C-1", "L0101")
    assert cf.outcome == "CONTESTED" and f"ACCORD contract {c.contract_id[:12]}" in cf.tip_draft
    assert "no agent can verify it" in cf.tip_draft
    # CONCORD gets the same shared intent: ACCORD's output is CONCORD's precondition
    assert model.calls and all("Shared intent (ACCORD Intent Contract)" in k["user"] for k in model.calls)


async def test_a_stale_contract_is_not_given_to_the_agents_and_the_case_says_so():
    c = stale(contract())
    t = Transport(posts={(a, 1): post(a, 1, "dismiss", 0.9) for a in ("undercover", "counsel", "case_officer")})
    fac = Facilitator(FakeMarket(), t, FakeDiscovery(), EventBus(runs_dir=None), intent=c)
    cf = await fac.run_case("C-1", "L0101")
    assert all(turn.intent_brief is None for _, turn in t.turns)
    assert cf.intent_stale and cf.intent_contract_id == c.contract_id and "stale" in fac.intent_problem


def test_auto_loads_the_configured_file_and_respects_the_switch(tmp_path, monkeypatch):
    path = tmp_path / "intent_contract.json"
    path.write_text(FIXTURE.read_text())
    monkeypatch.setattr(config, "INTENT_CONTRACT", path)
    monkeypatch.setattr(config, "ACCORD", True)
    got, brief, is_stale, problem = load_intent("auto")
    assert got.contract_id == contract().contract_id and brief and not is_stale and problem is None
    monkeypatch.setattr(config, "ACCORD", False)
    assert load_intent("auto") == (None, None, False, None)
    monkeypatch.setattr(config, "ACCORD", True)
    monkeypatch.setattr(config, "INTENT_CONTRACT", tmp_path / "missing.json")
    assert load_intent("auto") == (None, None, False, None)


def test_a_hand_edited_contract_is_refused_and_reported(tmp_path, monkeypatch):
    data = json.loads(FIXTURE.read_text())
    data["gaps"] = []                                      # someone deletes the gap without rebuilding
    path = tmp_path / "intent_contract.json"
    path.write_text(json.dumps(data))
    monkeypatch.setattr(config, "INTENT_CONTRACT", path)
    monkeypatch.setattr(config, "ACCORD", True)
    got, brief, _, problem = load_intent("auto")
    assert got is None and brief is None and "does not match" in problem


def test_health_reports_the_contract_and_a_stale_one_as_a_problem(tmp_path, monkeypatch):
    path = tmp_path / "intent_contract.json"
    path.write_text(stale(contract()).model_dump_json())
    data = json.loads(path.read_text())
    data["contract_id"] = accord.compute_contract_id(data)  # a consistent file, just built for other prompts
    path.write_text(json.dumps(data))
    monkeypatch.setattr(config, "INTENT_CONTRACT", path)
    monkeypatch.setattr(config, "ACCORD", True)
    app = create_app(FakeMarket(), FakeTransport(), FakeDiscovery(), EventBus(runs_dir=tmp_path / "runs"),
                     data_dir=tmp_path, replays_dir=tmp_path, results_dir=tmp_path)
    with TestClient(app) as client:
        h = client.get("/api/health").json()
    assert h["intent_contract"]["stale"] is True and any("stale" in p for p in h["problems"])
