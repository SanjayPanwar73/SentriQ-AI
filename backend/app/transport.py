"""HTTP transport for operator-registered targets. User URLs never select a socket."""
import ipaddress
import json
import os
import re
import time
from functools import cache
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from backend.fieldwork import storefront
from . import config
from .contracts import PRIVATE, READ_METHODS, bind_path, invalid, redact

RESPONSE_LIMIT = 256 * 1024
SAFE_HEADERS = {"accept", "accept-language", "if-none-match"}
_demo_storefront = cache(storefront)


def target(base_url):
    if base_url in {"demo://faulty", "demo://corrected"}:
        if config.PRODUCTION:
            raise HTTPException(403, "The synthetic demo is available in development only.")
        origin = os.getenv("SENTRIQ_DEMO_ORIGIN")
        if origin is None:
            return None, {}, {}
        origin = origin.rstrip("/")
        parts = urlsplit(origin)
        if (parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost", "::1", "demo"}
                or parts.username or parts.password or parts.path or parts.query or parts.fragment):
            raise HTTPException(503, "The demonstration service origin is misconfigured.")
        return f"{origin}/{base_url.split('://')[1]}", {}, {}
    parts = urlsplit(base_url)
    try:
        origin = f"https://{parts.hostname}"
        if (base_url.rstrip("/") != origin or parts.port is not None
                or not parts.hostname or not re.fullmatch(r"[a-z0-9.-]+", parts.hostname)):
            raise ValueError
        allowed = json.loads(os.getenv("SENTRIQ_TARGETS", "{}"))
        ip = ipaddress.ip_address(allowed[origin])
        if (ip.version != 4 or not ip.is_global or ip.is_multicast or ip.is_reserved
                or ip.is_loopback or ip.is_link_local):
            raise ValueError
    except (TypeError, KeyError, ValueError):
        raise HTTPException(403, "The API origin has no operator-approved public HTTPS address.")
    return f"https://{ip}", {"host": parts.hostname}, {"sni_hostname": parts.hostname.encode("ascii")}


def exchange(base_url, method, path, params=None, headers=None, limit=RESPONSE_LIMIT):
    origin, fixed_headers, extensions = target(base_url)
    if method not in READ_METHODS:
        invalid("Only read-only contract operations are executable.")
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    if set(headers) - SAFE_HEADERS or any("\r" in v or "\n" in v or len(v) > 512 for v in headers.values()):
        invalid("The HTTP header is unsupported. Use Accept, Accept-Language or If-None-Match.")
    request_headers = {"accept": "application/json", **headers, **fixed_headers, "accept-encoding": "identity"}
    started = time.monotonic()
    try:
        if origin is None:
            # Run only the private Fieldwork app, preserving the demo service's mount path.
            from fastapi.testclient import TestClient

            origin = "/" + base_url.removeprefix("demo://")
            client = TestClient(_demo_storefront(base_url == "demo://faulty"), root_path=origin,
                                follow_redirects=False, raise_server_exceptions=False)
        else:
            client = httpx.Client(timeout=httpx.Timeout(5, connect=3), follow_redirects=False, trust_env=False)
        with client:
            with client.stream(method, origin + path, params=params, headers=request_headers, extensions=extensions) as response:
                if 300 <= response.status_code < 400 and response.status_code != 304:
                    raise HTTPException(422, "Redirect responses are refused by the runner.")
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise HTTPException(422, "The target must honor the identity transfer encoding.")
                data = bytearray()
                for chunk in response.iter_raw():
                    if time.monotonic() - started > 15:
                        raise HTTPException(504, "The target exceeded the request deadline.")
                    if len(data) + len(chunk) > limit:
                        raise HTTPException(413, "The target response exceeded the size limit.")
                    data.extend(chunk)
                try:
                    body = json.loads(data) if data else None
                    json.dumps(body, allow_nan=False)
                except (UnicodeError, ValueError, RecursionError):
                    body = data[:16384].decode("utf-8", errors="replace")
                response_headers = {k: v[:512] for k, v in response.headers.items()
                                    if k in {"content-type", "content-length", "cache-control", "etag", "date"}}
                return {"method": method, "path": path, "status_code": response.status_code,
                        "duration_ms": round((time.monotonic() - started) * 1000, 1),
                        "headers": response_headers, "body": body}
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "The configured target timed out.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not contact the configured API target.") from exc


def execute_request(base_url, endpoint, inputs):
    if endpoint.eligibility_reason:
        invalid(endpoint.eligibility_reason)
    path = bind_path(endpoint.path, inputs.get("path_params", {}))
    params = inputs.get("params", {})
    documented = {p["name"] for p in endpoint.parameters if p.get("in") == "query"}
    if set(params) - documented or any(PRIVATE.search(k) for k in params):
        invalid("Use documented, non-secret query parameters.")
    return exchange(base_url, endpoint.method, path, params, inputs.get("headers"))


def stored_response(evidence):
    result = redact(evidence)
    if isinstance(result["body"], str):
        result["body"] = "[text response omitted from stored evidence]"
    if len(json.dumps(result["body"])) > 32000:
        result["body"] = {"truncated": True, "detail": "Body exceeded the evidence retention limit."}
    return result
