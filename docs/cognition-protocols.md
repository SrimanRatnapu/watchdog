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
| 15 of 28 real ivory listings were parked on WATCHLIST, because one agent said "need more" (`results/eval_rows/dynb100.jsonl`) | FILE only if all three say file | "Unanimity required: deadlock; no outcome committed" |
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
  D -->|SUCCESS: every role above the floor| O[Certified action]
  D -->|BEST_EFFORT: named agent short| H[CONTESTED: to a human<br/>with the shortfall]
  O --> F[Case file + contract id<br/>a named human approves any FILE]
  R --> F
  H --> F
```

The evidence review is unchanged. It establishes the facts, and every claim cites evidence that code checks. CONCORD
decides only the **action**. This follows Outshift's own warning: "Certification covers agreement, not correctness."

## CONCORD in Watchdog

| Item | Choice | Why |
| --- | --- | --- |
| Participants | Undercover, Counsel, Case Officer | The three roles whose objectives conflict |
| Initiator | A `facilitator` node that never negotiates | It refers process only. No role decides alone |
| Options | Text in the form `ACTION: plan`, where the action is FILE, REVIEW, WATCHLIST or DISMISS, and the plan cites evidence IDs | CONCORD's schema allows a string with a pattern. The action stays machine-readable, and repairs can write new plans |
| Shared anchors | Reject: "the case ends in an outcome unrelated to the facts… whatever your role protects pays the price". Ideal: "the outcome the truth about this item and seller calls for, every part supported by the evidence board" | The spec requires anchors to be outcome states, shared by all. They make one role's 0.6 mean the same as another's |
| Floor, budget | 0.60, 4 rounds (`DL_CONCORD_FLOOR`, `DL_CONCORD_BUDGET`) | Outshift's default floor. A budget of 4 bounds the worst case at 4 rounds, 7 options, 21 evaluations and 19 model calls |
| When it runs | Only when the review ends without unanimity (`DL_CONCORD_WHEN=conflict`). `always` is available | When all three roles already agree, no conflict is left to decide. The trade-off is below |
| Result → outcome | FILE→FILE (a human still approves), REVIEW→CONTESTED, WATCHLIST→WATCHLIST, DISMISS→DISMISS. BEST_EFFORT or ABORTED → CONTESTED, naming the agent below the floor and by how much | Disagreement is kept and sent to a human. This is the Cisco track's own brief |
| Channel | In-process group channel: every node gets every message, on a virtual clock, carrying real CONCORD wire messages | Deterministic and replayable. `ioc-concord` does no I/O by design, so a SLIM or A2A channel can replace this one later (Outshift ships an A2A binding) |

Every case file records the run: winner, each agent's satisfaction, floor, shortfall, rounds, options against the
worst-case bound, model calls, `report_status` (`confirmed` means the agents' results were compared and match), and
`rule_outcome`, the old rule's answer for the same review.

Failure handling, which we added:
- A malformed model answer gets one retry with CONCORD's own refusal text.
- A second failure, or an API or budget error, silences that agent. The other nodes then wait out its timeout and send a
  real `<concord-cancel>`. The case becomes CONTESTED. It never crashes, and an action is never picked silently.
- Seller text never goes on the CONCORD wire. It only appears in the case summary inside Watchdog's untrusted-data markers.

## ACCORD in Watchdog

ACCORD runs its five phases with Outshift's merge script, driven through the script's own CLI:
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
  and `/api/health` and each case file say so. A contract edited by hand fails its id check and is refused.

## What we do not claim

- **Agreement is not correctness.** CONCORD certifies that every role accepts the action, not that the action is right.
  Correctness is measured separately against labels (next section).
- **No live results yet.** The Anthropic key in this environment is invalid, so no case has yet run CONCORD or built the
  ACCORD contract with a live model. Everything is tested with scripted models (`test_concord.py`, `test_accord.py`,
  `test_intent_wiring.py`). The demo replays use a contract built by a scripted model, and say so.
- **The cost-bound formula is ours.** CONCORD's docs give one worked example and no formula (5 agents, B=6 → 6 rounds,
  11 options, 55 evaluations, 51 calls). We fitted `rounds=B, options=N+B, evaluations=N(N+B), calls=N(N+B−1)+1`, which
  matches it. We also record our driver's own ceiling of 36 calls, which includes one retry per task.
- **ACCORD script workarounds.** We worked around four limits of the reference script. They are documented in
  `backend/deadlang/cognition/accord.py`:
  - a stall after one CLARIFY round;
  - CLARIFY rebuilding a term from only the agents asked;
  - only one knowledge gap kept;
  - checks losing their coverage in the locked contract.

  We would raise them with the Outshift team.
- **When CONCORD runs.** By default it runs only on conflict, which is cheaper and is CONCORD's stated purpose. That
  means a unanimous but wrong debate is not re-checked. Outshift's ChatDev finding (75% false consensus) argues for
  `DL_CONCORD_WHEN=always`. The evaluation below can measure both settings.

## Measuring it

`scripts/eval_disposition.py` runs real reviews in concord mode. Each case file carries both CONCORD's action and the old
rule's answer from the **same** debate, so only the decision rule varies. This is the design of Outshift's own comparison
table. The default set is 27 listings:
- the 15 ivory listings the old rule parked on WATCHLIST: do they now reach a human?
- the 12 legal listings priced 3x or more above comparables that the agents dismissed: do they stay dismissed?

The full set costs about $6. With the response cache, reruns cost nothing.

```bash
uv run --project backend python scripts/build_intent_contract.py --yes   # ~$0.16, once
uv run --project backend python scripts/eval_disposition.py --yes         # ~$6, writes results/disposition_eval.json
```

## Running it

| Setting | Default | Meaning |
| --- | --- | --- |
| `DL_DISPOSITION` | `concord` | `rule` restores the published unanimity rule with the Case Officer's closing call |
| `DL_CONCORD_WHEN` | `conflict` | `always` runs CONCORD on unanimous cases too |
| `DL_CONCORD_FLOOR`, `DL_CONCORD_BUDGET` | 0.6, 4 | CONCORD's satisfaction floor and round budget |
| `DL_ACCORD`, `DL_INTENT_CONTRACT` | on, `data/accord/intent_contract.json` | Use the Intent Contract |
| `DL_LLM_CACHE` | on | Response cache: a case that has already run costs nothing to replay |

## Questions the Outshift team may ask

**Why not let the three agents vote?** A vote loses how strongly each agent holds its view. In our data, the strictest
vote (unanimity) parked 15 real ivory cases. CONCORD's maximin rule picks the option whose least-happy role is best off.
It also requires a measured improvement before the standing answer changes, so it cannot cycle.

**Isn't the facilitator still in charge?** It opens the run and relays messages. CONCORD's engine computes the selection,
and every agent checks the result: `report_status: confirmed` means their reports match.

**What happens when nobody can be satisfied?** BEST_EFFORT. The case goes to a human with the named agent and the size of
its shortfall, for example "Counsel 0.12 below the floor". The floor is never lowered to force agreement.

**Why run ACCORD once and not per case?** Its output is a property of the team, not of a listing. Running it once makes it
cheap, keeps it the same across cases and lets it be audited. If any input changes, the contract goes stale and is not
used until it is rebuilt.

**How do you stop a seller's text from steering the agents?** Seller text only reaches models inside random untrusted-data
markers, and it never enters CONCORD messages. Scores must come with reasoning, which CONCORD checks for shape.

**Does it cost more?** CONCORD only runs on conflicted cases. In `dynb100` the review was unanimous in 95 of 120 cases,
so about a fifth of cases would pay for a run. A run's worst case for three agents is 19 model calls, known before it
starts. ACCORD costs about $0.16 once per team version.

## Sources

- Outshift, [Agree on purpose, decide under conflict](https://outshift.cisco.com/blog/ai-ml/cognition-protocols-make-agents-think-together)
- [ioc-project/cognition-protocols](https://github.com/ioc-project/cognition-protocols): `docs/protocols/concord/index.md`,
  `docs/protocols/accord/index.md`, `docs/evaluation/concord.md`, `protocols/concord/spec/CONCORD-SPEC.md`
- Code in this repo: `backend/deadlang/cognition/concord.py`, `backend/deadlang/cognition/accord.py`,
  `backend/deadlang/cognition/vendor/` (ACCORD script, unchanged), `scripts/build_intent_contract.py`,
  `scripts/eval_disposition.py`
