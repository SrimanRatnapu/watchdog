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
    assert s["positives_parked_on_watchlist"]["rule"]["count"] == 1 and s["negatives_filed"]["concord"]["count"] == 0
    assert s["concord_runs"] == 1 and s["concord_actions"] == {"REVIEW": 1} and s["worst_off_mean"] == 0.7


async def test_without_yes_it_makes_no_calls(capsys):
    assert await ev.main([]) == 1
    assert "No calls were made" in capsys.readouterr().out
