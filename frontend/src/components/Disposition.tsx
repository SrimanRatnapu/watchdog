"use client";
import { AGENT_ORDER, AGENTS } from "@/lib/agents";
import type { CaseState, ConcordLive } from "@/lib/caseState";
import type { AgentName, CaseFile, ConcordAction, Disposition as DispositionT, Outcome } from "@/lib/types";
import { Icon } from "./Icon";

// How CONCORD settled the action when the agents still disagreed after the evidence review.
// Scores are 0..1; every bar carries its value as text, so colour is never the only signal.

const ACTION_LABEL: Record<ConcordAction, string> = {
  FILE: "Prepare a tip for human approval",
  REVIEW: "Send to a human reviewer",
  WATCHLIST: "Keep watching the seller",
  DISMISS: "Dismiss",
};

// What the unanimity rule on the final debate positions, without the closing call, would have done, as a clause.
const RULE_WOULD: Record<Outcome, string> = {
  FILE: "prepared a tip on this",
  CONTESTED: "sent this to a human as contested",
  WATCHLIST: "parked this on the watchlist",
  DISMISS: "dismissed this",
};

const f2 = (n: number) => n.toFixed(2);
const plan = (candidate: string) => candidate.replace(/^(FILE|REVIEW|WATCHLIST|DISMISS):\s*/i, "");
const actionOf = (candidate: string): ConcordAction | null => {
  const head = candidate.split(":", 1)[0].trim().toUpperCase();
  return head in ACTION_LABEL ? (head as ConcordAction) : null;
};
// The backend names a failed agent by its key ("counsel: model call failed ..."); show its label instead.
const readableReason = (reason: string) => {
  const a = AGENT_ORDER.find((k) => reason.startsWith(`${k}:`));
  return a ? `${AGENTS[a].label}${reason.slice(a.length)}` : reason;
};
const agentsOf = (scores: Partial<Record<AgentName, number>>) => AGENT_ORDER.filter((a) => scores[a] !== undefined);

function list(names: string[]) {
  return names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

// One horizontal bar per agent, a marker at the floor, the value in text beside it.
export function ScoreBars({ scores, floor, label }: { scores: Partial<Record<AgentName, number>>; floor: number; label: string }) {
  const agents = agentsOf(scores);
  if (agents.length === 0) return null;
  const at = `${Math.min(100, Math.max(0, floor * 100))}%`;
  return (
    <div role="group" aria-label={label} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1.5 sm:grid-cols-[minmax(5.5rem,auto)_1fr_minmax(4.5rem,auto)] sm:gap-y-2.5">
      <span aria-hidden className="hidden sm:block" />
      <span aria-hidden className="relative col-span-2 h-5 text-sm text-muted sm:col-span-1">
        <span className="absolute top-0 -translate-x-1/2 whitespace-nowrap" style={{ left: at }}>floor {f2(floor)}</span>
      </span>
      <span aria-hidden className="hidden sm:block" />
      {agents.map((a) => {
        const v = scores[a] ?? 0;
        const below = v < floor;
        const gap = floor - v;
        const desc = `${AGENTS[a].label}: ${f2(v)}, ${below ? `${f2(gap)} below the floor of ${f2(floor)}` : `at or above the floor of ${f2(floor)}`}`;
        // Narrow screens: name and value on one line, the bar full width under them. Wider: one row per agent.
        return (
          <div key={a} className="col-span-2 grid grid-cols-subgrid items-center gap-y-1 sm:col-span-3">
            <span className={`truncate font-semibold ${AGENTS[a].text}`}>{AGENTS[a].label}</span>
            <span className={`mono whitespace-nowrap text-right sm:col-start-3 sm:row-start-1 ${below ? "font-semibold text-red" : ""}`} aria-hidden>
              {f2(v)}{below && <span className="font-normal"> · {f2(gap)} under</span>}
            </span>
            <span role="meter" aria-label={desc} aria-valuemin={0} aria-valuemax={1} aria-valuenow={v} aria-valuetext={desc}
              className="relative col-span-2 row-start-2 h-3 border border-line bg-sunken sm:col-span-1 sm:col-start-2 sm:row-start-1">
              <span className="meter-fill absolute inset-y-0 left-0" style={{ width: `${Math.min(100, Math.max(0, v * 100))}%`, backgroundColor: AGENTS[a].cssVar }} />
              <span className="absolute -inset-y-1.5 w-0.5 -translate-x-1/2 bg-ink" style={{ left: at }} />
            </span>
          </div>
        );
      })}
    </div>
  );
}

function Frame({ children, live = false }: { children: React.ReactNode; live?: boolean }) {
  return (
    <section aria-label="How the action was decided" aria-live={live ? "polite" : undefined} className="rise flex flex-col gap-3 border-t-2 border-ink bg-surface px-5 py-4">
      <p className="flex flex-wrap items-center justify-between gap-2">
        <span className="rule-label">How the action was decided</span>
        <span className="serial">CONCORD</span>
      </p>
      {children}
    </section>
  );
}

function RuleLine({ rule, actual }: { rule: Outcome; actual: Outcome }) {
  if (rule === actual) return null;
  return <p className="text-muted [text-wrap:pretty]">The unanimity rule on the final debate positions, without the closing call, would have {RULE_WOULD[rule]}.</p>;
}

function Winner({ candidate, action, title }: { candidate: string; action: ConcordAction | null; title: string }) {
  return (
    <div className="flex flex-col gap-1 border-l-2 border-ink pl-3">
      <p className="text-muted">{title}</p>
      <p className="text-lg font-semibold leading-snug">{action ? ACTION_LABEL[action] : "Action not recognised"}</p>
      <p className="leading-snug [text-wrap:pretty]">{plan(candidate)}</p>
    </div>
  );
}

// A certified dismissal held back for a person: who ended the evidence review on file.
function GuardLine({ d, finals }: { d: DispositionT; finals?: CaseFile["final_positions"] }) {
  if (d.guard !== "dismiss_over_file_stance") return null;
  const names = (finals ?? []).filter((p) => p.stance === "file" && !p.abstained && p.agent in AGENTS).map((p) => AGENTS[p.agent].label);
  const who = names.length > 0 ? `${list(names)} ended` : "An agent ended";
  return <p className="font-semibold text-amber-ink [text-wrap:pretty]">CONCORD certified dismissal, but {who} the evidence review on file, so a person decides.</p>;
}

// The finished run, from the case file.
export function DispositionResult({ d, finals }: { d: DispositionT; finals?: CaseFile["final_positions"] }) {
  const below = Object.entries(d.shortfall).filter((e): e is [AgentName, number] => e[0] in AGENTS && typeof e[1] === "number")
    .sort((x, y) => y[1] - x[1]);
  const scoresLabel = `Each agent's satisfaction with the ${d.outcome === "SUCCESS" ? "chosen" : "closest"} option, floor ${f2(d.floor)}`;
  let headline: React.ReactNode;
  if (d.outcome === "SUCCESS" && d.report_status !== "confirmed") {
    headline = <>The CONCORD result was not confirmed by every agent, so this goes to a human</>;
  } else if (d.outcome === "SUCCESS") {
    headline = <>Certified by CONCORD: every agent at or above {f2(d.floor)}</>;
  } else if (d.outcome === "BEST_EFFORT" && below.length > 0) {
    const [first, ...rest] = below;
    headline = <>{AGENTS[first[0]].label} is {f2(first[1])} below the floor{rest.length > 0 && <> ({list(rest.map(([a, v]) => `${AGENTS[a].label} ${f2(v)}`))} below too)</>}, so this goes to a human</>;
  } else if (d.outcome === "BEST_EFFORT") {
    headline = <>No option cleared the floor of {f2(d.floor)} for every agent, so this goes to a human</>;
  } else {
    headline = <>CONCORD could not finish, so this goes to a human</>;
  }
  const ok = d.outcome === "SUCCESS" && d.report_status === "confirmed" && !d.guard;
  return (
    <Frame>
      <p className={`flex items-start gap-2.5 text-lg font-semibold leading-snug [text-wrap:pretty] ${ok ? "text-green" : "text-amber-ink"}`}>
        <span className="mt-0.5 shrink-0"><Icon name={ok ? "check" : "contested"} size={20} /></span>
        <span>{headline}</span>
      </p>
      <GuardLine d={d} finals={finals} />
      {d.outcome === "ABORTED" && d.reason && <p className="text-muted [text-wrap:pretty]">Why: {readableReason(d.reason)}</p>}
      {d.winner && <Winner candidate={d.winner.candidate} action={d.winner.action} title={d.outcome === "SUCCESS" ? "Chosen action" : "Closest option (not certified)"} />}
      <ScoreBars scores={d.satisfaction} floor={d.floor} label={scoresLabel} />
      <p className="mono text-muted">
        {d.rounds} of {d.bound.rounds} repair rounds · {d.candidates_count} of {d.bound.candidates} candidates · {d.model_calls} model calls
      </p>
      {d.report_status === "confirmed"
        ? <p className="flex items-center gap-2 text-green"><Icon name="check" size={16} />Each agent computed the result and the results match</p>
        : d.outcome !== "ABORTED" && <p className="text-muted">Results not confirmed across agents ({d.report_status})</p>}
      <RuleLine rule={d.rule_outcome} actual={d.case_outcome} />
    </Frame>
  );
}

// While the run is going: the round, the option ahead and how each agent rates it.
function DispositionLive({ c }: { c: ConcordLive }) {
  const ahead = c.candidates.find((x) => x.id === c.incumbent) ?? null;
  const shown = c.result?.winner ? { candidate: c.result.winner.candidate, scores: c.result.satisfaction } : ahead;
  const roundText = c.round === null ? "Agents are proposing options"
    : c.round === 0 ? `Opening proposals scored · ${c.candidates.length} of ${c.bound.candidates} candidates`
    : `Repair round ${c.round} of ${c.bound.rounds} · ${c.candidates.length} of ${c.bound.candidates} candidates`;
  const repairNext = !c.result && c.bottleneck && c.worst_off !== null && c.round !== null && c.round < c.bound.rounds && c.worst_off < c.floor;
  return (
    <Frame live>
      <p className="flex items-center gap-2.5 font-semibold">
        {!c.result && <span className="typing flex gap-1 text-muted" aria-hidden><span /><span /><span /></span>}
        {c.result ? "Action decided; writing up the case file" : "The agents still disagree, so they are scoring possible actions"}
      </p>
      <p className="mono text-muted" role="status">{roundText}</p>
      {shown && <Winner candidate={shown.candidate} action={actionOf(shown.candidate)} title={c.result ? "Result" : "Option ahead"} />}
      {shown && <ScoreBars scores={shown.scores} floor={c.floor} label={`Each agent's score for the ${c.result ? "result" : "option ahead"}, floor ${f2(c.floor)}`} />}
      {repairNext && c.bottleneck && c.worst_off !== null && (
        <p className="text-muted"><b className={AGENTS[c.bottleneck].text}>{AGENTS[c.bottleneck].label}</b> is lowest at {f2(c.worst_off)} and proposes a better option next.</p>
      )}
    </Frame>
  );
}

// When CONCORD did not run: one short line.
export function NoDisposition({ caseFile }: { caseFile: CaseFile }) {
  return (
    <p className="text-muted [text-wrap:pretty]">
      {caseFile.stop_reason === "unanimous" ? "All three agents agreed; no conflict to decide." : "Set by the published rule; CONCORD did not run on this case."}
    </p>
  );
}

// Case view: live progress while CONCORD runs, then the result from the case file.
export function DispositionPanel({ state }: { state: CaseState }) {
  const d = state.caseFile?.disposition;
  if (d) return <DispositionResult d={d} finals={state.caseFile?.final_positions} />;
  if (state.caseFile) return state.caseFile.stop_reason === "unanimous" ? null : <div className="px-5"><NoDisposition caseFile={state.caseFile} /></div>;
  if (state.concord) return <DispositionLive c={state.concord} />;
  return null;
}
