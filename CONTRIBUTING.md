# Contributing

## Development Setup

```bash
python -m venv .venv
# Windows: .\.venv\Scripts\python.exe
# macOS/Linux: ./.venv/bin/python
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

Run the application with the mock provider:

```bash
python -m uvicorn app.main:app --reload --workers 1
```

Use one worker. Coordination, sessions, rate limits, and SSE fan-out are
process-local.

## Checks

```bash
python -m ruff check .
python -m pytest -q
python -m compileall -q app tests e2e
node --check app/static/app.js
node --check app/static/js/api.js
node --check app/static/js/events.js
node --check app/static/js/ui.js
node --check app/static/js/render.js
node --check app/static/js/state.js
npm run test:e2e
python -m pip-audit -r requirements.txt
```

Browser tests require `npm install` and a one-time
`npx playwright install chromium`.

## Pull Requests

- Keep the single-process architecture unless a proposal explicitly replaces its
  process-local coordination.
- Add tests for behavior changes. Security-sensitive changes need cross-user,
  CSRF, limit, and/or concurrency coverage as appropriate.
- Never commit `.env`, databases, backups, credentials, generated test output, or
  provider keys.
- Do not claim live-provider behavior is verified without an actual funded live
  run.
- Update the relevant docs when changing configuration, API behavior, or
  deployment requirements.
- Keep migrations additive and transactional; existing data must remain readable.
