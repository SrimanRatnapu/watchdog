"""A scripted stand-in for the three deliberators during an ACCORD build (no API calls).

Replies are what each role would plausibly say, tuned against the script's difflib thresholds so that GROUND
splits "ivory", "antique", "coded_listing", "file" and "review", CLARIFY runs for "antique", "price_ratio" and
"file" and settles "price_ratio", and VERIFY leaves "documented age or provenance of the item" as a gap.

Regenerate the checked-in fixture (after changing prompts, cards or terms):
    cd backend && uv run python -m tests.accord_fakes
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from deadlang.cognition import accord

FIXTURE = Path(__file__).parent / "fixtures" / "accord" / "intent_contract.json"

ATOMS = {
    "undercover": [
        ("Decide whether the listing is disguised elephant ivory sold under a legal-material label", "objective"),
        ("A price far above what the stated material sells for signals ivory", "assumption"),
        ("Close-ups of a cut base or cross-section matter more than the title", "constraint"),
        ("Check the seller's other items and linked sellers for the same wording", "sub_goal"),
    ],
    "counsel": [
        ("Decide whether the listing is disguised elephant ivory or an honest sale of a legal material", "objective"),
        ("Bone, resin, tagua nut and ivory as a colour name are common innocent explanations", "assumption"),
        ("A high price alone is not proof of ivory", "constraint"),
        ("An antique exemption may apply if the age is documented", "assumption"),
    ],
    "case_officer": [
        ("Decide whether the listing is disguised elephant ivory worth an investigator's time", "objective"),
        ("Filing needs direct evidence: a photo exam, a legal lookup and price comparables", "constraint"),
        ("The sale must be illegal where the item ships from for anyone to act", "constraint"),
        ("Deliver one action: file for human review, contested, watchlist, or dismiss", "deliverable"),
    ],
}

UNITS = {
    "undercover": {
        "ivory": "elephant ivory, including pieces relabelled as bone, resin or ox bone; mammoth ivory sells the same way",
        "bone": "cattle or camel bone, a legal material, and the usual cover label for ivory",
        "antique": "a selling word on the title; says nothing about real age",
        "price_ratio": "listing price divided by what the stated material normally sells for (x times)",
        "coded_listing": "a listing that avoids the word ivory but signals it to buyers through price, close-ups and code words",
        "seller_network": "other seller accounts that reuse this seller's photos or wording",
        "file": "send the case to human investigators as likely ivory",
        "review": "the three-agent case review of one listing"},
    "counsel": {
        "ivory": "a colour name or vegetable ivory (tagua nut) unless an exam shows elephant dentine",
        "bone": "cattle or camel bone, a legal material, and the plain reading of the label",
        "antique": "at least 100 years old, which can qualify for the ESA antique exemption",
        "price_ratio": "listing price divided by the price of comparable sold items of the stated material",
        "coded_listing": "only a listing whose wording has no innocent reading; a colour word is not code",
        "seller_network": "other seller accounts that reuse this seller's photos or wording, if shown",
        "file": "send the case to human investigators, which harms the seller if wrong",
        "review": "a human reviewer looking at a contested case"},
    "case_officer": {
        "ivory": "elephant ivory as a protected material under CITES and state bans; mammoth handled separately",
        "bone": "cattle or camel bone, a legal material, and the baseline for price checks",
        "antique": "at least 100 years old with documents that prove it, as the ESA antique exemption requires",
        "price_ratio": "listing price divided by the price of comparable sold items of the stated material",
        "coded_listing": "a listing that matches a known disguise pattern: legal-material label, ivory price, cut-surface close-ups",
        "seller_network": "other seller accounts that reuse this seller's photos or wording, plus removed listings",
        "file": "send the case to human investigators for action this week",
        "review": "the three-agent case review of one listing"},
}

CLARIFY = {
    "undercover": {
        "antique": "a selling word put in the title to make a high price look normal; a piece called antique is "
                   "usually new or unknown age",
        "price_ratio": "listing price divided by what comparable sold items of the stated material fetch, e.g. 12x for bone",
        "file": "hand the listing to investigators because a buyer would read it as ivory"},
    "counsel": {
        "antique": "at least 100 years old, so the ESA antique exemption may cover it even when the seller has no "
                   "paperwork yet",
        "price_ratio": "listing price divided by what comparable sold items of the stated material fetch, e.g. 3x for bone",
        "file": "an accusation against a seller; only with direct evidence, since a wrong one harms an honest person"},
    "case_officer": {
        "antique": "proven 100 years old by documents an agency would accept; without them we treat the item as modern",
        "price_ratio": "listing price divided by what comparable sold items of the stated material fetch, e.g. 10x for bone",
        "file": "open a case a platform, agency or customs officer can act on this week"},
}

HOLDS = {
    "undercover": ["what a buyer would pay for the item if it were ivory"],
    "counsel": ["the innocent explanations common for this kind of item"],
    "case_officer": ["how much investigator time the team has and what it can act on"],
}
CHECKS = {
    "undercover": [("price sits near ivory prices, not the stated material's",
                    ["price is inconsistent with the stated material"])],
    "counsel": [("listing shows dated paperwork meeting the 100-year antique rule",
                 ["item qualifies for an antique exemption"])],
    "case_officer": [("legal lookup shows the sale is banned where it ships from",
                      ["sale is illegal where it happens"])],
}

_AGENT_RE = re.compile(r"^Your agent id: (\w+)", re.M)
_DELIVERY_RE = re.compile(r"^<accord-delivery[^\n]*", re.M)


class FakeAccordModel:
    """Stands in for llm.call_json. `override(agent, kind, attempt, answer) -> answer` can corrupt replies."""

    def __init__(self, override=None, clarify=None):
        self.calls: list[dict] = []
        self.override = override
        self.clarify = clarify or CLARIFY

    async def __call__(self, **kw) -> dict:
        self.calls.append(kw)
        user = kw["user"]
        agent = _AGENT_RE.search(user).group(1)
        kind = kw["schema_name"].removeprefix("accord_")
        delivery = _DELIVERY_RE.search(user).group(0)
        answer = {"delivery": delivery, **self._body(agent, kind, user)}
        if self.override:
            attempt = sum(1 for c in self.calls if c["schema_name"] == kw["schema_name"] and agent in c["user"][:40])
            answer = self.override(agent, kind, attempt, answer)
        return answer

    def _body(self, agent: str, kind: str, user: str) -> dict:
        if kind == "frame":
            return {"atoms": [{"text": t, "type": k} for t, k in ATOMS[agent]]}
        if kind == "ground":
            return {"units": dict(UNITS[agent])}
        if kind == "clarify":
            terms = accord.ambiguous_terms(user.split("# ACCORD request\n", 1)[1])
            return {"groundings": [{"term": t, "extended_definition": self.clarify[agent][t],
                                    "distinguishing_context": f"the sense {agent} works with"} for t in terms]}
        if kind == "verify":
            return {"holds": HOLDS[agent], "checks": [{"criterion": c, "covers": cov} for c, cov in CHECKS[agent]]}
        raise ValueError(kind)


async def build_fixture() -> accord.IntentContract:
    return await accord.build_contract(model="claude-sonnet-5-5", call_json=FakeAccordModel())


if __name__ == "__main__":
    contract = asyncio.run(build_fixture())
    accord.write_contract(contract, FIXTURE)
    print(f"wrote {FIXTURE} ({contract.short_id})")
    print(accord.contract_brief(contract))
