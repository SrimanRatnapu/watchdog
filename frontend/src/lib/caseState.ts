import type {
  AgentName, CaseFile, Capability, ConcordBound, ConcordCandidate, Evidence, Event, EventPayloads, Listing, Outcome,
  Requester, Seller, StancePost,
} from "./types";

export interface Round {
  round: number;
  active: AgentName[];
  posts: Partial<Record<AgentName, StancePost>>;
  rejected: { agent: AgentName; claim_text: string; reasons: string[] }[];
}

export interface Selection {
  capability: Capability;
  specialist_name: string;
  why: string;
  requested_by: Requester;
  candidates: string[];
  at: string;
}

export interface Failure {
  capability: Capability;
  specialist_name: string;
  error: string;
  fallback: string | null;
  at: string;
}

// Everything that happened, in arrival order: drives the live conversation.
export type FeedItem =
  | { kind: "round"; round: number }
  | { kind: "evidence"; id: string }
  | { kind: "selected"; selection: Selection }
  | { kind: "failed"; failure: Failure }
  | { kind: "post"; post: StancePost }
  | { kind: "rejected"; agent: AgentName; claim_text: string; reasons: string[] }
  | { kind: "removed"; relisted_as: string | null };

// A CONCORD run on the case's action, as it arrives: the latest round's incumbent and every candidate scored so far.
export interface ConcordLive {
  run_id: string;
  participants: AgentName[];
  floor: number;
  budget: number;
  bound: ConcordBound;
  rule_outcome: Outcome;
  round: number | null; // latest round reported (0 = the seed proposals)
  incumbent: string | null; // id of the candidate currently ahead
  worst_off: number | null;
  bottleneck: AgentName | null;
  candidates: ConcordCandidate[]; // in arrival order, one entry per id (a later report replaces an earlier one)
  result: EventPayloads["concord.result"] | null;
}

export interface CaseState {
  feed: FeedItem[];
  listing: Listing | null;
  seller: Seller | null;
  evidence: Record<string, Evidence>;
  evidenceOrder: string[];
  rounds: Round[];
  thinking: AgentName[]; // agents working on a reply right now (they run at the same time)
  selections: Selection[];
  failures: Failure[];
  removed: { listing_id: string; relisted_as: string | null } | null;
  caseFile: CaseFile | null;
  budgetExceeded: string | null;
  concord: ConcordLive | null;
  lastSeq: number;
}

export const initialCaseState: CaseState = {
  feed: [],
  listing: null,
  seller: null,
  evidence: {},
  evidenceOrder: [],
  rounds: [],
  thinking: [],
  selections: [],
  failures: [],
  removed: null,
  caseFile: null,
  budgetExceeded: null,
  concord: null,
  lastSeq: -1,
};

// Posts and rejections can arrive before/without a round.started; create the round on demand.
function withRound(rounds: Round[], n: number, fn: (r: Round) => Round): Round[] {
  const i = rounds.findIndex((r) => r.round === n);
  if (i < 0) return [...rounds, fn({ round: n, active: [], posts: {}, rejected: [] })];
  return rounds.map((r, j) => (j === i ? fn(r) : r));
}

export function reduce(state: CaseState, e: Event): CaseState {
  if (e.seq <= state.lastSeq) return state;
  const next = { ...state, lastSeq: e.seq };
  switch (e.type) {
    case "case.started":
      return { ...next, listing: e.payload.listing, seller: e.payload.seller };
    case "evidence.added": {
      const ev = e.payload.evidence;
      const seen = ev.id in state.evidence;
      return {
        ...next,
        evidence: { ...state.evidence, [ev.id]: ev },
        evidenceOrder: seen ? state.evidenceOrder : [...state.evidenceOrder, ev.id],
        feed: seen ? state.feed : [...state.feed, { kind: "evidence", id: ev.id }],
      };
    }
    case "specialist.selected": {
      const { capability, specialist_name, why, requested_by, candidates } = e.payload;
      const selection = { capability, specialist_name, why, requested_by, candidates: candidates ?? [specialist_name], at: e.at };
      return { ...next, selections: [...state.selections, selection], feed: [...state.feed, { kind: "selected", selection }] };
    }
    case "specialist.failed":
    {
      const failure = { ...e.payload, at: e.at };
      return { ...next, failures: [...state.failures, failure], feed: [...state.feed, { kind: "failed", failure }] };
    }
    case "round.started":
      return {
        ...next,
        rounds: withRound(state.rounds, e.payload.round, (r) => ({ ...r, active: e.payload.active })),
        thinking: e.payload.active,
        feed: [...state.feed, { kind: "round", round: e.payload.round }],
      };
    case "agent.thinking":
      return { ...next, thinking: state.thinking.includes(e.payload.agent) ? state.thinking : [...state.thinking, e.payload.agent] };
    case "stance.posted": {
      const post = e.payload.post;
      return {
        ...next,
        thinking: state.thinking.filter((a) => a !== post.agent),
        rounds: withRound(state.rounds, post.round, (r) => ({ ...r, posts: { ...r.posts, [post.agent]: post } })),
        feed: [...state.feed, { kind: "post", post }],
      };
    }
    case "claim.rejected": {
      const { agent, round, claim_text, reasons } = e.payload;
      return {
        ...next,
        rounds: withRound(state.rounds, round, (r) => ({ ...r, rejected: [...r.rejected, { agent, claim_text, reasons }] })),
        feed: [...state.feed, { kind: "rejected", agent, claim_text, reasons }],
      };
    }
    case "listing.removed":
      return {
        ...next,
        removed: { listing_id: e.payload.listing_id, relisted_as: e.payload.relisted_as },
        listing: state.listing ? { ...state.listing, status: "removed" } : null,
        feed: [...state.feed, { kind: "removed", relisted_as: e.payload.relisted_as }],
      };
    case "case.ended":
      return { ...next, caseFile: e.payload.case_file };
    case "budget.exceeded":
      return { ...next, budgetExceeded: e.payload.detail };
    case "concord.started": {
      const { run_id, participants, floor, budget, bound, rule_outcome } = e.payload;
      return {
        ...next,
        concord: { run_id, participants, floor, budget, bound, rule_outcome, round: null, incumbent: null, worst_off: null, bottleneck: null, candidates: [], result: null },
      };
    }
    case "concord.round": {
      if (!state.concord) return next; // a round without its start (should not happen): nothing to attach it to
      const { round, incumbent, worst_off, bottleneck, candidates } = e.payload;
      const merged = [...state.concord.candidates];
      for (const c of candidates) {
        const i = merged.findIndex((m) => m.id === c.id);
        if (i < 0) merged.push(c); else merged[i] = c;
      }
      return { ...next, concord: { ...state.concord, round, incumbent, worst_off, bottleneck, candidates: merged } };
    }
    case "concord.result":
      return state.concord ? { ...next, concord: { ...state.concord, result: e.payload } } : next;
  }
}
