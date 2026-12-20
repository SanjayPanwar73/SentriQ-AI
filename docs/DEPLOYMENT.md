# Deployment

## Docker

Run `python scripts/setup.py` followed by `docker compose up --build --wait`. The migration service upgrades the database before the API starts. The API serves the built frontend on loopback. PostgreSQL and Redis run on the Compose network. The worker and scheduler share runtime configuration and the migration state.

Setup preserves an existing `.env`. To use a separate generated configuration for Compose, run `python scripts/setup.py --output .sentriq/compose.env`, set `SENTRIQ_ENV_FILE` to `.sentriq/compose.env`, and pass `--env-file .sentriq/compose.env` to every Compose invocation. The container check uses this same approach with a job-specific Compose project and fresh credentials.

For a hosted installation, build `backend/Dockerfile` from the repository root, use a TLS reverse proxy, and configure a managed PostgreSQL database with pgvector and a private Redis broker. Run `python -m alembic upgrade head` during deployment, and start a persistent worker and one schedule poller. Set `APP_ENV=production`, `FRONTEND_URL`, `JWT_SECRET_KEY`, `ENCRYPTION_KEY`, `DATABASE_URL`, and `REDIS_URL` in the hosting environment. Configure a TLS-enabled SMTP account for recovery email.

To register an API the deployment operator controls, set `SENTRIQ_TARGETS` to a JSON map from an exact HTTPS origin to its public IPv4 address. Enter that origin as the project target. Keep the mapping current if the service changes addresses.

Render can host the FastAPI Docker service and a separate persistent background worker. Neon supports managed PostgreSQL connections and requires selecting the applicable connection string. A Vercel frontend deployment can build the Vite app if you configure same-origin rewrites for `/api/:path*`, documentation routes and SPA fallback. Keeping the frontend and API under one origin also supports secure refresh cookies. [Render FastAPI](https://render.com/docs/deploy-fastapi), [Neon connections](https://neon.com/docs/connect/connect-from-any-app), [Vercel Vite](https://vercel.com/docs/frameworks/frontend/vite).

## Staging CI

The optional manual workflow `staging-contract.yml` runs an existing approved suite. Configure a GitHub environment named `sentriq-staging`, set the SentriQ HTTPS origin, staging API HTTPS origin, project ID and suite ID as environment variables, and supply a dedicated SentriQ account through environment secrets. Give that account developer access only in the staging workspace. The SentriQ host must already be configured to execute against the authorized staging origin.
