"""Run an existing approved suite in an explicitly configured staging project."""
import os
import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx


def required(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} in the staging workflow environment.")
    return value


def main():
    service = required("SENTRIQ_SERVICE_URL").rstrip("/")
    origin = required("SENTRIQ_STAGING_ORIGIN").rstrip("/")
    for url in (service, origin):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.path:
            raise RuntimeError("Configure two HTTPS origins.")
    project = str(UUID(required("SENTRIQ_PROJECT_ID")))
    suite = str(UUID(required("SENTRIQ_SUITE_ID")))
    with httpx.Client(base_url=service + "/api/v1/", timeout=20, trust_env=False) as client:
        def request(method, path, body=None):
            response = client.request(method, path, json=body)
            if not response.is_success:
                raise RuntimeError(f"SentriQ returned HTTP {response.status_code}.")
            return response.json() if response.content else None

        session = request("POST", "auth/login", {"email": required("SENTRIQ_CI_EMAIL"), "password": required("SENTRIQ_CI_PASSWORD")})
        client.headers["Authorization"] = "Bearer " + session["access_token"]
        try:
            config = request("GET", f"projects/{project}")
            if config["environment"].lower() != "staging" or config["base_url"].rstrip("/") != origin:
                raise RuntimeError("The SentriQ project must match the configured staging origin.")
            suites = request("GET", f"test-suites?project_id={project}&limit=100")
            if suite not in {row["id"] for row in suites}:
                raise RuntimeError("The suite does not belong to the configured project.")
            job = request("POST", f"test-suites/{suite}/execute")
            deadline = time.monotonic() + 180
            while job["status"] in {"queued", "running"} and time.monotonic() < deadline:
                time.sleep(2)
                job = request("GET", f"test-runs/{job['id']}")
            print(f"SentriQ run {job['id']}: {job['status']}, {job['passed']} passed, {job['failed']} failed.")
            return 0 if job["status"] == "passed" else 1
        finally:
            request("POST", "auth/logout")


if __name__ == "__main__":
    raise SystemExit(main())
