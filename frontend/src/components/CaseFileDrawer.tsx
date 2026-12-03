"use client";
import { AGENT_ORDER, AGENTS, OUTCOME_LABEL, STANCE_LABEL } from "@/lib/agents";
import type { CaseFile, Evidence } from "@/lib/types";
import { DispositionResult, NoDisposition } from "./Disposition";
import { Drawer } from "./Drawer";
import { EvidenceChip } from "./EvidenceChip";
import { Icon } from "./Icon";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="font-semibold">{title}</h3>
      {children}
    </section>
  );
}

// ACCORD: the shared Intent Contract the three agents reviewed under, and what no agent could establish.
function SharedIntent({ caseFile }: { caseFile: CaseFile }) {
  const id = caseFile.intent_contract_id;
  const gaps = caseFile.intent_gaps ?? [];
  return (
    <Section title="Shared intent">
      {!id ? <p className="text-muted">No shared intent contract recorded for this case.</p> : <>
        <p>ACCORD contract <span className="mono font-mono font-semibold" title={id}>{id.slice(0, 12)}</span></p>
        {caseFile.intent_stale && (
          <p role="note" className="flex items-start gap-2.5 border-l-2 border-amber-ink bg-amber-tint px-3 py-2 text-amber-ink">
            <span className="mt-0.5 shrink-0"><Icon name="system_notice" size={16} /></span>
            <span><b>Out of date.</b> The team&rsquo;s prompts, agent cards or model changed after this contract was built, so it was not given to the agents for this review.</span>
          </p>
        )}
        {gaps.length > 0 && <div className="flex flex-col gap-1">
          <p className="text-muted">Not established by this review (no agent can verify it):</p>
          <ul className="list-disc pl-5">{gaps.map((g, i) => <li key={i}>{g}</li>)}</ul>
        </div>}
      </>}
    </Section>
  );
}

export function CaseFileDrawer({ caseFile, evidence, open, onClose, onOpenEvidence }: { caseFile: CaseFile | null; evidence: Record<string, Evidence>; open: boolean; onClose: () => void; onOpenEvidence: (id: string) => void }) {
  return (
    <Drawer open={open && !!caseFile} title={caseFile ? `Case file · ${OUTCOME_LABEL[caseFile.outcome]}` : "Case file"} onClose={onClose}>
      {caseFile && (
        <div className="flex flex-col gap-6">
          <p className="-mx-5 -mt-5 bg-ink px-5 py-3 text-surface">Draft notice. Not sent.</p>

          {caseFile.disposition
            ? <div className="-mx-5"><DispositionResult d={caseFile.disposition} finals={caseFile.final_positions} /></div>
            : <Section title="How the action was decided"><NoDisposition caseFile={caseFile} /></Section>}

          {caseFile.tip_draft && (
            <Section title="Tip draft">
              <pre className="font-mono whitespace-pre-wrap rounded-none border border-line bg-sunken p-3 leading-relaxed">{caseFile.tip_draft}</pre>
            </Section>
          )}

          <Section title="Final positions">
            <ul className="flex flex-col gap-2">
              {AGENT_ORDER.map((a) => {
                const p = caseFile.final_positions.find((x) => x.agent === a);
                if (!p) return null;
                return (
                  <li key={a} className="flex flex-col gap-1">
                    <span className="flex items-center gap-2">
                      <span className={`font-semibold ${AGENTS[a].text}`}>{AGENTS[a].label}</span>
                      {STANCE_LABEL[p.stance]} <span className="text-muted">· {Math.round(p.confidence * 100)}% sure</span>
                    </span>
                    {p.claims.map((c, i) => (
                      <span key={i} className="text-muted">
                        {c.text}{" "}
                        {c.evidence_ids.map((id) => <EvidenceChip key={id} evidence={evidence[id]} onOpen={onOpenEvidence} />)}
                      </span>
                    ))}
                  </li>
                );
              })}
            </ul>
          </Section>

          <Section title="Legal basis">
            {caseFile.legal_basis.length ? (
              <ul className="list-disc pl-5">{caseFile.legal_basis.map((l, i) => <li key={i}>{l}</li>)}</ul>
            ) : <p className="text-muted">None recorded.</p>}
          </Section>

          <Section title="Linked sellers">
            {caseFile.linked_seller_ids.length ? (
              <p className="flex flex-wrap gap-1.5">{caseFile.linked_seller_ids.map((s) => <span key={s} className="rounded bg-sunken px-1.5">{s}</span>)}</p>
            ) : <p className="text-muted">None found.</p>}
          </Section>

          <SharedIntent caseFile={caseFile} />
        </div>
      )}
    </Drawer>
  );
}
