# V1 to V2 Refactor Migration Audit

Last updated: 2026-06-09

## Current Direction

V2 is the mainline implementation. It is not a direct TypeScript port of V1.

The intended architecture is:

- deterministic game core for rules, state transitions, persistence, replay, and mode policy
- controlled LLM usage for narration, character dialogue, dynamic content generation, and director guidance
- structured event log as the durable source for session history and replay
- frontend as an operational game console, not a landing page

## V1 Capability Map

V1 contains these major capability areas:

- `engine/*`: pipeline, input analysis, domain execution, director layer, narrative synthesis, free/script mode engines
- `domains/*`: character, world, input, game mode, operations aggregates and services
- `agent/*`: game agent and tool registry
- `prompts/*`: prompt families for characters, director, input, scenes, stories, world
- `server/*` and `api/*`: server and route/controller shell
- `client/*` and `web-interface.html`: basic client flow
- `services/*`: dependency injection/factory patterns

## V2 Migration Status

| Capability | V1 Source | V2 Status | V2 Evidence |
| --- | --- | --- | --- |
| Session persistence | session/game state engines | Implemented with SQLModel-backed service | `app/services/database.py`, `app/main.py` |
| Character state and memory | `domains/character`, `GameCharacterEngine` | Implemented and expanded | `app/services/character.py`, `app/services/memory.py` |
| World state and movement | `domains/world`, `GameWorldEngine` | Implemented | `app/services/world.py`, `app/services/game_action.py` |
| Input/intent analysis | `IntentAnalysisLayer`, `domains/input` | Reimplemented deterministically | `app/services/intent.py` |
| Game mode policy | `FreeModeEngine`, `ScriptModeEngine`, `GameModeDirectorEngine` | Reimplemented with explicit plans and turn updates | `app/services/game_mode.py` |
| Director/story beats | `DirectorLayer`, `GameDirectorEngine` | Reimplemented | `app/services/director.py`, `app/services/game_mode.py` |
| Domain execution layer | `DomainExecutionLayer`, `GameAction` | Reimplemented as deterministic action service | `app/services/game_action.py`, `app/agent/core.py` |
| Narrative/agent orchestration | `NarrativeSynthesisLayer`, `GameAgent` | Reimplemented with PydanticAI | `app/agent/core.py`, `app/prompts/agent.py` |
| Tool registry | `ToolRegistry` | Partially replaced by PydanticAI tools and compatibility wrappers | `app/agent/core.py`, `app/tools/game_tools.py` |
| Structured replay | Not fully explicit in V1 | Added in V2 | `app/services/event_log.py`, `frontend/src/components/ReplayLedger.tsx` |
| Frontend session UI | `web-interface.html`, `client/*` | Rebuilt in React/Zustand | `frontend/src/*` |
| MCP tooling | Not a V1 primary path | Added/fixed in V2 | `app/services/mcp_server.py` |
| Recap/session summary | Not a V1 primary path | Added in V2 | `app/services/recap.py`, `frontend/src/components/SessionRecap.tsx` |

## Deliberate Non-Ports

These V1 patterns should not be copied directly into V2 unless a concrete need appears:

- TypeScript domain aggregate structure as a one-to-one Python package layout
- dependency injection container/factory pattern from V1
- prompt manager indirection where V2 already has simpler prompt modules
- broad LLM-first domain execution when deterministic services can decide the result

## Remaining Migration Risks

1. Full integration tests still depend on optional LLM/runtime packages.
   - Current behavior: legacy script-like tests are skipped when optional dependencies are missing.
   - Evidence: `python -m unittest discover v2/tests` passes with skipped optional scripts.

2. Agent tool calls can still be harder to reason about than deterministic pre-pass actions.
   - Mitigation so far: high-confidence intents run through `GameActionService` before the agent.
   - Additional mitigation: agent tools that delegate to `GameActionService` now write the last `game_action_result` back into `AgentContext`, so NPC response events can persist it.
   - Remaining work: add integration tests proving this path through the live PydanticAI tool runtime.

3. Database layer is still SQLite-first at runtime.
   - Current service is centralized and now resolves database URLs through explicit constructor argument, `DATABASE_URL`, then default SQLite.
   - Remaining work: add a PostgreSQL driver profile, schema migration tooling, and migration tests before changing schema shape further.

4. Script/free mode behavior has focused unit coverage but limited end-to-end runtime coverage.
   - Current coverage: `v2/tests/test_refactor_services.py`.
   - Remaining work: dependency-light websocket/game-loop integration tests.

5. V1 operation/domain aggregates have been replaced by services, not fully mirrored.
   - This is intentional, but any missing operation semantics should be validated by gameplay scenarios rather than file parity.

## Current Verification Commands

From repository root:

```powershell
python -m unittest v2.tests.test_refactor_services
python -m unittest discover v2/tests
npm run build --prefix v2/frontend
```

Current expected status:

- refactor service tests pass
- unittest discovery passes with optional legacy scripts skipped when dependencies are missing
- frontend production build passes with the existing Vite bundle-size warning

## Next Recommended Work

1. Add dependency-light websocket/game-loop integration tests for session create, load, action, replay refresh.
2. Add live PydanticAI tool runtime integration tests for action metadata.
3. Introduce database migration tooling and a tested PostgreSQL profile before changing schema shape further.
4. Add scenario tests for free/guided/script mode gameplay loops.
