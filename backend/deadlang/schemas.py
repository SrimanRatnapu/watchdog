"""Shared data contract for Watchdog. Change only with team agreement."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

# ---------------- Marketplace data ----------------
StatedMaterial = Literal["bone", "resin", "tagua", "wood", "ivory_color", "ivory_mentioned", "unknown"]
ItemType = Literal["netsuke", "figurine", "jewelry", "other"]
ListingStatus = Literal["active", "removed", "hidden"]

class Listing(BaseModel):
    id: str                       # "L0001"
    marketplace: str              # "ebay" | "reconstructed" | "manual"
    seller_id: str                # "S0001"
    title: str
    description: str
    price_usd: float
    category: str                 # free text, e.g. "Antiques > Asian Antiques > Netsuke"
    stated_material: StatedMaterial   # parsed by code (textparse.py), never by a model
    item_type: ItemType               # parsed by code
    size_cm: Optional[float] = None
    weight_g: Optional[float] = None
    ship_from: str                # "US-CA", "US-NY", "HK", "VN", ...
    language: str = "en"
    image_paths: list[str] = Field(default_factory=list)  # relative to data/, "images/L0001_0.jpg"
    posted_at: str
    source_url: Optional[str] = None
    is_reconstructed: bool = False
    reconstruction_source: Optional[str] = None
    status: ListingStatus = "active"
    relist_of: Optional[str] = None   # hidden relist listing points at the original
    origin: Literal["demo", "live"] = "demo"   # where it came from; the UI badge reads this

class Seller(BaseModel):
    id: str
    name: str
    location: str
    joined: str
    feedback_score: Optional[int] = None

class Label(BaseModel):           # ground truth: eval only
    listing_id: str
    truth: Literal["ivory", "legal_bone", "legal_resin", "tagua", "other_legal"]
    should_flag: bool
    notes: str = ""

# ---------------- Evidence ----------------
Capability = Literal["listing_snapshot", "price_check", "seller_inventory", "linked_sellers",
                     "legal_lookup", "material_exam", "translation", "system_notice"]
AgentName = Literal["undercover", "counsel", "case_officer"]
Requester = Literal["intake", "undercover", "counsel", "case_officer", "system"]

class EvidenceDraft(BaseModel):   # what a specialist returns; the board assigns the id
    capability: Capability
    summary: str                  # ONE plain-English sentence; every number in it also appears in `data`
    data: dict[str, Any]
    produced_by: Literal["code", "model"]
    confidence: Optional[float] = None    # model-produced only
    specialist_name: str          # AgentCard name of the producer

class Evidence(EvidenceDraft):
    id: str                       # "E0", "E1", ...
    case_id: str
    requested_by: Requester
    created_at: str = Field(default_factory=now_iso)

# ---------------- Specialist messages ----------------
class SpecialistRequest(BaseModel):   # inside a StancePost
    capability: Capability
    question: str
    reason: str
    params: dict[str, Any] = Field(default_factory=dict)   # e.g. {"image_index": 2}, {"seller_id": "S0007"}

class SpecialistCall(BaseModel):      # body sent to a specialist agent
    case_id: str
    listing_id: str
    capability: Capability
    question: str = ""
    params: dict[str, Any] = Field(default_factory=dict)

class SpecialistReply(BaseModel):
    ok: bool
    drafts: list[EvidenceDraft] = Field(default_factory=list)
    error: Optional[str] = None       # "listing_removed" | "no_images" | "timeout" | "budget" | free text

# ---------------- Deliberation ----------------
Stance = Literal["file", "dismiss", "need_more"]

class Claim(BaseModel):
    text: str
    evidence_ids: list[str]

class Rebuttal(BaseModel):
    target_agent: AgentName
    target_claim: str
    response: str
    evidence_ids: list[str] = Field(default_factory=list)

class Challenge(BaseModel):          # one question from one agent to a named peer
    target_agent: AgentName
    question: str

class PeerQuestion(BaseModel):       # a Challenge as delivered to its target
    asker: AgentName
    question: str

class StancePost(BaseModel):
    agent: AgentName
    round: int
    stance: Stance
    confidence: float = Field(ge=0.0, le=1.0)
    claims: list[Claim]
    rebuttal: Optional[Rebuttal] = None           # required from round 2
    requests: list[SpecialistRequest] = Field(default_factory=list)   # max 2
    changed_because: Optional[str] = None         # required if stance changed vs own previous
    changed_because_evidence: list[str] = Field(default_factory=list)
    challenge: Optional[Challenge] = None         # max 1; target must answer it (with cited claims) in its next post
    ready_to_close: bool = False                  # True = "I have nothing more to add"
    take: str = ""                                # 1-2 sentences, first person, in character; shown as the headline in the UI. Not fact-checked, so no figures.
    abstained: bool = False                       # the Case Officer sat out because there are no other cases to compare; set by the Facilitator, never by a model; excluded from the outcome rule

class DeliberationTurn(BaseModel):    # body sent to a deliberating agent
    case_id: str
    round: int
    max_rounds: int
    evidence: list[Evidence]
    transcript: list[StancePost]       # validated posts from earlier rounds
    your_previous: Optional[StancePost] = None
    repair_feedback: Optional[list[str]] = None   # only on a repair call
    questions_for_you: list[PeerQuestion] = Field(default_factory=list)   # challenges from peers' last posts
    final_decision: Optional[str] = None          # set on the Case Officer's closing call: why the discussion ended
    intent_brief: Optional[str] = None            # ACCORD Intent Contract brief (deadlang.cognition.accord)

class TriageResult(BaseModel):         # what triage.screen() returns (file 00 section 4.5)
    score: float = Field(ge=0.0, le=1.0)         # how suspicious the listing looks, 0..1
    reason: str                                  # one sentence; shown in the queue
    suspicious: bool                             # True = send to the agents; False = cleared (no agents run)


Outcome = Literal["FILE", "DISMISS", "CONTESTED", "WATCHLIST"]

# ---------------- CONCORD disposition (deadlang/cognition/concord.py) ----------------
ConcordAction = Literal["FILE", "REVIEW", "WATCHLIST", "DISMISS"]

class ConcordWinner(BaseModel):
    id: str                                   # "seed-counsel", "r1-undercover", ...
    candidate: str                            # "REVIEW: send to a human reviewer ..."
    action: Optional[ConcordAction] = None    # the action word of the candidate

class ConcordBound(BaseModel):
    """CONCORD's worst case for a run, computable before it opens."""
    agents: int
    budget: int
    rounds: int                               # repair rounds (= B)
    candidates: int
    evaluations: int
    model_calls: int
    driver_model_calls: int                   # this driver's enforced ceiling: one call per task, plus one retry each

class Disposition(BaseModel):
    """How CONCORD decided the action for a case. Numbers are normalized 0..1."""
    protocol: Literal["CONCORD"] = "CONCORD"
    protocol_version: str                     # wire version (ioc_concord PROTOCOL_VERSION)
    package_version: str                      # ioc-concord package version
    run_id: str
    outcome: Literal["SUCCESS", "BEST_EFFORT", "ABORTED"]
    winner: Optional[ConcordWinner] = None
    case_outcome: Outcome                     # what the action maps to (BEST_EFFORT and ABORTED go to a human: CONTESTED)
    satisfaction: dict[str, float] = Field(default_factory=dict)   # each agent's score on the winner
    floor: float                              # the satisfaction threshold every agent must clear
    worst_off: Optional[float] = None         # the lowest satisfaction on the winner
    shortfall: dict[str, float] = Field(default_factory=dict)      # agents below the floor, and by how much
    budget: int
    eps: float
    rounds: int = 0                           # repair rounds used (the spec's `rounds`; B caps them)
    candidates_count: int = 0
    model_calls: int = 0                      # CONCORD model calls made, repair attempts included
    bound: ConcordBound
    report_status: str                        # "confirmed", "disputed", "aborted", ... (from a participant's report)
    reason: Optional[str] = None              # why the run gave no action: aborted, or its result not confirmed
    guard: Optional[str] = None               # "dismiss_over_file_stance": a certified DISMISS sent to a human instead
    rule_outcome: Outcome                     # the unanimity rule on the final debate positions, without the closing call
    message_count: int = 0                    # CONCORD wire messages exchanged
    wire_log: list[str] = Field(default_factory=list, exclude=True)   # the messages themselves, for audit; not in the case file JSON

class CaseFile(BaseModel):
    case_id: str
    listing_id: str
    seller_id: str
    outcome: Outcome
    rounds_used: int
    stop_reason: Literal["unanimous", "ready_to_close", "no_movement", "max_rounds", "budget"]
    final_positions: list[StancePost]
    evidence: list[Evidence]
    legal_basis: list[str]
    linked_seller_ids: list[str]
    tip_draft: Optional[str] = None       # FILE and CONTESTED only; never auto-sent
    status: Literal["awaiting_human_review", "closed"] = "awaiting_human_review"
    disposition: Optional[Disposition] = None     # set when CONCORD decided the action
    intent_contract_id: Optional[str] = None      # ACCORD intent contract the case was reviewed under
    intent_gaps: list[str] = Field(default_factory=list)
    intent_stale: bool = False
    created_at: str = Field(default_factory=now_iso)

# ---------------- UI events (SSE) ----------------
EventType = Literal["case.started", "evidence.added", "specialist.selected", "specialist.failed",
                    "round.started", "agent.thinking", "stance.posted", "claim.rejected", "listing.removed",
                    "case.ended", "budget.exceeded", "concord.started", "concord.round", "concord.result"]

class Event(BaseModel):
    seq: int
    case_id: str
    type: EventType
    at: str = Field(default_factory=now_iso)
    payload: dict[str, Any]
