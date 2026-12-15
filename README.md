# SentriQ

**API contract testing and bug intelligence.** Import an API contract, run approved checks against a configured service, and inspect the response and assertions behind each finding.

SentriQ keeps contract expectations, HTTP execution, and model suggestions separate. The included Fieldwork Store demo has two implementations of one contract. They let you demonstrate a failing run, inspect root-cause evidence, and verify the same tests against a corrected service.

![SentriQ dashboard after a live demonstration run](docs/images/console.png)

## Run locally

Install Python 3.13+ and Node.js 24. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
python scripts/setup.py
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
python scripts/local.py
```

On macOS or Linux use `source .venv/bin/activate` and `npm`. Open **http://127.0.0.1:8000**. The API reference is at **http://127.0.0.1:8000/docs**. The local launcher starts a loopback demo service and a scheduler. With `DATABASE_URL` blank it uses SQLite. With `REDIS_URL` blank it uses the built-in execution worker. A Redis broker URL requires a separate Celery worker.

For development with frontend hot reload, run `npm.cmd --prefix frontend run dev` from the project root (`npm` on macOS or Linux). Vite starts the local API, demo, and scheduler when port 8000 is free and waits for the API to become healthy before serving the frontend at **http://127.0.0.1:5173**. If a healthy SentriQ API is already running, Vite reuses that instance. A remote `DATABASE_URL` must be reachable during startup. Keep the dev terminal open while using the app.

For Docker with PostgreSQL, pgvector, Redis and a Celery worker:

```sh
python scripts/setup.py
docker compose up --build --wait
```

## Portfolio demonstration

1. Open **Try the demo** to create a synthetic workspace and import the Fieldwork Store contract. A regular sign-up also lets you create your own workspaces and projects.
2. Inspect the API Explorer. Use the Playground to send a request for an eligible endpoint.
3. Generate contract cases, inspect their expectations and approve them. Execute the approved cases and open the run.
4. Inspect the two discrepancies in **Bug reports**. The product detail returns HTTP 202 in the demo. Inventory returns a stock count as a string.
5. Edit the project's target to `demo://corrected`. Rerun failed cases and compare the results. The dashboard reports measured pass rates and coverage from persisted results.

## Architecture and repository

```text
frontend/          React, TypeScript, Tailwind, Shadcn UI primitives, Monaco, Recharts, React Flow, Motion
backend/app/       FastAPI, SQLAlchemy, authorization, contracts, workers and intelligence
backend/migrations Alembic baseline
backend/tests/     Identity, contract execution, retrieval and orchestration tests
demo-api/          Isolated Fieldwork Store API
scripts/           Local startup, setup and reproducible evaluation
docs/              System design, API, configuration and verification
```

See the [architecture](docs/ARCHITECTURE.md), [ER diagram](docs/DATABASE_DESIGN.md), [agent workflow](docs/AI_AGENTS.md), [API reference](docs/API_REFERENCE.md), [security notes](docs/SECURITY.md), [testing guide](docs/TESTING.md), [evaluation](docs/EVALUATION.md), [deployment](docs/DEPLOYMENT.md) and [user guide](docs/USER_GUIDE.md).

## Configuration and verification

The [.env.example](.env.example) lists runtime settings. The core demo works without credentials. Set `LLM_PROVIDER` and `LLM_MODEL` and supply the applicable provider credentials for model-generated proposals, conversational answers and reviewable diffs. GitHub source import accepts a repository, branch and optional read-scoped token.

Checks exercise defensive, documented read-only API contracts against the bundled fixtures or operator-configured origins. See [PROGRESS.md](PROGRESS.md) for verification results and outstanding scope.
