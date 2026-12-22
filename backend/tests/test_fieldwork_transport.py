"""Development workspaces can exercise Fieldwork without a separate HTTP service."""
import json

import httpx
import pytest
from fastapi import HTTPException

from backend.app import config, transport
from backend.app.contracts import discover


@pytest.fixture(autouse=True)
def local_demo(monkeypatch):
    monkeypatch.setattr(config, "PRODUCTION", False)
    monkeypatch.delenv("SENTRIQ_DEMO_ORIGIN", raising=False)

    def unexpected_network(*args):
        pytest.fail("The bundled Fieldwork demo must not open an HTTP connection.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", unexpected_network)


def test_bundled_demo_import_and_requests():
    spec = transport.exchange("demo://corrected", "GET", "/openapi.json", limit=800_000)
    assert spec["status_code"] == 200
    assert len(discover(json.dumps(spec["body"]))) == 9
    for base, status, stock in (("demo://faulty", 202, "18"), ("demo://corrected", 200, 18)):
        product = transport.exchange(base, "GET", "/products/P100", headers={"Accept": "application/json"})
        assert product["status_code"] == status
        assert product["body"]["sku"] == "P100"
        assert product["headers"]["content-type"] == "application/json"
        assert transport.exchange(base, "GET", "/inventory/P100")["body"]["available"] == stock
    assert transport.exchange("demo://corrected", "GET", "/products/unknown")["status_code"] == 404
    head = transport.exchange("demo://corrected", "HEAD", "/openapi.json")
    assert head["status_code"] == 200 and head["body"] is None


@pytest.mark.parametrize("method,path,options,status", [
    ("POST", "/customers", {}, 422),
    ("GET", "/store", {"headers": {"Host": "other.invalid"}}, 422),
    ("GET", "/store/", {}, 422),
    ("GET", "/products", {"limit": 1}, 413),
])
def test_bundled_demo_uses_runner_limits(method, path, options, status):
    with pytest.raises(HTTPException) as caught:
        transport.exchange("demo://faulty", method, path, **options)
    assert caught.value.status_code == status


def test_configured_demo_origin_does_not_fall_back(monkeypatch):
    monkeypatch.setenv("SENTRIQ_DEMO_ORIGIN", "http://demo:8010")

    def offline(self, request):
        assert str(request.url) == "http://demo:8010/corrected/store"
        raise httpx.ConnectError("Offline")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", offline)
    with pytest.raises(HTTPException) as caught:
        transport.exchange("demo://corrected", "GET", "/store")
    assert caught.value.status_code == 502


def test_invalid_demo_origin_is_still_rejected(monkeypatch):
    monkeypatch.setenv("SENTRIQ_DEMO_ORIGIN", "http://other.invalid")
    with pytest.raises(HTTPException) as caught:
        transport.exchange("demo://faulty", "GET", "/store")
    assert caught.value.status_code == 503


def test_production_rejects_bundled_demo(monkeypatch):
    monkeypatch.setattr(config, "PRODUCTION", True)
    with pytest.raises(HTTPException) as caught:
        transport.exchange("demo://corrected", "GET", "/store")
    assert caught.value.status_code == 403
