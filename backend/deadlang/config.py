"""Settings from the environment (and the repo-root .env). Defaults match .env.example.

Relative paths in DL_DATA_DIR / DL_USAGE_FILE resolve against backend/ (where the Procfile runs every
process), so all processes share one data dir and one usage file whatever their cwd.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

load_dotenv(REPO_ROOT / ".env", override=False)


def _str(key: str, default: str) -> str:
    raw = os.getenv(key)
    if raw is None:
        return default
    value = raw.split(" #", 1)[0].strip()   # tolerate inline comments like `local   # local | mcp`
    return value or default


def _int(key: str, default: int) -> int:
    return int(_str(key, str(default)))


def _float(key: str, default: float, low: float, high: float) -> float:
    """A float within [low, high]; anything unparseable or out of range falls back to the default."""
    try:
        value = float(_str(key, str(default)))
    except ValueError:
        return default
    return value if low <= value <= high else default


def _path(key: str, default: str) -> Path:
    p = Path(_str(key, default))
    return p if p.is_absolute() else (BACKEND_DIR / p).resolve()


DATA_DIR: Path = _path("DL_DATA_DIR", "../data")
MAX_SPEND_USD: float = float(_str("DL_MAX_SPEND_USD", "20"))   # per UTC day, checked before each case
USAGE_FILE: Path = _path("DL_USAGE_FILE", ".usage.json")
# Response cache (llm.py): an identical request (model, system, messages, tools, max_tokens, images by content) is
# answered from disk instead of the API, so re-running a listing for a demo costs no tokens. On by default; 0 turns it off.
LLM_CACHE: bool = _str("DL_LLM_CACHE", "1").lower() not in ("0", "false", "no", "off")
LLM_CACHE_FILE: Path = _path("DL_LLM_CACHE_FILE", ".llm_cache.db")
# A hit waits as long as the original call took, so a dynamic (agents at the same time) case replays in the same order
# and at the same pace. 0: hits answer at once (fine with DL_DYNAMIC=0, where the order is fixed).
LLM_CACHE_REPLAY_TIMING: bool = _str("DL_LLM_CACHE_REPLAY_TIMING", "1").lower() not in ("0", "false", "no", "off")

MODEL_STRONG: str = _str("DL_MODEL_STRONG", "claude-sonnet-5-5")
MODEL_FAST: str = _str("DL_MODEL_FAST", "claude-haiku-4-5-20251001")
MODEL_TRIAGE: str = _str("DL_MODEL_TRIAGE", MODEL_FAST)        # triage and translation; defaults to the fast model
# Triage clears a listing only below this score (and only if the model does not flag it). Low on purpose: a real case
# dropped at triage is never seen again, so we over-send. A bad or out-of-range value falls back to this default.
# Agents talk at the same time (dynamic) or take turns one at a time in a fixed order. On for the live demo;
# run_eval turns it off so evaluations are cheaper and repeatable.
DYNAMIC: bool = _str("DL_DYNAMIC", "1").lower() not in ("0", "false", "no", "off")
TRIAGE_THRESHOLD: float = _float("DL_TRIAGE_THRESHOLD", 0.15, 0.0, 1.0)

MAX_INPUT_TOKENS: int = _int("DL_MAX_INPUT_TOKENS", 6_000_000)
CASE_TIMEOUT_S: float = float(_str("DL_CASE_TIMEOUT_S", "420"))   # one case, all rounds; stalled agents fail the case instead of hanging
MAX_OUTPUT_TOKENS: int = _int("DL_MAX_OUTPUT_TOKENS", 600_000)
CASE_MAX_INPUT_TOKENS: int = _int("DL_CASE_MAX_INPUT_TOKENS", 300_000)
CASE_MAX_OUTPUT_TOKENS: int = _int("DL_CASE_MAX_OUTPUT_TOKENS", 30_000)

MARKETPLACE_MODE: str = _str("MARKETPLACE_MODE", "local")          # local | mcp
MARKETPLACE_MCP_URL: str = _str("MARKETPLACE_MCP_URL", "http://localhost:8100/mcp")
TRANSPORT: str = _str("TRANSPORT", "local")                        # local | agntcy
DISCOVERY: str = _str("DISCOVERY", "local")                        # local | agntcy
SLIM_ENDPOINT: str = _str("SLIM_ENDPOINT", "http://localhost:46357")
SLIM_SHARED_SECRET: str = _str("SLIM_SHARED_SECRET", "deadlang-shared-secret-change-me-32chars-min")
DIRECTORY_ADDRESS: str = _str("DIRECTORY_ADDRESS", "127.0.0.1:8888")
AGNTCY_BROADCAST: bool = _str("DL_AGNTCY_BROADCAST", "1").lower() not in ("0", "false", "no")   # 0: one call per agent

# How the action of a case is decided once the evidence debate is over (see deadlang/cognition/concord.py).
#   concord: the three agents run CONCORD on the action (FILE / REVIEW / WATCHLIST / DISMISS); the Case Officer's closing
#            call is not used. rule: the published rule over final stances, with the Case Officer's closing call (as before).
DISPOSITION: str = _str("DL_DISPOSITION", "concord").lower()
if DISPOSITION not in ("concord", "rule"):
    DISPOSITION = "concord"
# conflict: run CONCORD only when the debate did not end unanimous. always: run it on every case.
CONCORD_WHEN: str = _str("DL_CONCORD_WHEN", "conflict").lower()
if CONCORD_WHEN not in ("conflict", "always"):
    CONCORD_WHEN = "conflict"
CONCORD_FLOOR: float = _float("DL_CONCORD_FLOOR", 0.6, 0.01, 1.0)      # satisfaction every agent must clear
try:
    CONCORD_BUDGET: int = max(1, min(_int("DL_CONCORD_BUDGET", 4), 20))   # repair rounds
except ValueError:
    CONCORD_BUDGET = 4

# ACCORD: the review team's Intent Contract (built once by scripts/build_intent_contract.py). When the file exists and
# matches the current prompts, cards and model, its brief goes to every agent turn and its id onto every case file. A
# stale contract is not used, and cases say so. DL_ACCORD=0 turns it off.
ACCORD: bool = _str("DL_ACCORD", "1").lower() not in ("0", "false", "no", "off")
INTENT_CONTRACT: Path = _path("DL_INTENT_CONTRACT", "../data/accord/intent_contract.json")

# Recording the response cache without an API key (deadlang/llm_bridge.py): model calls that miss the cache wait for an
# answer file written by a person or a Claude Code subagent. Off unless set. Turns off transport and case timeouts.
LLM_BRIDGE_DIR: str = _str("DL_LLM_BRIDGE_DIR", "")
LLM_BRIDGE_REPLAY_MS: float = float(_str("DL_LLM_BRIDGE_REPLAY_MS", "2500"))   # stored duration of a bridged answer
if LLM_BRIDGE_DIR:
    CASE_TIMEOUT_S = 24 * 3600.0
