"""Run the public comparison in memory, without mounting either store on the API."""
import json
from types import SimpleNamespace

import httpx

from backend.fieldwork import storefront
from .contracts import bind_path, checks, discover, example_request


async def compare_storefronts():
    stores = {"faulty": storefront(True), "corrected": storefront(False)}
    endpoints = discover(json.dumps(stores["corrected"].openapi()))
    cases = []
    for row in endpoints:
        if row["method"] != "GET" or row["eligibility_reason"]:
            continue
        inputs = example_request(SimpleNamespace(**row))
        if inputs is None:
            continue
        path = bind_path(row["path"], inputs["path_params"])
        result = {"method": row["method"], "path": row["path"]}
        for name, app in stores.items():
            # The transport calls only this private ASGI app. No URL or input comes from the visitor.
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://fieldwork.invalid", trust_env=False) as client:
                response = await client.get(path, params=inputs["params"], headers=inputs["headers"])
            evidence = {"status_code": response.status_code, "body": response.json()}
            assertions = checks(row["expected_status"], row["response_schema"], evidence, [])
            failures = [
                f"Expected HTTP {item['expected']}, received {item['actual']}"
                if item["type"] == "status_code" else f"Response schema mismatch: {item['actual']}"
                for item in assertions if not item["passed"]
            ]
            result[name] = {"passed": not failures, "status_code": response.status_code, "failures": failures}
        cases.append(result)
    return {"operations": len(endpoints), "checks": cases}
