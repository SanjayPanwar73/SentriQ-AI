"""Bounded OpenAPI discovery and deterministic response assertions."""
import json
import re
from urllib.parse import quote

import yaml
from fastapi import HTTPException
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

METHODS = {"get", "head", "post", "put", "patch", "delete", "options"}
READ_METHODS = {"GET", "HEAD"}
PATH = re.compile(r"/(?:[A-Za-z0-9._~{}-]+/)*[A-Za-z0-9._~{}-]*\Z")
IDENT = re.compile(r"[A-Za-z0-9_.-]{1,80}\Z")
PRIVATE = re.compile(r"password|passwd|secret|token|credential|cookie|authorization|api.?key|private.?key", re.I)
TOKEN_TEXT = re.compile(
    r"(?i)\bbearer\s+[\w.~/+=-]+|\beyJ[\w-]+\.[\w-]+\.[\w-]+"
    r"|\b(?:gh[pousr]_|github_pat_|sk-|AIza|AKIA)[a-z0-9_-]{12,}\b"
    r"|\b(?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*['\"]?[^\s'\"]{6,}"
)


def invalid(message):
    raise HTTPException(422, message)


def redact(value):
    if isinstance(value, dict):
        return {key: "[redacted]" if PRIVATE.search(str(key)) else redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return TOKEN_TEXT.sub("[redacted]", value)
    return value


def check_path(path):
    if (not isinstance(path, str) or len(path) > 512 or not PATH.fullmatch(path)
            or "//" in path or any(p in {".", ".."} for p in path.split("/"))):
        invalid("Endpoint path must be an absolute path inside the configured API.")
    for segment in path.split("/"):
        if ("{" in segment or "}" in segment) and not re.fullmatch(r"\{[A-Za-z0-9_-]+\}", segment):
            invalid("A path placeholder must occupy an entire path segment.")


def parse_document(content):
    if not content or len(content.encode()) > 800_000:
        invalid("Provide an OpenAPI document under 800 KB.")
    try:
        if content.lstrip().startswith("{"):
            document = json.loads(content)
        else:
            for token in yaml.scan(content):
                if isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken, yaml.tokens.TagToken)):
                    invalid("YAML aliases, anchors and explicit tags are unsupported.")
            document = yaml.safe_load(content)
        # Reject non-JSON YAML values, recursive inputs and extreme nesting.
        json.dumps(document, allow_nan=False)
        stack, nodes = [(document, 0)], 0
        while stack:
            value, depth = stack.pop()
            nodes += 1
            if depth > 40 or nodes > 20000:
                invalid("Specification exceeds the supported structural limits.")
            if isinstance(value, dict):
                stack.extend((v, depth + 1) for v in value.values())
            elif isinstance(value, list):
                stack.extend((v, depth + 1) for v in value)
    except (ValueError, TypeError, RecursionError, yaml.YAMLError):
        invalid("The specification must be valid JSON or YAML.")
    if not isinstance(document, dict) or not str(document.get("openapi", "")).startswith("3."):
        invalid("An OpenAPI 3.x document is required.")
    if not isinstance(document.get("paths"), dict) or len(document["paths"]) > 250:
        invalid("The specification must contain at most 250 paths.")
    return document


def expand(value, document, budget, trail=()):
    budget[0] -= 1
    if budget[0] < 0 or len(trail) > 20:
        invalid("The expanded contract exceeds the supported structural limits.")
    if isinstance(value, list):
        return [expand(v, document, budget, trail) for v in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        ref = value["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/") or ref in trail:
            invalid("Only non-recursive references inside this document are supported.")
        target = document
        for part in ref[2:].split("/"):
            if not isinstance(target, dict) or part.replace("~1", "/").replace("~0", "~") not in target:
                invalid("A local OpenAPI reference could not be resolved.")
            target = target[part.replace("~1", "/").replace("~0", "~")]
        result = expand(target, document, budget, (*trail, ref))
        return result
    return {str(k): expand(v, document, budget, trail) for k, v in value.items()}


def safe_schema(schema):
    # Avoid unbounded regular expressions, remote lookups and combinatorial
    # validation on user-supplied specifications. Unsupported assertions remain
    # visible as an eligibility reason in the Explorer.
    if schema is None:
        return
    scalar = {"type", "required", "enum", "const", "minimum", "maximum", "exclusiveMinimum",
              "exclusiveMaximum", "minItems", "maxItems", "minLength", "maxLength", "minProperties",
              "maxProperties", "multipleOf", "title", "description", "default", "examples", "example",
              "deprecated", "readOnly", "writeOnly", "format", "nullable"}
    def walk(current, depth=0):
        if isinstance(current, bool):
            return
        if not isinstance(current, dict) or depth > 20:
            raise ValueError("Unsupported response schema structure")
        for key, value in current.items():
            if key == "properties" and isinstance(value, dict):
                for child in value.values():
                    walk(child, depth + 1)
            elif key in {"items", "additionalProperties"}:
                walk(value, depth + 1)
            elif key not in scalar and not key.startswith("x-"):
                raise ValueError(f"Unsupported response schema keyword: {key}")
        if current.get("nullable") is True and isinstance(current.get("type"), str):
            current["type"] = [current["type"], "null"]
    walk(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError("Invalid response schema") from exc


def schema_for_storage(schema):
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key == "properties":
            result[key] = {name: schema_for_storage(child) for name, child in value.items()}
        elif key in {"items", "additionalProperties"}:
            result[key] = schema_for_storage(value)
        elif key not in {"examples", "example", "default", "description", "title"} and not key.startswith("x-"):
            result[key] = redact(value)
    return result


def discover(content):
    document = parse_document(content)
    rows = []
    budget = [45000]
    try:
        for path, item in document["paths"].items():
            check_path(path)
            if not isinstance(item, dict):
                invalid("Each path item must be an object.")
            for verb, operation in item.items():
                if verb not in METHODS:
                    continue
                operation = expand(operation, document, budget)
                responses = operation["responses"]
                valid = sorted(int(k) for k in responses if re.fullmatch(r"2\d\d", str(k)))
                status = valid[0] if valid else None
                response = responses.get(str(status), responses.get(status, {}))
                media = response.get("content", {})
                json_type = next((k for k in media if k == "application/json" or k.endswith("+json")), None)
                schema = media[json_type].get("schema") if json_type else None
                params = {}
                for p in [*expand(item.get("parameters", []), document, budget), *operation.get("parameters", [])]:
                    if not IDENT.fullmatch(str(p["name"])):
                        invalid("Invalid parameter name.")
                    params[(p["in"], p["name"])] = p
                reason = ""
                if verb.upper() not in READ_METHODS:
                    reason = "This operation changes state or uses an unsupported method."
                elif operation.get("security", document.get("security", [])):
                    reason = "Authenticated operations need a credential binding."
                elif not status:
                    reason = "The contract has no concrete success status."
                try:
                    safe_schema(schema)
                    schema = schema_for_storage(schema)
                except ValueError as exc:
                    reason = reason or str(exc)
                    schema = None
                rows.append({"method": verb.upper(), "path": path, "summary": redact(str(operation.get("summary") or operation.get("operationId") or path)[:180]),
                             "description": redact(str(operation.get("description", ""))[:2000]), "expected_status": status,
                             "response_schema": schema,
                             "parameters": [redact(p) if not PRIVATE.search(p["name"]) else
                                            {k: p[k] for k in ("name", "in", "required") if k in p} for p in params.values()],
                             "eligibility_reason": reason})
                if len(rows) > 400:
                    invalid("Import at most 400 operations per specification.")
    except (KeyError, AttributeError, TypeError, RecursionError):
        invalid("Malformed OpenAPI operation, response or parameter.")
    if not rows:
        invalid("The specification contains no supported HTTP operations.")
    return rows


def example_request(endpoint):
    request = {"params": {}, "path_params": {}, "headers": {}}
    for p in endpoint.parameters:
        if not p.get("required") and p.get("in") != "path":
            continue
        field = {"path": "path_params", "query": "params", "header": "headers"}.get(p["in"])
        schema = p.get("schema", {})
        values = schema.get("examples") or schema.get("enum") or []
        example = p.get("example", schema.get("example", schema.get("default", values[0] if values else None)))
        if field is None or example is None or PRIVATE.search(p["name"]):
            return None
        if not isinstance(example, (bool, int, float, str)):
            return None
        value = str(example)
        if not value or len(value) > 512 or value == "[redacted]":
            return None
        request[field][p["name"]] = value
    try:
        bind_path(endpoint.path, request["path_params"])
    except HTTPException:
        return None
    return request


def bind_path(template, values):
    check_path(template)
    required = re.findall(r"\{([A-Za-z0-9_-]+)\}", template)
    if set(required) != set(values):
        invalid("Provide exactly the documented path parameters.")
    path = template
    for key in required:
        value = str(values[key])
        if not re.fullmatch(r"[A-Za-z0-9_.~-]{1,128}", value) or value in {".", ".."}:
            invalid("Path parameters must be single URL-safe identifiers.")
        path = path.replace("{" + key + "}", quote(value, safe=""))
    return path


def checks(expected_status, schema, evidence, custom):
    results = [{"type": "status_code", "passed": evidence["status_code"] == expected_status,
                "expected": expected_status, "actual": evidence["status_code"]}]
    body = evidence["body"]
    if schema is not None:
        error = next(Draft202012Validator(schema).iter_errors(body), None)
        location = "/" + "/".join(str(x) for x in error.absolute_path) if error else None
        results.append({"type": "json_schema", "passed": error is None, "expected": "Documented response schema",
                        "actual": f"{location} violates {error.validator}" if error else "Schema matched"})
    for assertion in custom:
        kind = assertion["type"]
        expected = assertion.get("expected")
        if kind == "response_time":
            actual = evidence["duration_ms"]
            passed = actual <= expected
        elif kind == "header":
            actual = evidence["headers"].get(assertion["field"].lower())
            passed = actual == expected
        else:
            actual, found = body, True
            for part in assertion["field"].split("."):
                if isinstance(actual, dict) and part in actual:
                    actual = actual[part]
                elif isinstance(actual, list) and part.isdecimal() and int(part) < len(actual):
                    actual = actual[int(part)]
                else:
                    actual, found = None, False
                    break
            if kind == "field_exists":
                passed, expected = found, "Present"
            elif kind == "array_length":
                passed = found and isinstance(actual, list) and len(actual) == expected
                actual = len(actual) if isinstance(actual, list) else actual
            else:
                passed = found and type(actual) is type(expected) and actual == expected
        results.append({"type": kind, "field": assertion.get("field"), "expected": expected, "actual": redact(actual), "passed": passed})
    return results
