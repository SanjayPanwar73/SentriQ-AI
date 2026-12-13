# Architecture

```mermaid
flowchart LR
    Browser["React console"] --> API["FastAPI /api/v1"]
    API --> Identity["Auth and workspace roles"]
    API --> Import["Contract import and discovery"]
    API --> Run["Approved run planner"]
    API --> Graph["LangGraph test proposals"]
    API --> Source["Source indexing and retrieval"]
    Identity --> DB[("SQLite or PostgreSQL")]
    Import --> DB
    Source --> DB
    Source --> Github["GitHub commit snapshot"]
    Graph --> Model["Configured model provider"]
    Graph --> DB
    Run --> Worker["Bounded local worker or Celery"]
    Redis[("Redis broker")] --- Worker
    Worker --> Target["Fieldwork demo or configured API"]
    Worker --> DB
    Scheduler["Regression scheduler"] --> Run
    DB --> API
```

The application stores project ownership and permissions in the database. Contract import expands bounded same-document references and records changes across versions. The execution planner snapshots reviewed requests and assertions. HTTPX sends requests, the assertion engine evaluates the observed response, and failures are grouped by a stable signature. The API exposes run results, progress events and aggregates.

```mermaid
sequenceDiagram
    actor Developer
    participant Console
    participant API
    participant Worker
    participant Store
    Developer->>Console: Approve cases and start run
    Console->>API: POST /test-runs
    API-->>Console: Queued run
    API->>Worker: Dispatch reviewed run plan
    Worker->>Store: Documented HTTP request
    Store-->>Worker: Actual status, headers and body
    Worker->>API: Persist assertions and finding evidence
    Console->>API: Read progress and result
    API-->>Console: Outcome and supporting evidence
```

SQLite serves a local single-process installation. Compose runs PostgreSQL and Redis with a separate Celery worker and schedule poller. The database is the source of truth for run and authorization state. Larger installations should monitor queue latency, database growth, response retention and per-project throughput.
