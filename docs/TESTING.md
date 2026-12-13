# Testing

Run these commands from the repository root after installing backend and frontend dependencies.

```sh
python -m pip install -r backend/requirements-dev.txt
python -m ruff check backend demo-api scripts
python -m pytest backend/tests --cov=backend.app --cov-report=term-missing
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend run e2e
```

Backend tests cover role isolation, refresh and recovery, data validation, structured output, source filtering and real loopback HTTP against both demo implementations. Browser tests cover the full user journey through the built console. The [evaluation script](../scripts/evaluate.py) can also be run against the local or Compose instance and reports observed metrics.

The local verification used Microsoft Edge through `SENTRIQ_BROWSER_CHANNEL=msedge`. Playwright starts isolated API and demo processes on ports 8020 and 8021. Set `SENTRIQ_E2E_STATE` to a fresh writable directory if the default state directory is unavailable.
