# SentriQ progress

## Delivered

| Area | Implementation |
| --- | --- |
| Foundation | React/Vite console, FastAPI API, SQLAlchemy models, Alembic baseline, SQLite local mode, workspace roles, invitations, sessions, password recovery and audit history |
| Contract testing | OpenAPI and Postman import, manual endpoints, HTTP playground and history, deterministic drafts and assertions, approval, suites, evidence and findings |
| Automation | Local worker and Celery task definitions, live test progress, cancellation, corrected reruns, version-change detection, regression comparisons, dependency workflows and opt-in schedules |
| Intelligence | LangGraph proposal pipeline, Gemini/OpenAI-compatible/Ollama adapters, project assistant, GitHub commit and file import, line-level retrieval and reviewable source diffs |
| Delivery | Synthetic faulty/corrected service, project screens, documented configuration, Dockerfiles and Compose, GitHub Actions, setup and evaluation commands |

## Frontend redesign

- Updated all 18 requested screen areas with shared dark and light tokens, Geist, JetBrains Mono, Tailwind and Radix-based Shadcn UI primitives. Monaco loads when an editor opens.
- The console adds workspace search, run and finding notifications, environment selection, resizable request and response panes, Recharts analytics, and a React Flow workflow editor. Notification read status is stored in the browser.
- Six Playwright tests passed in Edge. They covered all requested screen areas at 1440 px and 390 px, both themes, real request and assertion evidence, corrected reruns, workflow execution and schedules, indexed code, workspace settings, and viewer permissions.
- The updated production build and all three component tests passed. Vite reports the size of the lazy-loaded Monaco chunk. Live external model and credentialed GitHub calls were outside the local verification.

## Verified locally

- Backend pytest suite passed 15 tests with 76% statement coverage. It exercised real HTTP against both demo variants, tenant isolation, schema validation, source-index isolation, provider test doubles, a workflow variable binding, and launching a due schedule.
- The TypeScript/Vite production build passed, ESLint passed and Vitest passed all three component tests. The built console responded with HTTP 200 and the backend published 65 OpenAPI paths.
- The local launcher started the built console, API, demo and scheduler. The health-aware startup returned HTTP 200 for both API and demo.
- The asserted benchmark discovered 9 of 9 operations, generated 4 valid checks, detected both seeded defects, and confirmed 4 of 4 passing against the corrected service. See [the evaluation](docs/EVALUATION.md).
- Alembic upgraded a fresh SQLite database and found zero schema differences. PostgreSQL SQL generation included the vector extension, vector column and active-run index.
- Ruff passed. Celery registered the contract and workflow tasks. Compose and GitHub Actions YAML parsed.
- Browser screenshots in [docs/images](docs/images) show the running landing page and console. Edge smoke covered the live demo, command palette, navigation collapse, mobile layout and Playground.
- Playwright passed the Edge journey from registration and project creation through contract import, approval, real HTTP execution, assertion evidence, switching to the corrected service, a passing rerun, and signing back in.

## Scope and remaining verification

- Execution is for documented read-only contracts on the bundled local service or an operator-pinned HTTPS origin. Write methods and authenticated operations can be browsed in imported contracts. Test scenarios use validated, approved input.
- Docker, live PostgreSQL/pgvector and a Redis-backed Celery run require a container runtime or configured services. This Windows environment had no Docker CLI or WSL installation.
- Live model evaluation, credentialed GitHub import, production SMTP and hosting remain unverified. The deterministic evaluation and mock provider and GitHub checks run without credentials.
- The current source index uses Python AST and hashed features. Tree-sitter and model-based embeddings remain open. GitHub integration currently imports repository snapshots. OAuth/App enrollment, CI webhooks and issue publishing remain open.
- Remote Swagger URL import, framework-specific API discovery from repositories, streaming assistant responses, and cross-channel notifications remain open.
- The backend uses FastAPI, SQLAlchemy, LangGraph, and optional PostgreSQL, Redis and Celery. Playwright and the API regression fixtures exercise the local stack.
