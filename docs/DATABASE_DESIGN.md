# Database design

Alembic manages the schema. Primary entities use UUID-formatted identifiers. Workspace/project foreign keys give ownership and cascade when a parent is deleted. Historical run results retain test IDs and snapshots for regression comparisons after edits.

```mermaid
erDiagram
    USERS ||--o{ AUTH_SESSIONS : holds
    AUTH_SESSIONS ||--o{ REFRESH_TOKENS : rotates
    USERS ||--o{ WORKSPACE_MEMBERS : joins
    WORKSPACES ||--o{ WORKSPACE_MEMBERS : has
    WORKSPACES ||--o{ PROJECTS : contains
    WORKSPACES ||--o{ AUDIT_LOGS : records
    WORKSPACES ||--o{ WORKSPACE_INVITATIONS : issues
    PROJECTS ||--o{ ENVIRONMENT_VARIABLES : configures
    PROJECTS ||--o{ API_SPECIFICATIONS : versions
    PROJECTS ||--o{ API_ENDPOINTS : discovers
    API_ENDPOINTS ||--o{ TEST_CASES : anchors
    PROJECTS ||--o{ TEST_SUITES : groups
    PROJECTS ||--o{ TEST_RUNS : executes
    TEST_RUNS ||--o{ TEST_RESULTS : persists
    PROJECTS ||--o{ BUG_REPORTS : tracks
    PROJECTS ||--o{ WORKFLOWS : defines
    WORKFLOWS ||--o{ WORKFLOW_RUNS : executes
    PROJECTS ||--o{ SCHEDULED_JOBS : schedules
    PROJECTS ||--o| REPOSITORIES : references
    PROJECTS ||--o{ REPOSITORY_FILES : indexes
    REPOSITORY_FILES ||--o{ CODE_EMBEDDINGS : chunks
    PROJECTS ||--o{ AGENT_RUNS : traces
    PROJECTS ||--o{ AI_MESSAGES : stores
```

Parameters, assertions, ordered suite membership, workflow graphs and historical run plans use bounded JSON columns. PostgreSQL stores 256-dimensional code vectors in pgvector. SQLite stores the same vectors as JSON and ranks them in the service.
