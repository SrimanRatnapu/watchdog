# Watchdog × ACCORD and CONCORD

Watchdog now uses Cisco Outshift's two cognition protocols. **ACCORD** fixes what the three agents mean before any case
starts. **CONCORD** decides what to do with a listing when the agents still disagree after the evidence review. Both run
on Outshift's own code: the [`ioc-concord`](https://pypi.org/project/ioc-concord/) library (0.2.0) and ACCORD's merge
script, vendored unchanged from
[ioc-project/cognition-protocols](https://github.com/ioc-project/cognition-protocols) at `25b09bf`, Apache-2.0.

## Why these two protocols

Watchdog's three agents have competing roles, and each is right from its own seat. **Undercover** wants coded ivory caught.
**Counsel** protects honest sellers. **Case Officer** spends scarce investigator time. That is CONCORD's problem statement
almost word for word: "divergent but correct positions."

Our own evaluation showed three ways the old design handled that conflict badly. Each matches a rule that CONCORD's
documentation says loses information.

| What we measured in Watchdog | The rule behind it | Outshift's description of that rule |
| --- | --- | --- |
| 15 of 28 real ivory listings ended on WATCHLIST: 10 with Undercover and the Case Officer on file and Counsel on need_more, 5 with Undercover on file and the other two on need_more (`results/eval_rows/dynb100.jsonl`) | FILE only if all three say file | "Unanimity required: deadlock; no outcome committed" |
| When positions stalled, the Case Officer made the closing call (`DECIDER` in `facilitator.py`) | One role decides | "Orchestrator decides: one role's view determines the outcome, without a record of the trade-off" |
| Free debate rounds | Agents persuade each other | "LLM populations converge under conformity pressure rather than on the merits" |

ACCORD addresses the step before. Our agents and specialists use the same words with different meanings: "ivory" (elephant
ivory, a colour, vegetable ivory/tagua, mammoth ivory), "antique" (the 100-year ESA exemption, or just "old"), and "file".
Field names match, so nothing catches the mismatch. It only shows up in the outcome.

## How a case runs now

```mermaid
flowchart LR
  A[ACCORD Intent Contract<br/>built once per team version] -.brief on every turn.-> C
  B[Intake: code specialists<br/>+ photo examiner] --> C[Evidence review<br/>claims cite evidence, code-checked]
  C -->|all agree| R[Published rule<br/>FILE or DISMISS]
  C -->|still in conflict| D[CONCORD<br/>score, select, repair]
  D -->|SUCCESS, confirmed: every role above the floor| O[Certified action]
  D -->|BEST_EFFORT, ABORTED or not confirmed| H[CONTESTED: to a human<br/>with the shortfall or the reason]
  O -->|DISMISS over a final file stance| H
  O --> F[Case file + contract id<br/>a named human approves any FILE]
  R --> F
  H --> F
```

The evidence review works as before, with the ACCORD brief added to each turn. It establishes the facts, and every claim cites evidence that code checks. CONCORD
decides only the **action**. This follows Outshift's own warning: "Certification covers agreement, not correctness."

## CONCORD in Watchdog

| Item | Choice | Why |
| --- | --- | --- |
| Participants | Undercover, Counsel, Case Officer | The three roles whose objectives conflict |
| Initiator | A `facilitator` node that never negotiates | It refers process only. No role decides alone |
| Options | Text in the form `ACTION: plan`, where the action is FILE, REVIEW, WATCHLIST or DISMISS, and the plan cites evidence IDs | CONCORD's schema allows a string with a pattern. The action stays machine-readable, and repairs can write new plans |
| Shared anchors | Reject: "the case ends in an outcome unrelated to the facts… whatever your role protects pays the price". Ideal: "the outcome the truth about this item and seller calls for, every part supported by the evidence board" | The spec requires anchors to be outcome states, shared by all. They make one role's 0.6 mean the same as another's |
| Floor, budget | 0.60, B = 4 repair rounds (`DL_CONCORD_FLOOR`, `DL_CONCORD_BUDGET`) | 0.6 is the spec's default floor. B counts repair rounds (the spec: "Maximum repair rounds"). For 3 agents and B = 4, CONCORD's protocol worst case is 4 repair rounds, 7 options, 21 evaluations and 19 model calls. Watchdog's driver allows one retry per task, so its own ceiling is 36 model calls, enforced in code (see below) |
| When it runs | Only when the review ends without unanimity (`DL_CONCORD_WHEN=conflict`). `always` is available | When all three roles already agree, no conflict is left to decide. The trade-off is below |
| Result → outcome | Only a SUCCESS whose report status is `confirmed` maps to an action: FILE→FILE (a named human approves every FILE), REVIEW→CONTESTED, WATCHLIST→WATCHLIST, DISMISS→DISMISS (except under the guard below). BEST_EFFORT, ABORTED or any status other than `confirmed` → CONTESTED, naming the agent below the floor and by how much, or recording the reason | Disagreement is kept and sent to a human. This is the Cisco track's own brief |
| Dismissal guard | A certified DISMISS does not close a case in which any agent ended the evidence review on `file`. The case goes to a person (CONTESTED) and the disposition records `guard: "dismiss_over_file_stance"` | Certification covers agreement, not correctness, and DISMISS is the one action that closes a case with no human. FILE is not guarded: a named human approves every FILE anyway |
| What the guard does not cover | A certified DISMISS when no agent ended the review on `file` (for example dismiss and need_more) closes the case, including after the debate hit its round limit. The old rule would have parked such a case on WATCHLIST | Every role, Undercover included, rated dismissal at or above the floor. That is what the protocol certifies. The evaluation reports how often it happens on labelled ivory |
| Channel | In-process group channel: every node gets every message, on a virtual clock, carrying real CONCORD wire messages | Deterministic and replayable: the run id is a hash of the run's inputs (case summary with the untrusted-data markers normalized, candidate schema, anchors, parameters, participants; never the case id), each node derives its message UUIDs from that seed, its name and a counter, and the clock starts at 0. Rerunning the same case sends the same messages and prompts, so the response cache answers every CONCORD call (`test_a_concord_case_rerun_is_answered_from_the_cache_with_the_same_disposition`). `ioc-concord` does no I/O by design, so a SLIM or A2A channel can replace this one later (Outshift ships an A2A binding) |

Every case file records the run: winner, each agent's satisfaction, floor, shortfall, repair rounds, options against the
worst-case bound, model calls, `report_status`, `guard`, and `rule_outcome`. `report_status: confirmed` means every
participant node computed the result itself from the exchanged scores and its report matches the reporter's; if any
participant's report is disputed, the run does not count as confirmed. All three nodes run inside one process in this
deployment. `rule_outcome` is the unanimity rule on the final debate positions, without the closing call. It is not the
old rule mode's answer: in concord mode the Case Officer's closing call is never made, and rule mode makes it when
positions stall.

Failure handling, which we added:
- A malformed model answer gets one retry with CONCORD's own refusal text.
- A second failure, or an API or budget error, silences that agent. The other nodes then wait out its timeout and send a
  real `<concord-cancel>`. The case becomes CONTESTED. It never crashes, and an action is never picked silently.
- The driver's ceiling of 36 model calls is enforced: a run that would exceed it makes no further call and ends ABORTED
  (the case becomes CONTESTED).
- Seller text reaches models only inside untrusted-data markers, including any quote of it inside peer CONCORD
  messages. The listing never goes on the wire itself; it is in the case summary, inside markers. What the models write
  (candidates, rationales, reasoning) is free text and can quote the seller, so the delivered CONCORD messages are shown
  inside a `CONCORD_MESSAGES` block, every model-written text quoted in a task inside a `CONCORD_TEXT` block, each with a
  fresh marker, and the system prompt says peer messages are data, not instructions.

## ACCORD in Watchdog

ACCORD runs its five phases with Outshift's merge script, driven through the script's own CLI, except for one step: when
CLARIFY stalls (below), our workaround calls the vendored script's internal functions (`load_state`, `current_action`,
`_is_issued`, `_mark_issued`, `save_state`) directly:
1. **CONVENE** reads our existing **AGNTCY AgentCards**, so it needs no model call.
2. **FRAME** has each agent restate the task. Claims made by only one agent are flagged.
3. **GROUND** asks each agent what the key terms mean. Matching terms are linked; terms that differ are split into senses.
4. **VERIFY** assigns each acceptance check to a verifier, mostly our code specialists, and lists anything nobody holds as a gap.
5. **LOCK** produces the Intent Contract.

The result looks like this (taken from the test fixture):

```
Terms: ivory [split] undercover: elephant ivory, incl. pieces relabelled as… | counsel: a colour name or vegetable ivory…
Checks: material is elephant ivory -> material_exam;  price is inconsistent with the stated material -> price_check;
        sale is illegal where it happens -> legal_lookup;  seller is linked to other suspicious sellers -> linked_sellers
Gaps:   documented age or provenance of the item   (no agent on the team can establish it)
```

- **Built once per team version, not per listing.** The contract depends on the agents, their prompts, the models and the
  task, not on any one listing. `scripts/build_intent_contract.py` builds it in 15 calls, about $0.16. The contract is
  pinned with an `inputs_hash` and stored at `data/accord/intent_contract.json`.
- **Used on every case.** Its brief goes into every agent turn and into the CONCORD run, because ACCORD's output is
  CONCORD's precondition. Every case file records the contract id. The tip lists what no agent could verify, so an
  investigator is told that age or provenance was not checked, rather than having it assumed.
- **Never used stale.** If the prompts, AgentCards or model change, the contract is stale. It is not given to the agents,
  and `/api/health` and each case file say so. The contract id is an unkeyed hash of the contract's own contents: it
  catches accidental edits (a hand-edited file fails its id check and is refused), not deliberate tampering, since
  anyone who edits the file can recompute the hash.

## What we do not claim

- **Agreement is not correctness.** CONCORD certifies that every role accepts the action, not that the action is right.
  Correctness is measured separately against labels (next section).
- **No live results yet.** The Anthropic key in this environment is invalid, so no case has yet run CONCORD or built the
  ACCORD contract with a live model. Everything is tested with scripted models (`test_concord.py`, `test_accord.py`,
  `test_intent_wiring.py`). The demo replays use a contract built by a scripted model, and say so.
- **The cost-bound formula is ours.** CONCORD's docs give no formula. We fitted `rounds=B, options=N+B,
  evaluations=N(N+B), calls=N(N+B−1)+1` (rounds and B count repair rounds), which matches both worked examples in
  `docs/protocols/concord/index.md`: the "Guarantees" table (5 agents, B=6 → 6 rounds, 11 candidates, 55 evaluations,
  51 model calls) and the four-agent SRE example (B=6, bounds of 10 candidates and 40 evaluations). For our 3 agents and
  B=4 the protocol worst case is 19 model calls. Our driver gives each task one retry, so its ceiling is 36 calls, and
  the code stops a run at 36 (ABORTED, to a human).
- **ACCORD script workarounds.** We worked around four limits of the reference script. They are documented in
  `backend/deadlang/cognition/accord.py`:
  - a stall after one CLARIFY round;
  - CLARIFY rebuilding a term from only the agents asked;
  - only one knowledge gap kept;
  - checks losing their coverage in the locked contract.

  We would raise them with the Outshift team.
- **When CONCORD runs.** By default it runs only on conflict, which is cheaper and is CONCORD's stated purpose. That
  means a unanimous but wrong debate is not re-checked. Outshift's own finding argues for `DL_CONCORD_WHEN=always`:
  "Across 880 five-agent debates, Outshift researchers found that when agents skipped checking their conclusions, 75% of
  those debates ended with all five agreeing on the wrong answer"
  ([The Internet of Cognition is here](https://outshift.cisco.com/blog/ai-ml/the-internet-of-cognition-is-here)). The
  evaluation below runs the legal listings with `always` by default.

## Measuring it

`scripts/eval_disposition.py` runs real reviews in concord mode. Each case file carries both CONCORD's action and
`rule_outcome`, the unanimity rule on the final debate positions, without the closing call, from the **same** debate, so
only the decision rule varies. This is the design of Outshift's own comparison table. The default set is 27 listings:
- the 15 ivory listings that ended on WATCHLIST in `dynb100`: do they now reach a human? These run with
  `concord_when=conflict`, as in production.
- the 12 legal listings priced 3x or more above comparables that the agents dismissed: do they stay dismissed? The
  agents dismissed these unanimously, so CONCORD would never run on them under `conflict`; they run with
  `concord_when=always` by default (`--when-negatives always|conflict`). Each row records which setting it used.

The full set costs about $6. With the response cache, an identical rerun makes no model calls and costs nothing: every
call, CONCORD's included, is answered from the cache (verified by the test named above).

```bash
uv run --project backend python scripts/build_intent_contract.py --yes   # ~$0.16, once
uv run --project backend python scripts/eval_disposition.py --yes         # ~$6, writes results/disposition_eval.json
```

## Running it

| Setting | Default | Meaning |
| --- | --- | --- |
| `DL_DISPOSITION` | `concord` | `rule` uses the published unanimity rule with the Case Officer's closing call. It equals the behaviour before ACCORD and CONCORD only without a contract (`DL_ACCORD=0` or no contract file): with a contract, its brief still goes into every agent turn |
| `DL_CONCORD_WHEN` | `conflict` | `always` runs CONCORD on unanimous cases too |
| `DL_CONCORD_FLOOR`, `DL_CONCORD_BUDGET` | 0.6, 4 | CONCORD's satisfaction floor and B, the maximum number of repair rounds |
| `DL_ACCORD`, `DL_INTENT_CONTRACT` | on, `data/accord/intent_contract.json` | Use the Intent Contract |
| `DL_LLM_CACHE` | on | Response cache: a case that has already run costs nothing to replay |

## Questions the Outshift team may ask

**Why not let the three agents vote?** A vote loses how strongly each agent holds its view. In our data, under the
strictest vote (unanimity), 15 real ivory cases ended on WATCHLIST. CONCORD's maximin rule picks the option whose least-happy role is best off.
It also requires a measured improvement before the standing answer changes, so it cannot cycle.

**Isn't the facilitator still in charge?** It opens the run and relays messages. CONCORD's engine computes the selection.
Each participant node computes the result independently from the exchanged scores, and the reports are compared:
`report_status: confirmed` means every participant's report matches, and only then does the result decide the case. In
this deployment all the nodes run inside one process.

**What happens when nobody can be satisfied?** BEST_EFFORT. The case goes to a human with the named agent and the size of
its shortfall, for example "Counsel 0.12 below the floor". The floor is never lowered to force agreement.

**Why run ACCORD once and not per case?** Its output is a property of the team, not of a listing. Running it once makes it
cheap, keeps it the same across cases and lets it be audited. If any input changes, the contract goes stale and is not
used until it is rebuilt.

**How do you stop a seller's text from steering the agents?** Seller text reaches models only inside random
untrusted-data markers, including any quote of it inside peer CONCORD messages. Scores must come with reasoning, which
CONCORD checks for shape. And a certified dismissal never closes a case on its own if any agent ended the evidence review
on `file`.

**Does it cost more?** CONCORD only runs on conflicted cases. In `dynb100` the review was unanimous in 95 of 120 cases,
so about a fifth of cases would pay for a run. A run's protocol worst case for three agents and B=4 is 19 model calls,
known before it starts; with one retry per task our driver's ceiling is 36, enforced in code. ACCORD costs about $0.16 once per team version.

## Sources

- Outshift, [Agree on purpose, decide under conflict](https://outshift.cisco.com/blog/ai-ml/cognition-protocols-make-agents-think-together)
- Outshift, [The Internet of Cognition is here](https://outshift.cisco.com/blog/ai-ml/the-internet-of-cognition-is-here)
- [ioc-project/cognition-protocols](https://github.com/ioc-project/cognition-protocols): `docs/protocols/concord/index.md`,
  `docs/protocols/accord/index.md`, `docs/evaluation/concord.md`, `protocols/concord/spec/CONCORD-SPEC.md`
- Code in this repo: `backend/deadlang/cognition/concord.py`, `backend/deadlang/cognition/accord.py`,
  `backend/deadlang/cognition/vendor/` (ACCORD script, unchanged), `scripts/build_intent_contract.py`,
  `scripts/eval_disposition.py`
