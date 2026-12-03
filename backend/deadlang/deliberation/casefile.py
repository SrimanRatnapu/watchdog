"""Case file assembly. The tip draft is a code template over validated claims only; no model is involved."""
from __future__ import annotations

from deadlang.evidence.board import EvidenceBoard
from deadlang.schemas import CaseFile, Disposition, Listing, Outcome, Seller, StancePost

ORDER = ("undercover", "counsel", "case_officer")


def _linked(board: EvidenceBoard) -> list[tuple[str, str]]:
    out: dict[str, str] = {}
    for e in board.all():
        if e.capability == "linked_sellers":
            for item in e.data.get("linked", []):
                out[item["seller_id"]] = item.get("seller_name") or item["seller_id"]
    return list(out.items())


def _name(agent: str) -> str:
    return agent.replace("_", " ").title()          # case_officer -> Case Officer


def _position(p: StancePost) -> str:
    if p.abstained:
        return f"{_name(p.agent)} abstained (no other cases to compare)"
    return f"{_name(p.agent)} {p.stance} ({p.confidence:.2f})"


def disposition_lines(d: Disposition | None) -> list[str]:
    """How CONCORD decided the action, in plain words; a best effort names who fell short and by how much."""
    if d is None:
        return []
    if d.outcome == "SUCCESS" and d.winner and d.report_status != "confirmed":
        return [f"CONCORD reached {d.winner.candidate}, but {d.reason or 'its result was not confirmed'}; the case is "
                "sent to a human."]
    if d.outcome == "SUCCESS" and d.winner and d.guard == "dismiss_over_file_stance":
        return [f"CONCORD certified dismissal ({d.winner.candidate}), but an agent ended the evidence review on file, so "
                "the case is sent to a human: a dismissal closes a case with no human, and certification covers agreement, "
                "not correctness."]
    if d.outcome == "SUCCESS" and d.winner:
        return [f"Action decided with CONCORD: {d.winner.candidate} (every agent at or above the {d.floor:.2f} floor; "
                f"lowest {d.worst_off:.2f})."]
    if d.outcome == "BEST_EFFORT":
        short = ", ".join(f"{_name(a)} by {v:.2f}" for a, v in sorted(d.shortfall.items(), key=lambda kv: -kv[1]))
        best = f" Best option found: {d.winner.candidate}." if d.winner else ""
        return [f"CONCORD best effort: no option cleared the {d.floor:.2f} floor for every agent after {d.rounds} repair "
                f"rounds. Below the floor: {short}. The disagreement is preserved and sent to a human.{best}"]
    return [f"CONCORD ended without a result ({d.reason or 'aborted'}); the case is sent to a human."]


def intent_lines(contract_id: str | None, gaps: list[str], stale: bool) -> list[str]:
    """What the tip says about the shared intent the agents worked under (ACCORD)."""
    if not contract_id:
        return []
    if stale:
        return [f"Shared intent: ACCORD contract {contract_id[:12]} is out of date and was not used."]
    lines = [f"Shared intent: ACCORD contract {contract_id[:12]}."]
    if gaps:
        lines.append("Not established by this review (no agent can verify it): " + "; ".join(gaps) + ".")
    return lines


def build_case_file(case_id: str, listing: Listing, seller: Seller, outcome: Outcome, rounds_used: int,
                    stop_reason: str, final_posts: list[StancePost], board: EvidenceBoard,
                    disposition: Disposition | None = None, intent_contract_id: str | None = None,
                    intent_gaps: list[str] | None = None, intent_stale: bool = False) -> CaseFile:
    legal = [e.summary for e in board.all() if e.capability == "legal_lookup"]
    linked = _linked(board)
    ordered = sorted(final_posts, key=lambda p: ORDER.index(p.agent))
    tip = None
    if outcome in ("FILE", "CONTESTED"):
        seen, key_lines = set(), []
        for p in ordered:
            for c in p.claims:
                if c.text not in seen and len(key_lines) < 6:
                    seen.add(c.text)
                    key_lines.append(f"- {c.text} [{', '.join(c.evidence_ids)}]")
        tip = "\n".join([
            "Possible elephant ivory offered for sale — prepared for human review, not sent.",
            f'Listing: {listing.id} "{listing.title}" — ${listing.price_usd:,.0f} — ships from {listing.ship_from}'
            f" — seller {seller.name} ({seller.id})",
            f"Outcome of agent review: {outcome}",
            "Key evidence:", *key_lines,
            "Linked sellers: " + (", ".join(f"{n} ({i})" for i, n in linked) or "none found"),
            "Legal basis: " + (" ".join(legal) or "none on the board"),
            "Positions: " + ", ".join(_position(p) for p in ordered),
            *disposition_lines(disposition),
            *intent_lines(intent_contract_id, intent_gaps or [], intent_stale),
        ])
    return CaseFile(case_id=case_id, listing_id=listing.id, seller_id=seller.id, outcome=outcome,
                    rounds_used=rounds_used, stop_reason=stop_reason, final_positions=ordered,
                    evidence=board.all(), legal_basis=legal, linked_seller_ids=[i for i, _ in linked],
                    tip_draft=tip, disposition=disposition, intent_contract_id=intent_contract_id,
                    intent_gaps=intent_gaps or [], intent_stale=intent_stale)
