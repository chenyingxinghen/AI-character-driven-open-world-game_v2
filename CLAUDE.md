# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

The project venv is `./.venv` (activate it, or use `.venv/Scripts/python` on Windows).

```bash
# Backend (FastAPI + WebSocket), port from RuntimeConfig.get_game_server_port() (default 8001)
python -m app.main

# Tests (pytest.ini disables the cache provider; tests are unittest-style)
python -m pytest tests
python -m pytest tests/test_turn_pipeline_policy.py
python -m pytest tests/test_turn_pipeline_policy.py::TurnPipelinePolicyTests::test_turn_pipeline_policy_controls_simulation_trigger

# Frontend (Vite + React 19 + Zustand + Tailwind 4)
cd frontend && npm install
npm run dev      # proxies /ws to VITE_DEV_BACKEND_URL
npm run build    # tsc -b && vite build
npm run lint
```

Config comes from `.env` (see `.env.example`). `TEST_MODE=true` makes `LLMService` use pydantic-ai `TestModel` instead of a live provider. Provider selection: OpenAI-compatible if `OPENAI_BASE_URL`/`OPENAI_API_KEY` are set, otherwise Ollama.

## Architecture

Two parallel pipelines produce **structured effects**; only `EffectApplier` writes state.

```
player input      -> TurnPipeline       -> Agent / GameAction / WorldTurn -> effects -\
heartbeat/tick    -> SimulationPipeline -> SessionClock / NPCPlanner / Causality ----> EffectApplier
                                                                                      -> DB / EventLog / WorldState / CharacterState
```

Core rule: **structured state and effects decide what is true; the LLM only expresses, reasons locally, and narrates.** Simulation decides what happens, EffectApplier commits it, EventLog remembers it, Renderer/LLM explains it, Director adjusts pacing but never owns world truth.

Key modules:

- `app/services/turn_pipeline.py` — player turn. First calls `SimulationPipeline.advance_due_ticks(trigger="player_turn")` to catch up world time, then runs the agent (or the deterministic `GameActionService`), then `WorldTurnService` for social causality, renders feedback, collects effects, and commits them in one place.
- `app/services/simulation.py` — world self-advance when the player is idle: `SessionClock` (session logical clock), `NPCPlanner` (rule-first, no per-tick LLM call), and effects like `advance_world_time` / `record_world_change` / `apply_character_decay`. Triggered by pre-turn catch-up, frontend heartbeat, session reconnect, or the `advance_tick` WebSocket message. World time is *not* driven by `move_player()`. Each tick also decays the acting NPC's emotions toward baseline and ages its memory importance (`character_decay_*` on `SimulationPipelinePolicy`, `SIMULATION_DECAY_*` env vars); set `character_decay_session_scope=True` to decay every character instead of just the actor.
- `app/services/effects.py` — `EffectApplier`, the single write boundary. Effects are plain dicts: `{"type": "advance_world_time", "minutes": 15}`, `update_character_location`, `store_memory`, `record_world_change`, `update_session_metadata`, `save_character_state`, etc. New behaviour = new effect type or new effect producer, never a direct DB write from another module.
- `app/services/causality.py` — structured causality state: Fact, Claim, Belief, Incident, Debt, Agenda. All six have writers and live producers. Beliefs form in `world_turn` when an NPC hears a player claim (tracked back to the source claim); a later contradiction shakes that belief's confidence via `adjust_beliefs_for_claim` and opens an Incident, which `NPCPlanner._plan_incident_progression` then advances on later ticks. Incidents dedupe on `metadata.dedupe_key`.
- `app/services/causal_digest.py` — the **read** side of causal state. `CausalityService` writes beliefs/debts/incidents; `CausalDigestService` renders them back into prompt text so the character who holds a belief can actually speak from it. `character_digest` is scoped to one character (own beliefs, own debts, incidents naming them) and maps confidence onto natural-language bands, marking `doubted` beliefs as shaken; `session_digest` lists open incidents for the narrator. `ContextBuilderService` injects the former into `build_dialogue_context` (surfaced as `causal_digest`, threaded into `get_character_response_prompt`) and the latter into `build_agent_context`. It reports only what structured state already says — it never invents world truth — and degrades to empty text if causal state can't be loaded, so context building never breaks a turn.
- `app/main.py` + `app/services/websocket_dispatch.py` — `ConnectionManager` plus a message-type → handler dispatch table (`player_input`, `ping`, `load_session`, `request_game_state`, replay/recap requests, …). The frontend pings every 25s; a ping with a `sessionId` runs `advance_simulation_and_push(trigger="heartbeat")` and pushes `world_event` + `scene_update`.
- `app/state.py` — `GlobalState`, lazy singletons wiring services together. Adding a service means adding a classmethod getter here and injecting it where needed.
- `app/agent/core.py` — pydantic-ai agent, tools, `AgentContext`, and response budgets keyed by classified intent. Intent confidence >= 80 short-circuits to the deterministic `GameActionService` and never reaches the LLM.
- `app/services/intent.py` — regex-first classifier. `_classify_deterministic` does the regex work; `classify` then calls `refine_with_llm`, which for confidence < 75 asks a cheap sub-model to pick a label **from the existing closed intent set only** (`llm_refinable_intent_types`) — it can never invent an intent, and any failure degrades silently to the regex result. Disable with `INTENT_LLM_FALLBACK_ENABLED=false`. Two branches run before the compound/interaction ones because addressing a person outranks any verb in the sentence: `_match_direct_address` ("伊恩，你偷了钥匙吗？" — leading name plus an address separator, longest name wins, short forms only when they prefix exactly one character) and `_character_from_seek_target` ("去找伊恩" — a movement phrase whose destination is a person). Both matter beyond phrasing: intent confidence must reach 80 to short-circuit to `GameActionService`, and only that deterministic dialogue path feeds `WorldTurnService`'s social causality — an agent-path turn records no claims, contradictions, or beliefs.
- `app/services/database.py` / `database_config.py` — SQLModel over SQLite by default (`data/game.db`); PostgreSQL is the intended production profile. `database_config.py` is deliberately dependency-light so URL resolution is testable without SQLModel.

## Conventions

- **Policy dataclasses.** Almost every service pairs its logic with a frozen `...Policy` dataclass holding all literals: message types, effect type names, dict keys, thresholds, prompt fragments. Behaviour is tuned by injecting a policy, not by editing inline strings. Follow this when adding code — tests rely on it (e.g. `TurnPipelinePolicy(simulation_trigger="manual_policy")`).
- **Constructor injection.** Services take collaborators as optional keyword args defaulting to `None`, then fall back to a default. Tests pass `SimpleNamespace`/fakes rather than patching.
- **Tests** are `unittest` (`TestCase` / `IsolatedAsyncioTestCase`) run under pytest, named `test_<area>_policy.py` for policy-injection tests. They must not hit a live LLM or network; use `TEST_MODE`, fake model factories, or fakes. Call `LLMService.reset_runtime()` in `tearDown` if you configure runtime.
- Runtime constants and env lookups belong in `app/core/runtime_config.py` (`RuntimeDefaults`, `LLMProfile`), not scattered `os.getenv` calls.
- `AGENTS.md` holds the same architecture narrative in Chinese; keep the two in sync when the pipeline design changes.
