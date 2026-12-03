"""ACCORD Intent Contract: the team's shared meanings, checks and gaps, built once per team version.

The contract depends on the team (roster, prompts, model) and the task type, not on one listing, so it is
built once with real model calls (scripts/build_intent_contract.py), stored at data/accord/intent_contract.json,
and pinned by `inputs_hash`. At case time `load_contract` + `is_stale` decide whether it may be used, and
`contract_brief` is what each deliberating agent sees.

The merges are not ours: they run in the vendored ACCORD script (vendor/accord_initiator.py, see VENDORED.md)
through its self-driving CLI (`init --task`, then one `handle` per reply). This module only answers the
script's requests: the three deliberators through llm.call_json, the code specialists and every CONVENE card
deterministically from the AgentCards.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import logging
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Optional

from pydantic import BaseModel, Field

from deadlang import config, fileio, llm
from deadlang.agntcy.cards import ALL_AGENT_NAMES, DELIBERATOR_NAMES, card_for, card_tags

log = logging.getLogger(__name__)

SCRIPT = Path(__file__).parent / "vendor" / "accord_initiator.py"
SOURCE_REPO = "https://github.com/ioc-project/cognition-protocols"
SOURCE_COMMIT = "25b09bfbbeda08e91ffad28e8b0480c82f88ded9"
PROMPTS = Path(__file__).resolve().parent.parent / "deliberation" / "prompts"
DEFAULT_PATH = config.DATA_DIR / "accord" / "intent_contract.json"

PARTICIPANTS = ["undercover", "counsel", "case_officer"]

# Words the agents and specialists use with different meanings, each a known source of talking past each other:
#   ivory          elephant ivory vs "ivory" as a colour vs vegetable ivory (tagua) vs mammoth ivory
#   bone           the legal material vs the label most often used to hide ivory
#   antique        the 100-year legal exemption vs "old" as a selling word
#   price_ratio    against what baseline: the stated material, or ivory prices
#   coded_listing  what counts as code: a colour word, a price, a photo pattern
#   seller_network linked accounts (photos, wording) vs the seller's own inventory
#   file, review   the two actions agents argue about: to whom a case goes, and who looks at it
KEY_TERMS = ["ivory", "bone", "antique", "price_ratio", "coded_listing", "seller_network", "file", "review"]

TASK = ("Review one suspicious online marketplace listing that may be elephant ivory sold under a legal-material "
        "label such as bone, resin or antique. Evidence comes from specialists: price_check, seller_inventory, "
        "linked_sellers, legal_lookup, material_exam and translation. Choose one action: file it for human "
        "investigators, send it to a human as contested, put it on a watchlist, or dismiss it. Investigator time "
        "is scarce and honest sellers must not be accused falsely.")

# What the task needs known. The last item is held by no running agent (provenance_check is a situational
# card nobody has built), so ACCORD records it as a gap.
REQUIRED_KNOWLEDGE = [
    "what material the item in the photos is",
    "the price ratio against comparable sold items of the stated material",
    "the trade rules for the material where the item ships from",
    "other seller accounts that reuse the same photos or wording",
    "the seller's other and removed listings",
    "the English meaning of any non-English listing text",
    "what a buyer would pay for the item if it were ivory",
    "the innocent explanations common for this kind of item",
    "how much investigator time the team has and what it can act on",
    "documented age or provenance of the item",
]

OBJECTIVE_CLAUSES = [
    "material is elephant ivory",
    "price is inconsistent with the stated material",
    "sale is illegal where it happens",
    "seller is linked to other suspicious sellers",
    "item qualifies for an antique exemption",
]

# Code and model specialists answer VERIFY from their cards, without a model call: (holds, [(criterion, covers)]).
SPECIALIST_VERIFY: dict[str, tuple[list[str], list[tuple[str, list[str]]]]] = {
    "material_exam": (["what material the item in the photos is"],
                      [("photos show elephant ivory features such as Schreger lines", ["material is elephant ivory"])]),
    "price_check": (["the price ratio against comparable sold items of the stated material"],
                    [("price ratio far above comparable items of the stated material",
                      ["price is inconsistent with the stated material"])]),
    "legal_lookup": (["the trade rules for the material where the item ships from"],
                     [("trade rules ban this material where the item ships from", ["sale is illegal where it happens"])]),
    "linked_sellers": (["other seller accounts that reuse the same photos or wording"],
                       [("other sellers reuse this listing's photos or wording",
                         ["seller is linked to other suspicious sellers"])]),
    "seller_inventory": (["the seller's other and removed listings"],
                         [("seller's other listings repeat the same pattern",
                           ["seller is linked to other suspicious sellers"])]),
    "translation": (["the English meaning of any non-English listing text"], []),
}

ACCORD_SYSTEM = """# This message is an ACCORD step, not a case review
Before any listing is reviewed, your team (Undercover, Counsel and the Case Officer, with code and model \
specialists that produce evidence) runs ACCORD once: a protocol that records what the task is, what the key \
words mean to each of you, who knows what, and how each part of the goal will be checked. A script merges \
everyone's answers; nobody negotiates or votes.
- Answer only the request in the user message, from your own role.
- Report what you actually mean and know. Do not adopt another agent's wording or a textbook definition to look \
aligned: differences are what this step exists to find.
- There is no listing and no evidence board here. Do not invent facts about any listing.
- Copy the request's first line (it starts with <accord-delivery) exactly into `delivery`.
- Be brief: every text is one short sentence or phrase."""

PHASE_GUIDE = {
    "frame": ("FRAME: restate the task as at most 6 atoms that matter for your role, each typed objective, "
              "constraint, assumption, sub_goal or deliverable. If YOUR_PREVIOUS_ATOMS is present, your list "
              "replaces it: keep, rewrite or delete; keep a fact only you know."),
    "ground": ("GROUND: for every term in KEY_TERMS give your own working meaning or unit as you use it in this "
               "task, in one phrase, even if you expect the others to mean something else."),
    "clarify": ("CLARIFY: for each term named in AMBIGUOUS_PAIR give a fuller definition with a concrete example "
                "(`extended_definition`) and when you use this meaning rather than the other one "
                "(`distinguishing_context`). This is more grounding, not an argument."),
    "verify": ("VERIFY: in `holds` copy, word for word, at most 3 items from REQUIRED_KNOWLEDGE that you know "
               "yourself without asking a specialist. In `checks` propose at most 2 acceptance checks of 15 words "
               "or fewer that you could apply, each covering clauses copied from OBJECTIVE_CLAUSES. Specialists "
               "answer for their own evidence; claim only what your role really holds."),
}
SCHEMA_NAMES = {"frame": "accord_frame", "ground": "accord_ground", "clarify": "accord_clarify",
                "verify": "accord_verify"}
MAX_TOKENS = 1500
MAX_STEPS = 12                      # phase rounds; a normal run takes 6 (convene, frame x2, ground, clarify, verify)
BRIEF_LIMIT = 1500
BRIEF_ID_RE = re.compile(r"^Contract ([0-9a-f]{12})")

CallJson = Callable[..., Awaitable[dict]]


class AccordBuildError(RuntimeError):
    """The ACCORD run could not finish: a reply was refused twice, or the script stopped."""


# ---------------- the contract ----------------

class Sense(BaseModel):
    agents: list[str]
    definition: str


class Term(BaseModel):
    term: str
    status: Literal["agreed", "split"]     # split: the agents mean different things by it
    senses: list[Sense]


class Criterion(BaseModel):
    clause: str                     # the objective clause this check discharges
    criterion: str
    verifier: str                   # roster id that runs the check
    covers: list[str] = Field(default_factory=list)


class Gap(BaseModel):
    kind: Literal["knowledge", "unverified_clause"]
    item: str


class Objective(BaseModel):
    criteria: list[Criterion]
    owners: dict[str, str]          # required knowledge -> who holds it


class Source(BaseModel):
    repo: str = SOURCE_REPO
    commit: str = SOURCE_COMMIT
    script: str = "protocols/accord/skills/accord-initiator/scripts/accord_initiator.py"
    script_sha256: str
    model: str


class IntentContract(BaseModel):
    contract_id: str                # sha256 of the canonical JSON of everything below except created_at
    created_at: str
    inputs_hash: str
    source: Source
    participants: list[str]
    roster: list[dict[str, Any]]
    frame: list[dict[str, Any]]
    glossary: list[Term]
    objective: Objective
    gaps: list[Gap]
    flags: list[str]
    locked: dict[str, Any]          # the script's locked contract, unchanged

    @property
    def short_id(self) -> str:
        return self.contract_id[:12]


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


def compute_contract_id(contract: IntentContract | dict) -> str:
    body = contract.model_dump(mode="json") if isinstance(contract, IntentContract) else dict(contract)
    body.pop("contract_id", None)
    body.pop("created_at", None)
    return _sha(_canonical(body))


# ---------------- inputs and staleness ----------------

def _card_spec(name: str) -> dict:
    card = card_for(name)
    return {"name": name, "description": card.description, "skill": card.skills[0].description,
            "tags": card_tags(card)}


def inputs_hash(model: Optional[str] = None) -> str:
    """Everything the contract depends on: prompts, cards, terms, clauses, task, model, and the script itself."""
    prompt_files = [f"{a}.md" for a in PARTICIPANTS] + ["shared_rules.md"]
    inputs = {
        "prompts": {f: _sha((PROMPTS / f).read_text()) for f in prompt_files},
        "accord_system": ACCORD_SYSTEM, "phase_guide": PHASE_GUIDE,
        "cards": [_card_spec(n) for n in ALL_AGENT_NAMES],
        "key_terms": KEY_TERMS, "required_knowledge": REQUIRED_KNOWLEDGE,
        "objective_clauses": OBJECTIVE_CLAUSES, "specialist_verify": SPECIALIST_VERIFY, "task": TASK,
        "model": model or config.MODEL_STRONG, "script_sha256": _sha(SCRIPT.read_bytes()),
    }
    return _sha(_canonical(inputs))


def is_stale(contract: IntentContract) -> bool:
    """True when any input changed since the build, including the team's current model."""
    return contract.inputs_hash != inputs_hash()


def load_contract(path: Path | str = DEFAULT_PATH) -> IntentContract | None:
    """The stored contract, or None if there is none. A file that does not match its own id is an error."""
    path = Path(path)
    if not path.exists():
        return None
    contract = IntentContract.model_validate_json(path.read_text())
    if compute_contract_id(contract) != contract.contract_id:
        raise ValueError(f"{path}: contract_id does not match its contents (was the file edited by hand?)")
    return contract


def write_contract(contract: IntentContract, path: Path | str = DEFAULT_PATH) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fileio.write_json_atomic(path, contract.model_dump(mode="json"))
    return path


# ---------------- the brief agents see ----------------

def _cut(text: str, width: int) -> str:
    text = " ".join(text.split())
    if len(text) <= width:
        return text
    head = text[: width - 1]
    return (head.rsplit(" ", 1)[0] if " " in head else head).rstrip(" ,;:") + "…"


def _brief(c: IntentContract, width: int, agreed_terms: bool) -> str:
    lines = [f"Contract {c.short_id}. Use these meanings; for a split term, say which sense you mean."]
    lines.append("Terms:")
    for t in c.glossary:
        if t.status == "split":
            senses = " | ".join(f"{','.join(s.agents)}: {_cut(s.definition, width)}" for s in t.senses)
            lines.append(f"- {t.term} [split] {senses}")
        elif agreed_terms:
            lines.append(f"- {t.term}: {_cut(t.senses[0].definition, width)}")
    if not agreed_terms:
        lines.append("- agreed: " + ", ".join(t.term for t in c.glossary if t.status == "agreed"))
    lines.append("Checks (clause -> verifier):")
    lines += [f"- {k.clause} -> {k.verifier}" for k in c.objective.criteria]
    if c.gaps:
        lines.append("Gaps (no one on the team can establish these; do not assume them):")
        lines += [f"- {_cut(g.item, 80)}" + (" (no check)" if g.kind == "unverified_clause" else "") for g in c.gaps]
    return "\n".join(lines)


def contract_brief(contract: IntentContract) -> str:
    """Glossary senses (split ones in full), criterion -> verifier, gaps; at most BRIEF_LIMIT characters."""
    tries = [(True, 90), (True, 70)] + [(False, w) for w in (90, 70, 60, 50, 40, 30, 20)]
    for agreed, width in tries:
        text = _brief(contract, width, agreed)
        if len(text) <= BRIEF_LIMIT:
            return text
    return text[: BRIEF_LIMIT - 1] + "…"


def brief_id(brief: str) -> str:
    """The short contract id a brief starts with ("unknown" if it carries none)."""
    m = BRIEF_ID_RE.match(brief or "")
    return m.group(1) if m else "unknown"


# ---------------- deterministic replies (no model) ----------------

def _roster_id(name: str) -> str:
    for agent, card_name in DELIBERATOR_NAMES.items():
        if card_name == name:
            return agent
    return card_tags(card_for(name))["capability"]


def roster_cards() -> dict[str, dict]:
    """One CONVENE card per roster id, built from the AgentCards. Specialists sharing a capability (the two
    examiners) are one roster entry: discovery picks between them at case time."""
    cards: dict[str, dict] = {}
    for name in ALL_AGENT_NAMES:
        card, rid = card_for(name), _roster_id(name)
        tags = card_tags(card)
        scope = f"{name} ({tags['tier']}, produced by {tags['produced_by']}, model {tags['model']})"
        if rid in cards:
            cards[rid]["access_scopes"].append(scope)
            continue
        if rid in PARTICIPANTS:
            roles = [f"deliberator: {rid}"]
            caps = ["deliberate", card.skills[0].description]
            scope = f"{scope}; reads the evidence board and asks specialists"
        else:
            roles, caps = [f"specialist: {rid}"], [rid, card.skills[0].description]
        cards[rid] = {"agent": rid, "roles": roles, "capabilities": caps, "access_scopes": [scope],
                      "holdings_summary": card.description}
    return cards


def specialist_verify_replies() -> dict[str, dict]:
    return {rid: {"agent": rid, "holds": holds, "checks": [{"criterion": c, "covers": cov} for c, cov in checks]}
            for rid, (holds, checks) in SPECIALIST_VERIFY.items()}


def _echo(message: str, body: dict) -> str:
    """A reply as the receiver skill shapes it: the delivery line it was sent, a blank line, then the JSON."""
    first = message.split("\n", 1)[0]
    payload = json.dumps(body, ensure_ascii=False)
    return f"{first}\n\n{payload}" if first.startswith("<accord-delivery") else payload


# ---------------- model replies ----------------

def _section(message: str, label: str) -> Any:
    start = message.index(f"{label}: ") + len(label) + 2
    return json.JSONDecoder().raw_decode(message, start)[0]


def ambiguous_terms(message: str) -> list[str]:
    return list(dict.fromkeys(p["term"] for p in _section(message, "AMBIGUOUS_PAIR")))


def phase_schema(kind: str, message: str = "") -> dict:
    delivery = {"type": "string", "description": "The request's first line, copied exactly."}
    if kind == "frame":
        atom = {"type": "object", "properties": {
            "text": {"type": "string"},
            "type": {"type": "string", "enum": ["objective", "constraint", "assumption", "sub_goal", "deliverable"]}},
            "required": ["text", "type"]}
        body = {"atoms": {"type": "array", "items": atom, "maxItems": 6}}
    elif kind == "ground":
        body = {"units": {"type": "object", "properties": {t: {"type": "string"} for t in KEY_TERMS},
                          "required": list(KEY_TERMS)}}
    elif kind == "clarify":
        item = {"type": "object", "properties": {
            "term": {"type": "string", "enum": ambiguous_terms(message) if message else list(KEY_TERMS)},
            "extended_definition": {"type": "string"}, "distinguishing_context": {"type": "string"}},
            "required": ["term", "extended_definition", "distinguishing_context"]}
        body = {"groundings": {"type": "array", "items": item, "minItems": 1}}
    elif kind == "verify":
        check = {"type": "object", "properties": {
            "criterion": {"type": "string"},
            "covers": {"type": "array", "items": {"type": "string", "enum": OBJECTIVE_CLAUSES}, "minItems": 1}},
            "required": ["criterion", "covers"]}
        body = {"holds": {"type": "array", "items": {"type": "string", "enum": REQUIRED_KNOWLEDGE}, "maxItems": 3},
                "checks": {"type": "array", "items": check, "maxItems": 2}}
    else:
        raise ValueError(f"no model schema for ACCORD phase {kind}")
    return {"type": "object", "properties": {"delivery": delivery, **body}, "required": ["delivery", *body]}


def system_prompt(agent: str) -> str:
    return (PROMPTS / f"{agent}.md").read_text() + "\n\n" + ACCORD_SYSTEM


def user_message(agent: str, kind: str, message: str, feedback: Optional[str] = None) -> str:
    parts = [f"Your agent id: {agent}", PHASE_GUIDE[kind], "# ACCORD request\n" + message]
    if feedback:
        parts.append("# Your last reply was refused\n" + feedback + "\nAnswer the same request again.")
    return "\n\n".join(parts)


def _reply_text(agent: str, out: dict) -> str:
    """The model's tool output as a receiver reply: its echoed delivery line, then the JSON body."""
    delivery = str(out.get("delivery") or "").strip()
    body = {"agent": agent, **{k: v for k, v in out.items() if k not in ("delivery", "agent")}}
    payload = json.dumps(body, ensure_ascii=False)
    return f"{delivery}\n\n{payload}" if delivery else payload


# ---------------- driving the script ----------------

class _Script:
    """The vendored script as a CLI, with its own state file in a temp dir."""

    def __init__(self, workdir: Path):
        self.workdir = workdir
        self.state = workdir / "state.json"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("ACCORD_")}
        self.env.update(ACCORD_EMBEDDING="off", PYTHONHASHSEED="0")

    async def run(self, *args: str) -> dict:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-s", str(SCRIPT), "--state", str(self.state), *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd=self.workdir, env=self.env)
        out, err = await proc.communicate()
        try:
            return json.loads(out)
        except ValueError:
            raise AccordBuildError(f"ACCORD script {args[0]} printed no JSON (exit {proc.returncode}): "
                                   f"{err.decode(errors='replace')[-400:]}") from None

    async def handle(self, agent: str, reply: str) -> dict:
        return await self.run("handle", "--agent", agent, f"--reply={reply}",
                              "--required-knowledge", _canonical(REQUIRED_KNOWLEDGE),
                              "--objective-clauses", _canonical(OBJECTIVE_CLAUSES))


def _refusal(res: dict) -> str:
    return f"{res.get('error', 'refused')} {res.get('next', '')}".strip()


def _load_script_module():
    spec = importlib.util.spec_from_file_location("accord_initiator_vendored", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _resume_after_clarify(state_path: Path) -> dict:
    """Work around a stall in the script: when one CLARIFY round leaves a term near-threshold, `handle` keeps the
    session in CLARIFY with every agent marked as replied, so it never sends anything again. The reference
    (details.md) runs CLARIFY once and keeps a still-diverging term flagged, so we do that: clear the pending
    CLARIFY terms and let the script's own `current_action` render the VERIFY messages."""
    mod = _load_script_module()
    st = mod.load_state(state_path)
    st["clarify_terms"] = []
    action = mod.current_action(st)
    msgs = {a: m for a, m in action["messages"].items() if not mod._is_issued(st, action["phase"], a)}
    mod._mark_issued(st, action["phase"], list(msgs), msgs)
    mod.save_state(state_path, st)
    return {"status": "SEND" if msgs else "NONE", "phase": action["phase"], "messages": msgs}


class _Run:
    def __init__(self, script: _Script, call: CallJson, model: str, case_id: str):
        self.script, self.call, self.model, self.case_id = script, call, model, case_id
        self.notes: list[str] = []
        self.model_calls = 0

    async def ask(self, agent: str, kind: str, message: str, feedback: Optional[str] = None) -> str:
        self.model_calls += 1
        out = await self.call(model=self.model, system=system_prompt(agent),
                              user=user_message(agent, kind, message, feedback),
                              schema_name=SCHEMA_NAMES[kind], schema=phase_schema(kind, message),
                              case_id=self.case_id, max_tokens=MAX_TOKENS, temperature=0.0)
        return _reply_text(agent, out)

    async def submit_fixed(self, agent: str, reply: str) -> dict:
        res = await self.script.handle(agent, reply)
        if not res.get("ok"):
            raise AccordBuildError(f"ACCORD refused the card-based reply for {agent}: {_refusal(res)}")
        return res["data"]

    async def submit_model(self, agent: str, kind: str, message: str, reply: str) -> dict:
        """One repair: a refused reply goes back to the agent with the script's own error and hint."""
        res = await self.script.handle(agent, reply)
        if res.get("ok"):
            return res["data"]
        why = _refusal(res)
        log.warning("accord: %s reply from %s refused (%s); asking once more", kind, agent, why)
        res = await self.script.handle(agent, await self.ask(agent, kind, message, feedback=why))
        if res.get("ok"):
            return res["data"]
        raise AccordBuildError(f"ACCORD refused {agent}'s {kind.upper()} reply twice; last refusal: {_refusal(res)}")

    async def phase(self, data: dict) -> dict:
        kind = data["phase"].split("_")[0]
        messages: dict[str, str] = data["messages"]
        if kind == "convene":
            cards = roster_cards()
            # Specialists first: the phase merges when the last participant replies.
            for rid, card in cards.items():
                if rid not in messages:
                    data = await self.submit_fixed(rid, json.dumps(card))
            for agent, message in messages.items():
                data = await self.submit_fixed(agent, _echo(message, cards[agent]))
            return data
        if kind == "verify":
            for rid, body in specialist_verify_replies().items():
                data = await self.submit_fixed(rid, json.dumps(body))
        agents = list(messages)
        replies = await asyncio.gather(*(self.ask(a, kind, messages[a]) for a in agents))
        for agent, reply in zip(agents, replies):
            data = await self.submit_model(agent, kind, messages[agent], reply)
        return data


async def build_contract(*, model: Optional[str] = None, call_json: Optional[CallJson] = None,
                         case_id: Optional[str] = None) -> IntentContract:
    """Run ACCORD end to end (CONVENE, FRAME x2, GROUND, CLARIFY if asked, VERIFY, LOCK) and return the contract."""
    model = model or config.MODEL_STRONG
    call = call_json or (lambda **kw: llm.call_json(**kw))      # looked up per call, so tests can patch llm
    with tempfile.TemporaryDirectory(prefix="accord-") as tmp:
        script = _Script(Path(tmp))
        run = _Run(script, call, model, case_id or "accord-build")
        res = await script.run("init", "--specialists", ",".join(PARTICIPANTS), "--key-terms", ",".join(KEY_TERMS),
                               "--task", TASK)
        if not res.get("ok"):
            raise AccordBuildError(f"ACCORD init failed: {_refusal(res)}")
        data = res["data"]
        for _ in range(MAX_STEPS):
            if data.get("status") == "LOCKED":
                break
            if not data.get("messages"):
                if data.get("phase") == "clarify" and not data.get("awaiting"):
                    run.notes.append("clarify_round_limit: terms still near-threshold after one CLARIFY round "
                                     "stay split")
                    data = _resume_after_clarify(script.state)
                    continue
                raise AccordBuildError(f"ACCORD stopped in phase {data.get('phase')} with nothing to send")
            data = await run.phase(data)
        else:
            raise AccordBuildError(f"ACCORD did not lock within {MAX_STEPS} phase rounds")
        locked = data.get("locked_intent_contract")
        if not locked:
            res = await script.run("lock")          # LOCK fallback (details.md Phase 4)
            if not res.get("ok"):
                raise AccordBuildError(f"ACCORD lock failed: {_refusal(res)}")
            locked = res["data"]
        state = json.loads(script.state.read_text())
    log.info("accord: locked after %d model calls", run.model_calls)
    return contract_from_locked(locked, state.get("checks") or [], model, run.notes)


def _covered(covers: list[str]) -> list[str]:
    """The clauses a check covers, matched the way the script matches them."""
    return [cl for cl in OBJECTIVE_CLAUSES
            if cl in covers or any(cl.strip().lower() in cv.strip().lower() for cv in covers)]


def contract_from_locked(locked: dict, checks: list[dict], model: str, notes: list[str] = ()) -> IntentContract:
    glossary: list[Term] = []
    for g in locked["glossary"]:
        if g["status"] == "agreed":
            glossary.append(Term(term=g["term"], status="agreed",
                                 senses=[Sense(agents=list(g["agents"]), definition=g["definition"])]))
            continue
        senses: dict[str, list[str]] = {}
        for v in g["variants"]:
            senses.setdefault(v["definition"], []).append(v["agent"])
        glossary.append(Term(term=g["term"], status="split",
                             senses=[Sense(agents=a, definition=d) for d, a in senses.items()]))
    criteria = [Criterion(clause=c["atom"], criterion=c["criterion"], verifier=c["assigned_to"],
                          covers=_covered(c.get("covers") or []))
                for c in checks if c.get("atom") and c.get("criterion")]
    covered = {cl for k in criteria for cl in [k.clause, *k.covers]}
    vo = locked["verifiable_objective"]
    gaps = [Gap(kind="knowledge", item=u) for u in vo.get("uncovered", [])]
    gaps += [Gap(kind="unverified_clause", item=cl) for cl in OBJECTIVE_CLAUSES if cl not in covered]
    flags = [f if isinstance(f, str) else _canonical(f) for f in locked.get("flagged_items", [])] + list(notes)
    body = dict(
        inputs_hash=inputs_hash(model),
        source=Source(script_sha256=_sha(SCRIPT.read_bytes()), model=model),
        participants=list(PARTICIPANTS), roster=locked["roster"], frame=locked["problem_frame"],
        glossary=glossary, objective=Objective(criteria=criteria, owners=dict(vo.get("owners", {}))),
        gaps=gaps, flags=flags, locked=locked)
    draft = IntentContract(contract_id="", created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           **body)
    return draft.model_copy(update={"contract_id": compute_contract_id(draft)})


# ---------------- cost estimate (scripts/build_intent_contract.py) ----------------

# Request sizes in characters: the fake run measured 650 / 3,000 / 290 / 5,000 / 3,000; real replies are wordier,
# and FRAME round 2, CLARIFY and VERIFY carry the merged frame or glossary, so these round up.
_MESSAGE_CHARS = {"frame": 700, "frame_revision": 4_500, "ground": 300, "clarify": 7_000, "verify": 4_500}
_VISIBLE_OUT = {"frame": 350, "ground": 450, "clarify": 400, "verify": 250}


def plan_batches(model: Optional[str] = None) -> list:
    """Cost batches for one build: FRAME x2, GROUND, CLARIFY (if the script asks), VERIFY, each x3 deliberators."""
    from deadlang import costs
    model = model or config.MODEL_STRONG
    system = max((system_prompt(a) for a in PARTICIPANTS), key=len)

    def batch(label: str, kind: str, size_key: str, calls: int) -> costs.Batch:
        user = user_message("case_officer", kind, "x" * _MESSAGE_CHARS[size_key])
        tokens_in = llm.estimate_input_tokens(system, user, schema=phase_schema(kind)) + llm.TOOL_USE_OVERHEAD_TOKENS
        return costs.Batch(label, model, calls, tokens_in, costs.expected_output_tokens(model, _VISIBLE_OUT[kind]),
                           MAX_TOKENS)

    n = len(PARTICIPANTS)
    return [batch("ACCORD FRAME round 1", "frame", "frame", n),
            batch("ACCORD FRAME round 2", "frame", "frame_revision", n),
            batch("ACCORD GROUND", "ground", "ground", n),
            batch("ACCORD CLARIFY (only if asked)", "clarify", "clarify", n),
            batch("ACCORD VERIFY", "verify", "verify", n)]
