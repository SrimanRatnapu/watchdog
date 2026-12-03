// Run: npm test  (plain node, no framework)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { initialCaseState, reduce } from "../src/lib/caseState.ts";

const events = readFileSync(new URL("../../fixtures/sample_case_events.jsonl", import.meta.url), "utf8")
  .split("\n").filter(Boolean).map((l) => JSON.parse(l));
const s = events.reduce(reduce, initialCaseState);

assert.equal(s.rounds.length, 2);
assert.equal(Object.keys(s.rounds[1].posts).length, 3);
assert.equal(s.caseFile?.outcome, "FILE");
assert.equal(s.evidenceOrder.length, events.filter((e) => e.type === "evidence.added").length);
assert.equal(s.rounds[0].rejected.length, 1);
// feed keeps arrival order: first item is evidence, last post comes after the second round marker
assert.equal(s.feed[0].kind, "evidence");
assert.equal(s.feed.filter((f) => f.kind === "post").length, 6);
// replayed events (reconnect) are ignored
assert.deepEqual(events.reduce(reduce, s), s);
assert.equal(s.concord, null);

// CONCORD: started -> rounds -> result, as backend/deadlang/cognition/concord.py emits them
const at = "2026-10-10T18:00:20+00:00";
const bound = { agents: 3, budget: 4, rounds: 4, candidates: 7, evaluations: 21, model_calls: 19, driver_model_calls: 36 };
const ev = (seq: number, type: string, payload: unknown) => ({ seq, case_id: "C-0001", type, at, payload });
const seeds = [
  { id: "seed-undercover", from: "undercover", candidate: "FILE: tip", scores: { undercover: 0.95, counsel: 0.1, case_officer: 0.6 } },
  { id: "seed-case_officer", from: "case_officer", candidate: "WATCHLIST: park", scores: { undercover: 0.3, counsel: 0.8, case_officer: 0.4 } },
];
const repair = { id: "r1-undercover", from: "undercover", candidate: "REVIEW: human", scores: { undercover: 0.75, counsel: 0.7, case_officer: 0.85 } };
const satisfaction = { undercover: 0.75, counsel: 0.7, case_officer: 0.85 };
const concordEvents = [
  ev(100, "concord.started", { run_id: "run-1", initiator: "facilitator", participants: ["undercover", "counsel", "case_officer"], floor: 0.6, budget: 4, eps: 0.05, bound, rule_outcome: "WATCHLIST" }),
  ev(101, "concord.round", { round: 0, incumbent: "seed-case_officer", worst_off: 0.3, bottleneck: "undercover", candidates: seeds }),
  ev(102, "concord.round", { round: 1, incumbent: "r1-undercover", worst_off: 0.7, bottleneck: null, candidates: [repair] }),
  ev(103, "concord.result", { run_id: "run-1", outcome: "SUCCESS", winner: { id: "r1-undercover", candidate: "REVIEW: human", action: "REVIEW" }, case_outcome: "CONTESTED", rule_outcome: "WATCHLIST", satisfaction, shortfall: {}, rounds: 1, model_calls: 9, message_count: 11, reason: null }),
];
const c0 = reduce(s, concordEvents[0] as never).concord;
assert.equal(c0?.run_id, "run-1");
assert.equal(c0?.floor, 0.6);
assert.equal(c0?.bound.rounds, 4);
assert.equal(c0?.round, null);
assert.deepEqual(c0?.candidates, []);
assert.equal(c0?.result, null);
const c1 = concordEvents.slice(0, 2).reduce(reduce, s).concord;
assert.equal(c1?.round, 0);
assert.equal(c1?.incumbent, "seed-case_officer");
assert.equal(c1?.bottleneck, "undercover");
assert.equal(c1?.candidates.length, 2);
// a later round adds its candidates to the pool and moves the incumbent; earlier scores stay available
const c2 = concordEvents.slice(0, 3).reduce(reduce, s).concord;
assert.equal(c2?.round, 1);
assert.equal(c2?.incumbent, "r1-undercover");
assert.equal(c2?.worst_off, 0.7);
assert.equal(c2?.bottleneck, null);
assert.deepEqual(c2?.candidates.map((c) => c.id), ["seed-undercover", "seed-case_officer", "r1-undercover"]);
assert.equal(c2?.result, null);
const done = concordEvents.reduce(reduce, s);
assert.equal(done.concord?.result?.outcome, "SUCCESS");
assert.deepEqual(done.concord?.result?.satisfaction, satisfaction);
assert.equal(done.concord?.round, 1); // the result keeps the last round's progress
// a candidate reported again replaces its earlier entry instead of duplicating it
const rescored = reduce(done, ev(104, "concord.round", { round: 1, incumbent: "r1-undercover", worst_off: 0.72, bottleneck: null, candidates: [{ ...repair, scores: { ...repair.scores, counsel: 0.72 } }] }) as never).concord;
assert.equal(rescored?.candidates.length, 3);
assert.equal(rescored?.candidates[2].scores.counsel, 0.72);
// rounds or a result without a start have nothing to attach to; replays are ignored
assert.equal(concordEvents.slice(1).reduce(reduce, initialCaseState).concord, null);
assert.deepEqual(concordEvents.reduce(reduce, done), done);
// a new run replaces the old one
const again = reduce(done, ev(105, "concord.started", { ...concordEvents[0].payload as object, run_id: "run-2" }) as never).concord;
assert.equal(again?.run_id, "run-2");
assert.equal(again?.result, null);
assert.deepEqual(again?.candidates, []);
console.log("caseState ok");
