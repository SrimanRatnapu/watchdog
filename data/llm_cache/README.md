# Recorded model answers for the demo cases

`demo_cases.db` is a copy of the response cache (`backend/.llm_cache.db`, see `backend/deadlang/llm_cache.py`) with 74
recorded model answers. It lets the app run three demo cases with **no API key**:

| Listing | What it is | Outcome |
|---------|------------|---------|
| L0266 | "bone" Daruma netsuke at 12x the usual price | CONTESTED (CONCORD certified: send to a human, ask for a photo of the base) |
| L0181 | tagua nut carving | DISMISS |
| L0172 | small "bone" street-musician figure | WATCHLIST |

The answers were recorded in bridge mode (`DL_LLM_BRIDGE_DIR`, `backend/deadlang/llm_bridge.py`): each model call the
app made was answered by a separate Claude Code subagent on the model family the app asked for, following
`scripts/bridge_answerer.md`. They were not produced by the Anthropic API, so treat them as a demo recording, not as
measured results.

## Run it

```bash
cp data/llm_cache/demo_cases.db backend/.llm_cache.db
cd backend && DL_DYNAMIC=0 uv run uvicorn deadlang.api.server:app --port 8000
cd frontend && npm run dev          # http://localhost:3000
curl -s -X POST localhost:8000/api/batches -H 'content-type: application/json' \
     -d '{"source":"demo","listing_ids":["L0266","L0181","L0172"]}'
```

`DL_DYNAMIC=0` is required: it fixes the order of the agents' turns, so every prompt matches a recorded one. Other
listings are not recorded and need a key (`WATCHDOG_ANTHROPIC_API_KEY`). Cached answers replay at their recorded pace
(2.5 s per call), so a case takes a minute or two to play out.
