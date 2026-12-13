"""Convert Postman collection metadata into the same bounded contract representation."""
import json
import re
from urllib.parse import urlsplit

from fastapi import HTTPException

from .contracts import IDENT, METHODS, PRIVATE, check_path, invalid


BASE_TEMPLATE = re.compile(r"^\{\{[A-Za-z_][A-Za-z0-9_]*\}\}(?=/|$)")
PATH_TEMPLATE = re.compile(r"(?<=/)(?::([A-Za-z0-9_-]+)|\{\{([A-Za-z0-9_-]+)\}\})(?=/|$)")


def path_and_params(url):
    url = {"raw": url} if isinstance(url, str) else url
    if not isinstance(url, dict):
        raise ValueError("Request needs a URL")
    segments = url.get("path")
    if isinstance(segments, list) and all(isinstance(segment, str) for segment in segments):
        path = "/" + "/".join(segments)
    elif isinstance(segments, str):
        path = "/" + segments.lstrip("/")
    else:
        raw = BASE_TEMPLATE.sub("", url.get("raw", ""))
        parsed = urlsplit(raw)
        path = parsed.path or "/"
        if not path.startswith("/"):
            raise ValueError("Unsupported Postman path")
    path = PATH_TEMPLATE.sub(lambda m: "{" + (m[1] or m[2]) + "}", path)
    check_path(path)
    variables = {row["key"]: row for row in url.get("variable", []) if isinstance(row, dict) and "key" in row}
    params = []
    for name in re.findall(r"\{([^{}]+)\}", path):
        param = {"name": name, "in": "path", "required": True, "schema": {"type": "string"}}
        value = variables.get(name, {}).get("value")
        if isinstance(value, str) and IDENT.fullmatch(value) and not PRIVATE.search(name):
            param["example"] = value
        params.append(param)
    # Keep query names only. Collection exports often carry live credential values.
    for query in url.get("query", []):
        if not isinstance(query, dict) or query.get("disabled"):
            continue
        name = query.get("key")
        if isinstance(name, str) and IDENT.fullmatch(name) and not PRIVATE.search(name):
            params.append({"name": name, "in": "query", "schema": {"type": "string"}})
    return path, params


def collection_as_openapi(content):
    if len(content.encode()) > 800_000:
        invalid("Provide a Postman collection under 800 KB.")
    try:
        data = json.loads(content)
        if not data["info"]["schema"].endswith(("v2.1.0/collection.json", "v2.0.0/collection.json")):
            raise ValueError("Unsupported collection format")
        stack = [(data["item"], data.get("auth"), 0)]
        paths = {}
        seen = 0
        while stack:
            items, inherited_auth, depth = stack.pop()
            if not isinstance(items, list) or depth > 20:
                raise ValueError("Unsupported folder structure")
            for item in items:
                seen += 1
                if seen > 1000:
                    raise ValueError("Collection exceeds the item limit")
                if "item" in item:
                    stack.append((item["item"], item.get("auth") or inherited_auth, depth + 1))
                    continue
                request = item["request"]
                if isinstance(request, str):
                    request = {"url": request, "method": "GET"}
                method = request.get("method", "GET").lower()
                if method not in METHODS:
                    continue
                try:
                    path, parameters = path_and_params(request["url"])
                except HTTPException:
                    continue
                responses = {str(r["code"]): {"description": "Saved Postman response"}
                             for r in item.get("response", []) if isinstance(r, dict) and
                             type(r.get("code")) is int and 100 <= r["code"] <= 599}
                operation = {"summary": str(item.get("name") or path)[:180], "parameters": parameters,
                             "responses": responses}
                auth = request.get("auth") or inherited_auth
                header_auth = any(PRIVATE.search(str(h.get("key", ""))) and not h.get("disabled")
                                  for h in request.get("header", []) if isinstance(h, dict))
                if header_auth or (isinstance(auth, dict) and auth.get("type") != "noauth"):
                    operation["security"] = [{"postmanAuth": []}]
                paths.setdefault(path, {}).setdefault(method, operation)
        return json.dumps({"openapi": "3.1.0", "info": {"title": "Imported Postman collection", "version": "1"},
                           "paths": paths})
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        invalid("Provide a valid Postman Collection v2.1 or v2.0 JSON export.")
