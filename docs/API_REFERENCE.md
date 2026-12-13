# API reference

The versioned API is under `/api/v1`. FastAPI publishes the live operation and validation schemas at `/docs` and `/openapi.json`. Protected requests use `Authorization: Bearer <access_token>`. Refresh and logout use the session cookie issued on sign-in.

| Area | Routes |
| --- | --- |
| Identity | `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/me`, `/auth/sessions`, password reset routes |
| Workspace | `/workspaces`, members, invitations and audit under a workspace ID |
| Projects | `/projects?workspace_id=…`, project details and environment variables |
| Discovery | `/projects/{id}/specifications/import` (OpenAPI or Postman), `/projects/{id}/endpoints`, `/endpoints` (manual creation), `/endpoints/{id}` |
| Playground | `/requests/execute`, `/requests/history` |
| Testing | `/tests`, `/tests/generate`, `/tests/{id}/approve`, `/test-suites`, `/test-runs` |
| Results | `/test-runs/{id}/results`, `/events`, `/cancel`, `/rerun-failed`, `/compare?baseline=…` under a run |
| Findings | `/bugs`, `/bugs/{id}/analyze`, `/bugs/{id}/recommend-fix` |
| Intelligence | `/ai/status`, `/ai/natural-language-test`, `/ai/chat`, `/ai/agent-runs` |
| Source | `/repositories/connect`, `/repositories/index`, `/repositories/files`, `/repositories/search` |
| Automation | `/workflows`, `/workflows/{id}/execute`, `/workflow-runs`, `/schedules` |
| Analytics | `/analytics/overview`, `/analytics/performance`, `/analytics/coverage`, `/analytics/flaky` |

Project-scoped collection endpoints accept `project_id` unless the project is in the URL. Paginated quality lists use `limit` and `offset`. Errors return `detail` as a message or a list of validation issues.
