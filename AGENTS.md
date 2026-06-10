# Repository Guidelines

## Project Structure & Module Organization
`app/` contains the FastAPI backend, websocket entrypoint, agent orchestration, domain models, prompts, and services. Keep reusable runtime utilities in `app/core/`, stateful services in `app/services/`, and schema definitions in `app/models/`. `frontend/` is a Vite + React + TypeScript client; UI components live in `frontend/src/components/`, shared state in `frontend/src/store/`, and transport/config code in `frontend/src/services/`. `tests/` holds backend-focused pytest coverage. Supporting notes and audits belong in `docs/`, while local runtime data and generated logs stay in `data/` and `logs/`.

## Build, Test, and Development Commands
Backend setup:
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app/main.py
```
`python app/main.py` starts the FastAPI websocket server using the configured runtime port.

Frontend workflow:
```bash
cd frontend
npm install
npm run dev
npm run build
npm run lint
```
Use `npm run dev` for local UI work, `npm run build` to validate production output, and `npm run lint` to catch TypeScript/React issues.

## Coding Style & Naming Conventions
Follow existing style in each stack: Python uses 4-space indentation, snake_case for functions/modules, and PascalCase for classes; TypeScript/React uses 4-space indentation, PascalCase component files such as `GameLayout.tsx`, and camelCase for hooks, helpers, and Zustand store members. Prefer small service methods over large route handlers. Run ESLint before submitting frontend changes; there is no separate formatter configured, so keep imports, spacing, and wrapping consistent with nearby code.

## Testing Guidelines
Backend tests use `pytest` and follow `tests/test_*.py` naming. Run all tests with:
```bash
pytest
```
Target a subset with `pytest tests/test_runtime_config.py` when iterating. Add or update tests for changes in session flow, websocket payloads, service wiring, or runtime configuration. Keep tests deterministic; mock LLM- or network-facing behavior instead of depending on live providers.

## Commit & Pull Request Guidelines
Current history is minimal (`first commit`), so use short imperative commit subjects like `Add session recap websocket tests` or `Refactor world state serialization`. Keep commits focused by backend/frontend concern when possible. PRs should include a concise summary, affected areas, test evidence (`pytest`, `npm run lint`, `npm run build` when relevant), and screenshots for UI changes.

## Security & Configuration Tips
Do not commit populated `.env` values, API keys, or generated databases/logs. Start from `.env.example`, keep provider credentials local, and prefer mocks in tests. If a change affects websocket message contracts or persisted session data, document the compatibility impact in `docs/`.
