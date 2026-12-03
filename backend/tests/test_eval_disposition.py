"""scripts/eval_disposition.py: which cases it picks and how it compares CONCORD with the unanimity rule (no model calls)."""
import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_disposition.py"
_spec = importlib.util.spec_from_file_location("eval_disposition", SCRIPT)
ev = importlib.util.module_from_spec(_spec)
sys.modules["eval_disposition"] = ev
_spec.loader.exec_module(ev)


def test_default_set_is_the_parked_ivory_and_the_high_price_legal_listings():
    ids, truth = ev.default_ids(), ev.labels()
    assert len(ids) == len(set(ids)) == 27
    assert sum(truth[i] for i in ids) == 15 and all(not truth[i] for i in ev.HIGH_PRICE_LEGAL)


def row(lid, outcome, rule, action=None, worst=None):
    return {"listing_id": lid, "outcome": outcome, "rule_outcome": rule, "concord_ran": action is not None,
            "est_cost_usd": 0.2, "concord": ({"outcome": "SUCCESS", "winner": {"action": action}, "worst_off": worst,
                                              "rounds": 1} if action else None)}


def test_summary_compares_both_rules_on_the_same_debates():
    truth = {"P1": True, "P2": True, "N1": False}
    s = ev.summarize([row("P1", "CONTESTED", "WATCHLIST", "REVIEW", 0.7), row("P2", "FILE", "FILE"),
                      row("N1", "DISMISS", "DISMISS")], truth)
    assert s["positives_sent_to_a_human"] == {"concord": {"count": 2, "n": 2}, "rule": {"count": 1, "n": 2}}
    assert s["positives_dismissed"] == {"concord": {"count": 0, "n": 2}, "rule": {"count": 0, "n": 2}}
    assert s["positives_parked_on_watchlist"]["rule"]["count"] == 1 and s["negatives_filed"]["concord"]["count"] == 0
    assert s["concord_runs"] == 1 and s["concord_actions"] == {"REVIEW": 1} and s["worst_off_mean"] == 0.7


async def test_without_yes_it_makes_no_calls(capsys):
    assert await ev.main([]) == 1
    assert "No calls were made" in capsys.readouterr().out


def test_negatives_run_always_by_default_and_positives_on_conflict():
    truth = {"P1": True, "N1": False}
    assert [ev.when_for(i, truth, "always") for i in ("P1", "N1", "X9")] == ["conflict", "always", "conflict"]
    assert ev.when_for("N1", truth, "conflict") == "conflict"
    assert all(ev.when_for(i, ev.labels(), "always") == "always" for i in ev.HIGH_PRICE_LEGAL)


async def test_each_row_records_its_concord_when_and_negatives_get_a_facilitator_with_always(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS
    import deadlang.agntcy.discovery as disc
    import deadlang.agntcy.transport as tr
    import deadlang.deliberation.facilitator as facmod
    import deadlang.marketplace.client as mc

    class Disc:
        async def register_all(self):
            pass

    class Fac:
        def __init__(self, *a, concord_when=None, **kw):
            self.concord_when, self.intent, self.intent_stale = concord_when, object(), False

        async def run_case(self, case_id, lid):
            return NS(outcome="DISMISS", disposition=None, intent_contract_id=None, intent_stale=False, when=self.concord_when)
    monkeypatch.setattr(disc, "get_discovery", lambda: Disc())
    monkeypatch.setattr(tr, "get_transport", lambda: None)
    monkeypatch.setattr(mc, "get_marketplace_client", lambda: None)
    monkeypatch.setattr(facmod, "Facilitator", Fac)
    monkeypatch.setattr(ev, "OUT", tmp_path / "out.json")
    seen = []
    real = ev.run_one

    async def run_one(fac, lid, n, when="conflict"):
        seen.append((lid, fac.concord_when, when))
        return await real(fac, lid, n, when)
    monkeypatch.setattr(ev, "run_one", run_one)
    pos, neg = ev.default_ids()[0], ev.HIGH_PRICE_LEGAL[0]
    assert await ev.main(["--ids", f"{pos},{neg}", "--yes"]) == 0
    assert sorted(seen) == sorted([(pos, "conflict", "conflict"), (neg, "always", "always")])
    import json
    out = json.loads((tmp_path / "out.json").read_text())
    assert {r["listing_id"]: r["concord_when"] for r in out["rows"]} == {pos: "conflict", neg: "always"}
    assert out["settings"]["concord_when_negatives"] == "always"
    assert out["summary"]["rule_outcome_means"] == ev.RULE_OUTCOME_MEANS == (
        "the unanimity rule on the final debate positions, without the closing call")
