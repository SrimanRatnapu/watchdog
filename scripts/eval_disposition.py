"""CONCORD vs the published unanimity rule, on the cases where the decision rule matters. Real model calls.

Each listing gets one real review (intake, evidence debate) in concord mode. Every case file then carries both decisions
from the SAME debate: the CONCORD disposition and `rule_outcome`, the unanimity rule on the final debate positions, without
the closing call. (In concord mode the Case Officer's closing call is never made, so `rule_outcome` is NOT what rule mode
would have decided: rule mode adds that call when positions stall.) So the comparison varies only the decision rule, as in
Outshift's own CONCORD evaluation.

Positives (labelled ivory) run with concord_when="conflict", as in production. Negatives (labelled legal) run with
concord_when="always" by default (--when-negatives), because the agents dismissed all 12 high-price legal listings
unanimously in dynb100: with "conflict" CONCORD would never run on them. Each row records the `concord_when` it used.

Default set (from results/eval_rows/dynb100.jsonl and the price-only review of it):
  - the 15 known-ivory listings the rule parked on WATCHLIST (debate ended file + need_more), and
  - the 12 legal listings priced 3x or more above comparables, which the agents all dismissed (do they stay dismissed?).

    uv run --project backend python scripts/eval_disposition.py              # estimate only, no calls
    uv run --project backend python scripts/eval_disposition.py --yes        # run it
    ... --ids L0056,L0219 --yes                                              # your own listings
    ... --when-negatives conflict --yes                                      # negatives as in production
Writes results/disposition_eval.json. The response cache applies: a rerun of the same cases costs nothing (and so reports
$0); set DL_LLM_CACHE=0 to measure cost again.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DL_DISPOSITION", "concord")

from deadlang import config, costs, llm  # noqa: E402

ROWS = ROOT / "results" / "eval_rows" / "dynb100.jsonl"
OUT = ROOT / "results" / "disposition_eval.json"
# Legal listings at 3x+ the comparable price that the agents all dismissed in dynb100 (computed with price.py's ratio).
HIGH_PRICE_LEGAL = ["L0416", "L0007", "L0074", "L0273", "L0165", "L0249", "L0193", "L0462", "L0318", "L0224", "L0419",
                    "L0422"]
EST_USD_PER_CASE = 0.13 + 0.10          # dynb100 measured $0.126/case for the review; CONCORD bound 19 calls, about $0.10


def labels() -> dict[str, bool]:
    with (ROOT / "data" / "labels.csv").open() as f:
        return {r["listing_id"]: r["should_flag"].strip().lower() == "true" for r in csv.DictReader(f)}


def default_ids() -> list[str]:
    parked = [r["listing_id"] for r in map(json.loads, ROWS.read_text().splitlines())
              if r["label"] and r["outcome"] == "WATCHLIST"]
    return parked + HIGH_PRICE_LEGAL


RULE_OUTCOME_MEANS = "the unanimity rule on the final debate positions, without the closing call"


def when_for(lid: str, truth: dict[str, bool], when_negatives: str) -> str:
    """The concord_when a listing runs with: labelled legal listings use `when_negatives`, everything else "conflict"."""
    return when_negatives if truth.get(lid) is False else "conflict"


async def run_one(fac, lid: str, n: int, when: str = "conflict") -> dict:
    case_id = f"C-DISP-{n:03d}-{lid}"
    cf = await fac.run_case(case_id, lid)
    used = llm.usage_snapshot(case_id)
    d = cf.disposition
    return {"listing_id": lid, "case_id": case_id, "concord_when": when, "outcome": cf.outcome,
            "rule_outcome": d.rule_outcome if d else cf.outcome, "concord_ran": d is not None,
            "concord": (d.model_dump(mode="json", exclude={"wire_log"}) if d else None),
            "intent_contract_id": cf.intent_contract_id, "intent_stale": cf.intent_stale,
            "usage": used, "est_cost_usd": costs.usage_cost_usd(config.MODEL_STRONG, used)}


def summarize(rows: list[dict], truth: dict[str, bool]) -> dict:
    pos = [r for r in rows if truth.get(r["listing_id"])]
    neg = [r for r in rows if r["listing_id"] in truth and not truth[r["listing_id"]]]
    human = ("FILE", "CONTESTED")

    def count(rs, key, values):
        return {"count": sum(r[key] in values for r in rs), "n": len(rs)}
    ran = [r for r in rows if r["concord_ran"]]
    return {
        "positives_sent_to_a_human": {"concord": count(pos, "outcome", human), "rule": count(pos, "rule_outcome", human)},
        "positives_parked_on_watchlist": {"concord": count(pos, "outcome", ("WATCHLIST",)),
                                          "rule": count(pos, "rule_outcome", ("WATCHLIST",))},
        "positives_dismissed": {"concord": count(pos, "outcome", ("DISMISS",)),       # known ivory closed with no human
                                "rule": count(pos, "rule_outcome", ("DISMISS",))},
        "negatives_filed": {"concord": count(neg, "outcome", ("FILE",)), "rule": count(neg, "rule_outcome", ("FILE",))},
        "negatives_dismissed": {"concord": count(neg, "outcome", ("DISMISS",)),
                                "rule": count(neg, "rule_outcome", ("DISMISS",))},
        "rule_outcome_means": RULE_OUTCOME_MEANS,
        "concord_runs": len(ran),
        "concord_outcomes": dict(Counter(r["concord"]["outcome"] for r in ran)),
        "concord_actions": dict(Counter(r["concord"]["winner"]["action"] for r in ran if r["concord"]["winner"])),
        "worst_off_mean": (round(sum(r["concord"]["worst_off"] or 0 for r in ran) / len(ran), 3) if ran else None),
        "rounds": dict(Counter(r["concord"]["rounds"] for r in ran)),
        "est_cost_usd": round(sum(r["est_cost_usd"] or 0 for r in rows), 4),
    }


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ids", help="comma-separated listing ids (default: the set described above)")
    p.add_argument("--yes", action="store_true", help="make the real model calls")
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--when-negatives", choices=("always", "conflict"), default="always",
                   help='concord_when for labelled legal listings (default "always"; positives always use "conflict")')
    a = p.parse_args(argv)
    ids = [i.strip() for i in a.ids.split(",") if i.strip()] if a.ids else default_ids()
    truth = labels()
    print(f"{len(ids)} listings, disposition={config.DISPOSITION}, concord_when=conflict for positives and "
          f"{a.when_negatives} for negatives, "
          f"floor={config.CONCORD_FLOOR}, budget={config.CONCORD_BUDGET}, model={config.MODEL_STRONG}")
    print(f"Estimated cost: ~${EST_USD_PER_CASE * len(ids):.2f} (about ${EST_USD_PER_CASE:.2f} per case; cached cases are free).")
    if not a.yes:
        print("No calls were made. Re-run with --yes.")
        return 1
    from deadlang.agntcy.discovery import get_discovery
    from deadlang.agntcy.transport import get_transport
    from deadlang.api.events import EventBus
    from deadlang.deliberation.facilitator import Facilitator
    from deadlang.marketplace.client import get_marketplace_client
    discovery = get_discovery()
    await discovery.register_all()
    facs = {w: Facilitator(get_marketplace_client(), get_transport(), discovery, EventBus(runs_dir=None), concord_when=w)
            for w in ("conflict", a.when_negatives)}
    fac = facs["conflict"]
    if fac.intent is None or fac.intent_stale:
        print("note: no current ACCORD contract; cases run without shared intent "
              "(build one with scripts/build_intent_contract.py --yes)")
    sem = asyncio.Semaphore(a.concurrency)
    rows: list[dict] = []

    async def one(n, lid):
        async with sem:
            try:
                when = when_for(lid, truth, a.when_negatives)
                row = await run_one(facs[when], lid, n, when)
            except Exception as exc:                       # one failed case must not lose the others
                row = {"listing_id": lid, "error": f"{type(exc).__name__}: {exc}"}
            rows.append(row)
            print(f"  {lid} [{row.get('concord_when', '-')}]: {row.get('outcome', row.get('error'))} "
                  f"(unanimity rule without the closing call: {row.get('rule_outcome', '-')})", flush=True)
    await asyncio.gather(*(one(n, lid) for n, lid in enumerate(ids, 1)))
    good = [r for r in rows if "error" not in r]
    result = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "settings": {"disposition": config.DISPOSITION, "concord_when_positives": "conflict",
                           "concord_when_negatives": a.when_negatives, "rule_outcome_means": RULE_OUTCOME_MEANS,
                           "floor": config.CONCORD_FLOOR, "budget": config.CONCORD_BUDGET,
                           "model": config.MODEL_STRONG, "llm_cache": config.LLM_CACHE},
              "summary": summarize(good, truth), "errors": [r for r in rows if "error" in r],
              "rows": sorted(good, key=lambda r: r["listing_id"])}
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
