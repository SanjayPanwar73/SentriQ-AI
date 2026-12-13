# SentriQ implementation plan

The initial workspace contains the product brief. The implementation follows the developer workflow in that brief, starting with an independently runnable demonstration.

| Phase | Delivery | Verification |
| --- | --- | --- |
| Foundation | FastAPI service, SQLAlchemy persistence, account sessions, workspace roles, project management, React/TypeScript application shell | Authentication, isolation, CRUD and production build |
| Contract testing | OpenAPI import, endpoint explorer, bounded HTTP playground, generation from documented examples, review and approval, deterministic execution | Import synthetic catalog, send actual requests, inspect schema failures |
| Intelligence | Optional model adapters, structured test proposals, natural-language instructions, constrained orchestration | Provider test doubles, schema validation and credential-free operation |
| Automation | Saved suites, run lifecycle, progress updates, cancellation, rerun and comparisons | Execute against faulty and corrected demo implementations |
| Investigation | Persist redacted evidence, deduplicate failures, support source-grounded investigation | Inspect failed assertions, evidence and references within authorized project |
| Reporting | Dashboard metrics, evaluation script, execution history and regression reports | Compute metrics from persisted runs and reproducible evaluation |
| Delivery | Compose, CI, setup commands, architecture and operational documentation | Run available unit, integration, browser and build checks, record gaps |

The deterministic executor is independent of model providers. Only reviewed contract scenarios are eligible for automation. The local demo uses synthetic product data and observable contract discrepancies.
