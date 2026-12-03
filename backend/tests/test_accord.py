"""ACCORD Intent Contract: the vendored script driven end to end with a scripted model (no API calls)."""
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from deadlang import config, llm
from deadlang.cognition import accord
from deadlang.deliberation.agents import build_user_message
from deadlang.schemas import DeliberationTurn, Evidence
from tests.accord_fakes import FIXTURE, UNITS, FakeAccordModel

MODEL = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def team_model(monkeypatch):
    monkeypatch.setattr(config, "MODEL_STRONG", MODEL)


async def build(fake=None):
    return await accord.build_contract(model=MODEL, call_json=fake or FakeAccordModel())


@pytest.fixture(scope="module")
def fixture_contract():
    return accord.load_contract(FIXTURE)


def term(contract, name):
    return next(t for t in contract.glossary if t.term == name)


# ---------------- the pipeline ----------------

async def test_pipeline_reaches_lock_through_llm_call_json(monkeypatch):
    fake = FakeAccordModel()
    monkeypatch.setattr(llm, "call_json", fake)
    c = await accord.build_contract(model=MODEL)
    assert c.locked["status"] == "INTENT-LOCKED"
    assert c.participants == ["undercover", "counsel", "case_officer"]
    # FRAME x2, GROUND, CLARIFY, VERIFY for three deliberators; CONVENE and the specialists need no model.
    assert len(fake.calls) == 15
    assert {k["schema_name"] for k in fake.calls} == {"accord_frame", "accord_ground", "accord_clarify",
                                                      "accord_verify"}
    first = fake.calls[0]
    assert first["system"].startswith("You are") and "ACCORD step, not a case review" in first["system"]
    assert first["model"] == MODEL and "<accord-delivery" in first["user"]


async def test_contract_has_split_ivory_verifiers_and_the_antique_gap():
    c = await build()
    ivory = term(c, "ivory")
    assert ivory.status == "split" and len(ivory.senses) == 3
    assert any("tagua" in s.definition for s in ivory.senses)
    assert term(c, "bone").status == "agreed"
    assert term(c, "price_ratio").status == "agreed"          # settled by CLARIFY
    verifiers = {k.clause: k.verifier for k in c.objective.criteria}
    assert verifiers == {
        "material is elephant ivory": "material_exam",
        "price is inconsistent with the stated material": "price_check",
        "sale is illegal where it happens": "legal_lookup",
        "seller is linked to other suspicious sellers": "linked_sellers",
        "item qualifies for an antique exemption": "counsel",
    }
    assert [g.item for g in c.gaps if g.kind == "knowledge"] == ["documented age or provenance of the item"]
    assert "uncovered_atom: documented age or provenance of the item" in c.flags
    roster = {r["identity"] for r in c.roster}
    assert {"material_exam", "price_check", "legal_lookup", "linked_sellers", "undercover"} <= roster
    assert c.source.commit == accord.SOURCE_COMMIT and c.source.model == MODEL


async def test_contract_id_is_stable_for_the_same_input():
    a, b = await build(), await build()
    assert a.contract_id == b.contract_id == accord.compute_contract_id(a)
    assert len(a.contract_id) == 64 and a.short_id == a.contract_id[:12]


async def test_a_second_clarify_round_is_not_needed_to_lock():
    """CLARIFY answers that stay near-threshold would stall the script; the term stays split and we go on."""
    still_close = {a: {t: UNITS[a][t] for t in ("antique", "price_ratio", "file")} for a in UNITS}
    c = await build(FakeAccordModel(clarify=still_close))
    assert c.locked["status"] == "INTENT-LOCKED"
    assert term(c, "price_ratio").status == "split"
    assert any(f.startswith("clarify_round_limit") for f in c.flags)


# ---------------- refusals ----------------

def corrupt_counsel_frame(times):
    def override(agent, kind, attempt, answer):
        if agent == "counsel" and kind == "frame" and attempt <= times:
            return {"delivery": answer["delivery"], "summary": "Counsel protects honest sellers."}
        return answer
    return override


async def test_a_refused_reply_gets_one_repair_with_the_script_error():
    fake = FakeAccordModel(override=corrupt_counsel_frame(1))
    c = await build(fake)
    assert c.locked["status"] == "INTENT-LOCKED"
    repairs = [k for k in fake.calls if "# Your last reply was refused" in k["user"]]
    assert len(repairs) == 1
    assert "Your agent id: counsel" in repairs[0]["user"] and "carries no `atoms` list" in repairs[0]["user"]


async def test_a_wrong_delivery_check_is_repaired():
    def override(agent, kind, attempt, answer):
        if agent == "undercover" and kind == "ground" and attempt == 1:
            return {**answer, "delivery": answer["delivery"].replace('check="', 'check="0')}
        return answer
    fake = FakeAccordModel(override=override)
    await build(fake)
    repair = next(k for k in fake.calls if "# Your last reply was refused" in k["user"])
    assert "does not match its check" in repair["user"]


async def test_a_second_refusal_fails_clearly():
    with pytest.raises(accord.AccordBuildError, match=r"refused counsel's FRAME reply twice.*atoms"):
        await build(FakeAccordModel(override=corrupt_counsel_frame(2)))


# ---------------- staleness, loading ----------------

def test_fixture_loads_and_carries_its_own_id(fixture_contract):
    c = fixture_contract
    assert c is not None and accord.compute_contract_id(c) == c.contract_id
    assert c.locked["status"] == "INTENT-LOCKED" and term(c, "ivory").status == "split"


def test_load_missing_returns_none_and_edited_file_is_refused(tmp_path):
    assert accord.load_contract(tmp_path / "nope.json") is None
    data = json.loads(FIXTURE.read_text())
    data["gaps"] = []
    edited = tmp_path / "ic.json"
    edited.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="contract_id does not match"):
        accord.load_contract(edited)


async def test_is_stale_flips_when_a_prompt_or_the_model_changes(tmp_path, monkeypatch):
    prompts = tmp_path / "prompts"
    shutil.copytree(accord.PROMPTS, prompts)
    monkeypatch.setattr(accord, "PROMPTS", prompts)
    c = await build()
    assert not accord.is_stale(c)
    (prompts / "counsel.md").write_text((prompts / "counsel.md").read_text() + "\nOne more rule.")
    assert accord.is_stale(c)
    shutil.copy(Path(__file__).parents[1] / "deadlang/deliberation/prompts/counsel.md", prompts / "counsel.md")
    assert not accord.is_stale(c)
    monkeypatch.setattr(config, "MODEL_STRONG", "claude-opus-5-5")
    assert accord.is_stale(c)


def test_shared_rules_are_part_of_the_inputs(tmp_path, monkeypatch):
    before = accord.inputs_hash()
    prompts = tmp_path / "prompts"
    shutil.copytree(accord.PROMPTS, prompts)
    (prompts / "shared_rules.md").write_text("changed")
    monkeypatch.setattr(accord, "PROMPTS", prompts)
    assert accord.inputs_hash() != before


# ---------------- the brief ----------------

def test_brief_is_short_and_carries_senses_verifiers_and_gaps(fixture_contract):
    b = accord.contract_brief(fixture_contract)
    assert len(b) <= accord.BRIEF_LIMIT
    assert accord.brief_id(b) == fixture_contract.short_id
    assert "ivory [split]" in b and "counsel: a colour name" in b
    assert "material is elephant ivory -> material_exam" in b
    assert "item qualifies for an antique exemption -> counsel" in b
    assert "documented age or provenance of the item" in b


def test_brief_stays_bounded_with_long_definitions(fixture_contract):
    long = fixture_contract.model_copy(deep=True)
    for t in long.glossary:
        for s in t.senses:
            s.definition = "a very long working definition " * 20
    b = accord.contract_brief(long)
    assert len(b) <= accord.BRIEF_LIMIT and "-> material_exam" in b


# ---------------- the agent prompt ----------------

E0 = Evidence(id="E0", case_id="C-1", capability="listing_snapshot", summary="Listing L1 for $1,450.",
              data={"title": "Old bone netsuke", "description": "From a family collection", "price_usd": 1450.0},
              produced_by="code", specialist_name="intake", requested_by="intake")


def turn(**kw):
    return DeliberationTurn(case_id="C-1", round=1, max_rounds=4, evidence=[E0], transcript=[], **kw)


def test_agent_message_has_the_intent_section_only_when_a_brief_is_set(fixture_contract):
    assert "# Shared intent" not in build_user_message(turn())
    brief = accord.contract_brief(fixture_contract)
    u = build_user_message(turn(intent_brief=brief))
    header = f"# Shared intent (ACCORD Intent Contract {fixture_contract.short_id})"
    assert header in u and brief in u
    assert u.index(header) < u.index("# Listing under review")


# ---------------- the build script ----------------

def load_build_script():
    path = Path(__file__).resolve().parents[2] / "scripts" / "build_intent_contract.py"
    spec = importlib.util.spec_from_file_location("build_intent_contract", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_build_script_refuses_without_yes(tmp_path):
    script, fake, lines = load_build_script(), FakeAccordModel(), []
    rc = await script.main(["--out", str(tmp_path / "ic.json")], call_json=fake, out=lines.append)
    text = "\n".join(lines)
    assert rc == 1 and "Estimated cost" in text and "--yes" in text
    assert fake.calls == [] and not (tmp_path / "ic.json").exists()


async def test_build_script_writes_the_contract_with_yes(tmp_path):
    script, fake, lines = load_build_script(), FakeAccordModel(), []
    out = tmp_path / "ic.json"
    rc = await script.main(["--out", str(out), "--yes", "--model", MODEL], call_json=fake, out=lines.append)
    assert rc == 0 and len(fake.calls) == 15
    c = accord.load_contract(out)
    assert c is not None and not accord.is_stale(c)
    rc = await script.main(["--out", str(out), "--model", MODEL], call_json=fake, out=lines.append)
    assert rc == 0 and "is current" in lines[-1] and len(fake.calls) == 15
