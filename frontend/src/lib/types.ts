// Mirrors backend/deadlang/schemas.py (frozen contract, file 01 §3). Keep snake_case.

export type StatedMaterial = "bone" | "resin" | "tagua" | "wood" | "ivory_color" | "ivory_mentioned" | "unknown";
export type ItemType = "netsuke" | "figurine" | "jewelry" | "other";
export type ListingStatus = "active" | "removed" | "hidden";

export interface Listing {
  id: string;
  origin?: "demo" | "live";
  marketplace: string;
  seller_id: string;
  title: string;
  description: string;
  price_usd: number;
  category: string;
  stated_material: StatedMaterial;
  item_type: ItemType;
  size_cm: number | null;
  weight_g: number | null;
  ship_from: string;
  language: string;
  image_paths: string[];
  posted_at: string;
  source_url: string | null;
  is_reconstructed: boolean;
  reconstruction_source: string | null;
  status: ListingStatus;
  relist_of: string | null;
}

export interface Seller {
  id: string;
  name: string;
  location: string;
  joined: string;
  feedback_score: number | null;
}

export type Capability =
  | "listing_snapshot" | "price_check" | "seller_inventory" | "linked_sellers"
  | "legal_lookup" | "material_exam" | "translation" | "system_notice";
export type AgentName = "undercover" | "counsel" | "case_officer";
export type Requester = "intake" | AgentName | "system";

export interface Evidence {
  id: string;
  case_id: string;
  capability: Capability;
  summary: string;
  data: Record<string, unknown>;
  produced_by: "code" | "model";
  confidence: number | null;
  specialist_name: string;
  requested_by: Requester;
  created_at: string;
}

export interface SpecialistRequest {
  capability: Capability;
  question: string;
  reason: string;
  params: Record<string, unknown>;
}

export type Stance = "file" | "dismiss" | "need_more";

export interface Claim {
  text: string;
  evidence_ids: string[];
}

export interface Rebuttal {
  target_agent: AgentName;
  target_claim: string;
  response: string;
  evidence_ids: string[];
}

export interface Challenge {
  target_agent: AgentName;
  question: string;
}

export interface StancePost {
  agent: AgentName;
  round: number;
  stance: Stance;
  confidence: number;
  abstained?: boolean;
  claims: Claim[];
  rebuttal: Rebuttal | null;
  requests: SpecialistRequest[];
  changed_because: string | null;
  changed_because_evidence: string[];
  challenge: Challenge | null;
  ready_to_close: boolean;
  take?: string;
}

export type Outcome = "FILE" | "DISMISS" | "CONTESTED" | "WATCHLIST";
export type StopReason = "unanimous" | "ready_to_close" | "no_movement" | "max_rounds" | "budget";

export interface CaseFile {
  case_id: string;
  listing_id: string;
  seller_id: string;
  outcome: Outcome;
  rounds_used: number;
  stop_reason: StopReason;
  final_positions: StancePost[];
  evidence: Evidence[];
  legal_basis: string[];
  linked_seller_ids: string[];
  tip_draft: string | null;
  status: "awaiting_human_review" | "closed";
  disposition?: Disposition | null; // set when CONCORD decided the action
  intent_contract_id?: string | null;
  intent_gaps?: string[];
  intent_stale?: boolean;
  created_at: string;
}

// ---- CONCORD disposition (backend/deadlang/cognition/concord.py); scores are normalized 0..1 ----
export type ConcordAction = "FILE" | "REVIEW" | "WATCHLIST" | "DISMISS";
export type ConcordOutcome = "SUCCESS" | "BEST_EFFORT" | "ABORTED";
export interface ConcordWinner { id: string; candidate: string; action: ConcordAction | null }
export interface ConcordBound {
  agents: number; budget: number; rounds: number; candidates: number; evaluations: number; model_calls: number;
  driver_model_calls: number;
}
export interface Disposition {
  protocol: "CONCORD";
  protocol_version: string;
  package_version: string;
  run_id: string;
  outcome: ConcordOutcome;
  winner: ConcordWinner | null;
  case_outcome: Outcome;
  satisfaction: Partial<Record<AgentName, number>>;
  floor: number;
  worst_off: number | null;
  shortfall: Partial<Record<AgentName, number>>;
  budget: number;
  eps: number;
  rounds: number;
  candidates_count: number;
  model_calls: number;
  bound: ConcordBound;
  report_status: string;
  reason: string | null;
  guard?: string | null; // "dismiss_over_file_stance": a certified DISMISS sent to a person instead
  rule_outcome: Outcome; // the unanimity rule on the final debate positions, without the closing call
  message_count: number;
}
export interface ConcordCandidate { id: string; from: AgentName; candidate: string; scores: Partial<Record<AgentName, number>> }

// ---- Events (file 01 §4.7) ----
export interface EventPayloads {
  "case.started": { listing: Listing; seller: Seller };
  "evidence.added": { evidence: Evidence };
  "specialist.selected": { capability: Capability; specialist_name: string; why: string; requested_by: Requester; candidates: string[] };
  "specialist.failed": { capability: Capability; specialist_name: string; error: string; fallback: string | null };
  "round.started": { round: number; active: AgentName[] }; // recordings made before agents ran at the same time
  "agent.thinking": { agent: AgentName; turn: number };
  "stance.posted": { post: StancePost };
  "claim.rejected": { agent: AgentName; round: number; claim_text: string; reasons: string[] };
  "listing.removed": { listing_id: string; relisted_as: string | null };
  "case.ended": { case_file: CaseFile };
  "budget.exceeded": { detail: string };
  "concord.started": {
    run_id: string; initiator: string; participants: AgentName[]; floor: number; budget: number; eps: number;
    bound: ConcordBound; rule_outcome: Outcome;
  };
  "concord.round": {
    round: number; incumbent: string; worst_off: number; bottleneck: AgentName | null; candidates: ConcordCandidate[];
  };
  "concord.result": {
    run_id: string; outcome: ConcordOutcome; winner: ConcordWinner | null; case_outcome: Outcome; rule_outcome: Outcome;
    satisfaction: Partial<Record<AgentName, number>>; shortfall: Partial<Record<AgentName, number>>; rounds: number;
    model_calls: number; message_count: number; reason: string | null; guard?: string | null;
  };
}
export type EventType = keyof EventPayloads;

export type Event = {
  [T in EventType]: { seq: number; case_id: string; type: T; at: string; payload: EventPayloads[T] };
}[EventType];

export const EVENT_TYPES: EventType[] = [
  "case.started", "evidence.added", "specialist.selected", "specialist.failed", "round.started",
  "agent.thinking", "stance.posted", "claim.rejected", "listing.removed", "case.ended", "budget.exceeded",
  "concord.started", "concord.round", "concord.result",
];

// ---- REST shapes (file 01 §4.6) ----
export interface Triage {
  score: number;
  reason: string;
}
export interface ListingRow {
  listing: Listing;
  seller: Seller;
  triage: Triage | null;
}

// Mirrors backend/deadlang/eval/run_eval.py's compute_metrics output.
export type Condition = "A" | "B" | "C";
export interface EvalCondition {
  n_pos: number;
  n_neg: number;
  caught: number;
  false_accusations: number;
  avg_input_tokens: number;
  avg_output_tokens: number;
  claims_rejected_total?: number;
  claims_rejected_per_case?: number;
  caught_or_escalated?: number;
  escalated_rate?: number | null;
  stance_changes_after_new_evidence?: number;
}
export interface EvalResults {
  A?: EvalCondition;
  B?: EvalCondition;
  C?: EvalCondition;
  examples?: {
    c_caught_b_missed: string[];
    b_false_accusation_c_avoided: string[];
  };
  _stub?: boolean; // set only by public/stub/eval.json: placeholders, not results
}

export type BatchStatus = "queued" | "triaging" | "screened_out" | "deliberating" | "done" | "error";
// Follow-up fetch: when a live listing is flagged, the same seller's other listings ("seller") and listings whose
// titles share its distinctive words ("keyword", with `term`) are added to the batch; `parent` is the flagged one.
export type FoundVia = "seller" | "keyword";
export interface FollowUp { state: "searching" | "done"; added: number }
export interface BatchItem {
  listing_id: string;
  case_id: string | null;
  status: BatchStatus;
  triage: { score: number; reason: string } | null;
  outcome: Outcome | null;
  error: string | null;
  started_at?: string | null; // when the review began
  phase?: string | null; // "reading" | "examining:<capability>" | "thinking:<agent>" | "closing"
  found_via?: FoundVia | null;
  term?: string | null;
  parent?: string | null;
  follow_up?: FollowUp | null; // on the flagged listing itself: the search for related listings
}
export interface BatchStart { batch_id: string; source_mode: "demo" | "live" | "recorded"; items: BatchItem[] }
export interface BatchEvent { type: "batch.item"; listing_id: string; case_id: string | null; status: BatchStatus; outcome?: Outcome; at: string; started_at?: string | null; phase?: string | null; found_via?: FoundVia | null; term?: string | null; parent?: string | null; follow_up?: FollowUp | null }

export interface ListingChange { listing_id: string; kind: "price_changed" | "removed" | "relisted"; at: string; old: unknown; new: unknown }
export type MarketGroup = Record<string, { count: number; median_price_usd: number }>;
export interface MarketStats { by_marketplace: MarketGroup; by_country: MarketGroup; by_material: MarketGroup }
export interface Stage { p50: number; p95: number }
export interface Metrics {
  funnel: { ingested: number; errors: number; screened_out: number; deliberated: number; FILE: number; DISMISS: number; CONTESTED: number; WATCHLIST: number };
  latency_ms: { triage: Stage; case: Stage };
  throughput_per_min: number;
  cost: { usd_total: number; usd_per_case: number; tokens_in: number; tokens_out: number };
  by_model: Record<string, { calls: number; tokens_in: number; tokens_out: number; usd: number }>;
  refresh: { last_run_at: string | null; checked: number; changed: number; removed: number };
}
