"""Run a reproducible contract benchmark against the bundled SentriQ demo."""
import argparse
import json
import secrets
import statistics
import time
from urllib.parse import urlsplit

import httpx

CATALOG = {
    ("GET", "/store"), ("GET", "/products"), ("GET", "/products/{sku}"),
    ("GET", "/inventory/{sku}"), ("POST", "/customers"), ("POST", "/sessions"),
    ("GET", "/profile"), ("POST", "/orders"), ("DELETE", "/orders/{order_id}"),
}
CHECKABLE = {("GET", path) for path in ("/store", "/products", "/products/{sku}", "/inventory/{sku}")}
SEEDED = {("/products/{sku}", "status_code"), ("/inventory/{sku}", "json_schema")}
ACTIVE = {"queued", "running"}


def request(client, method, path, payload=None):
    response = client.request(method, path, json=payload)
    response.raise_for_status()
    return response.json() if response.content else None


def run(client, project_id, cases):
    start = time.monotonic()
    row = request(client, "POST", "test-runs", {"project_id": project_id, "test_ids": cases})
    while row["status"] in ACTIVE and time.monotonic() - start < 30:
        time.sleep(.1)
        row = request(client, "GET", "test-runs/" + row["id"])
    if row["status"] not in {"passed", "failed"}:
        raise RuntimeError(f"Run ended with status {row['status']}. Check the local worker and demo service.")
    return row, round((time.monotonic() - start) * 1000, 1)


def evaluated(client, project_id, cases, endpoints):
    created = []
    endpoints_by_id = {e["id"]: (e["method"], e["path"]) for e in endpoints}
    for case in cases:
        try:
            proposal = request(client, "POST", f"tests/{case['id']}/approve")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 422:
                raise
            continue
        created.append(proposal)
    if not created:
        raise RuntimeError("This generation strategy produced no approvable checks.")
    before, before_ms = run(client, project_id, [case["id"] for case in created])
    findings = {(row["path"], assertion["type"]) for row in before["results"]
                for assertion in row["assertions"] if not assertion["passed"]}
    request(client, "PATCH", "projects/" + project_id, {"base_url": "demo://corrected"})
    after, after_ms = run(client, project_id, [case["id"] for case in created])
    request(client, "PATCH", "projects/" + project_id, {"base_url": "demo://faulty"})
    before_cases = {row["test_id"] for row in before["results"] if row["status"] == "failed"}
    after_cases = {row["test_id"] for row in after["results"] if row["status"] == "passed"}
    checked = {endpoints_by_id[row["endpoint_id"]] for row in created}
    return {
        "generated_cases": len(cases),
        "approvable_cases": len(created),
        "validity_rate": len(created) / len(cases),
        "executable_endpoint_coverage": len(checked.intersection(CHECKABLE)) / len(CHECKABLE),
        "seeded_defect_detection_rate": len(findings.intersection(SEEDED)) / len(SEEDED),
        "observed_findings": sorted(findings),
        "corrected_false_positive_rate": after["failed"] / after["total"],
        "recovered_original_failures": len(before_cases.intersection(after_cases)),
        "faulty_passed": before["passed"],
        "faulty_failed": before["failed"],
        "corrected_passed": after["passed"],
        "corrected_failed": after["failed"],
        "faulty_mean_request_ms": round(statistics.mean(row["duration_ms"] for row in before["results"]), 1),
        "corrected_mean_request_ms": round(statistics.mean(row["duration_ms"] for row in after["results"]), 1),
        "faulty_wall_ms": before_ms,
        "corrected_wall_ms": after_ms,
    }


def evaluate(client, include_ai):
    nonce = secrets.token_hex(7)
    identity = request(client, "POST", "auth/register", {"name": "Evaluation",
        "email": f"evaluate-{nonce}@example.com", "password": secrets.token_urlsafe(32) + "aA1"})
    client.headers["Authorization"] = "Bearer " + identity["access_token"]
    workspace = request(client, "POST", "workspaces", {"name": "SentriQ evaluation"})
    try:
        project = request(client, "POST", "projects", {"workspace_id": workspace["id"], "name": "Synthetic storefront",
                          "environment": "local", "base_url": "demo://faulty"})
        pid = project["id"]
        spec = request(client, "POST", f"projects/{pid}/specifications/import", {"demo": True})
        endpoints = spec["endpoints"]
        discovered = {(row["method"], row["path"]) for row in endpoints}
        hits = len(discovered.intersection(CATALOG))
        start = time.monotonic()
        deterministic = request(client, "POST", "tests/generate", {"project_id": pid})
        timing = round((time.monotonic() - start) * 1000, 1)
        report = {"discovery_precision": hits / len(discovered), "discovery_recall": hits / len(CATALOG),
                  "discovered_operations": len(discovered), "deterministic": evaluated(client, pid, deterministic, endpoints)}
        report["deterministic"]["generation_ms"] = timing
        if include_ai:
            status = request(client, "GET", "ai/status")
            if not status["configured"]:
                raise RuntimeError("Configure an AI provider before running with --include-ai.")
            start = time.monotonic()
            proposed = request(client, "POST", "ai/natural-language-test", {"project_id": pid,
                "instruction": "Verify every storefront catalog, product and inventory GET response contract."})
            timing = round((time.monotonic() - start) * 1000, 1)
            report["ai"] = evaluated(client, pid, proposed["cases"], endpoints)
            report["ai"]["generation_ms"] = timing
            history = request(client, "GET", f"ai/agent-runs?project_id={pid}")
            report["ai"]["usage"] = next((row["usage"] for row in history if row.get("kind") == "test_generation"), {})
            # A single check per documented endpoint keeps the hybrid workload comparable.
            combined = {case["endpoint_id"]: case for case in [*deterministic, *proposed["cases"]]}
            report["hybrid"] = evaluated(client, pid, list(combined.values()), endpoints)
        return report
    finally:
        request(client, "DELETE", "workspaces/" + workspace["id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--include-ai", action="store_true")
    parser.add_argument("--assert-baseline", action="store_true", help="Fail unless the documented synthetic baseline is observed.")
    args = parser.parse_args()
    parts = urlsplit(args.base_url)
    if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost", "::1"} or parts.username or parts.password:
        parser.error("Use the local SentriQ instance serving the bundled demo.")
    with httpx.Client(base_url=args.base_url.rstrip("/") + "/api/v1/", timeout=40, trust_env=False) as client:
        report = evaluate(client, args.include_ai)
    print(json.dumps(report, indent=2))
    if args.assert_baseline:
        deterministic = report["deterministic"]
        if (report["discovered_operations"] != 9 or report["discovery_precision"] != 1
                or report["discovery_recall"] != 1 or deterministic["corrected_passed"] != 4
                or deterministic["corrected_failed"] != 0 or deterministic["faulty_passed"] != 2
                or deterministic["faulty_failed"] != 2 or deterministic["seeded_defect_detection_rate"] != 1
                or deterministic["recovered_original_failures"] != 2):
            raise SystemExit("The observed demo results did not match the expected contract baseline.")


if __name__ == "__main__":
    main()
