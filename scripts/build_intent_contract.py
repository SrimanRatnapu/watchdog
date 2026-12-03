"""Build the team's ACCORD Intent Contract and write it to data/accord/intent_contract.json.

Run from the repo root:
    uv run --project backend python scripts/build_intent_contract.py          # print the cost estimate only
    uv run --project backend python scripts/build_intent_contract.py --yes    # build it (real model calls)

The contract depends on the team (prompts, AgentCards, key terms, model), not on one listing, so build it once
and commit it. Rebuild when the Facilitator reports it stale. Without --yes no model call is made.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))   # so `python scripts/...` finds deadlang

from deadlang import config, costs  # noqa: E402
from deadlang.cognition import accord  # noqa: E402
from deadlang.llm import BudgetExceeded  # noqa: E402


def parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--yes", action="store_true", help="make the real model calls after printing the estimate")
    p.add_argument("--out", type=Path, default=accord.DEFAULT_PATH, help="where to write the contract")
    p.add_argument("--model", default=config.MODEL_STRONG, help="model for the three deliberators")
    return p.parse_args(argv)


async def main(argv: list[str] | None = None, *, call_json=None, out=print) -> int:
    args = parse(argv)
    existing = accord.load_contract(args.out) if args.out.exists() else None
    if existing and not accord.is_stale(existing) and existing.source.model == args.model:
        out(f"{args.out} is current (contract {existing.short_id}); nothing to do.")
        return 0
    batches = accord.plan_batches(args.model)
    if not args.yes:
        out(costs.report(batches))
        out("No calls were made. Re-run with --yes to build the contract.")
        return 1
    costs.confirm(batches, assume_yes=True, out=out)
    try:
        contract = await accord.build_contract(model=args.model, call_json=call_json,
                                               case_id=f"accord-{costs.new_run_id()}")
    except (accord.AccordBuildError, BudgetExceeded) as exc:
        out(f"ACCORD build failed: {exc}")
        return 2
    accord.write_contract(contract, args.out)
    out(f"Wrote {args.out} (contract {contract.short_id}, {len(contract.gaps)} gaps, {len(contract.flags)} flags).")
    out(accord.contract_brief(contract))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
