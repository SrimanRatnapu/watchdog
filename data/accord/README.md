# ACCORD Intent Contract

`intent_contract.json` is the review team's Intent Contract (see docs/cognition-protocols.md), loaded by the Facilitator
on every case (DL_ACCORD, DL_INTENT_CONTRACT).

Provenance of the current file: built on 2026-12-07 by `scripts/build_intent_contract.py` in bridge mode
(DL_LLM_BRIDGE_DIR), because no API key was available. Each of its 15 model calls was answered by a separate
Claude Code subagent running Sonnet, standing in for the `claude-sonnet-5-5` API calls the script makes
(scripts/bridge_answerer.md). Rebuild it with a real key with `scripts/build_intent_contract.py --yes` after deleting
this file; the Facilitator marks it stale on its own if the prompts, AgentCards or model change.
