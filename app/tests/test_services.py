"""Fast checks that need no database: every service starts, and gateway's checkout logic is right."""
from importlib import import_module

import pytest

from bankapp.common import UpstreamError, create_app


class FakeDatabase:
    """Answers every query with the same row (or nothing)."""

    def __init__(self, row=None):
        self.row = row

    def query_one(self, _sql, _params):
        return (dict(self.row) if self.row else None), 1.0


def client(service, *args):
    app = create_app()
    import_module(f"bankapp.services.{service}").register(app, *args)
    return app.test_client()


@pytest.mark.parametrize("service", ["gateway", "orders", "customers", "catalog", "inventory"])
def test_service_starts_and_is_healthy(service):
    args = () if service == "gateway" else (FakeDatabase(),)
    assert client(service, *args).get("/healthz").status_code == 200


@pytest.mark.parametrize(
    "service, path",
    [
        ("orders", "/orders/NOPE/summary"),
        ("customers", "/customers/NOPE"),
        ("catalog", "/products/NOPE"),
        ("inventory", "/stock/NOPE"),
    ],
)
def test_unknown_id_is_404(service, path):
    assert client(service, FakeDatabase()).get(path).status_code == 404


@pytest.mark.parametrize(
    "order_status, in_stock, expected",
    [
        ("AWAITING_CHECKOUT", True, "CONFIRMED"),
        ("AWAITING_CHECKOUT", False, "WAITLISTED"),
        ("ISSUED", False, "ISSUED"),
    ],
)
def test_checkout_status(monkeypatch, order_status, in_stock, expected):
    summary = {
        "order": {"status": order_status},
        "customer": {},
        "product": {},
        "inventory": {"in_stock": in_stock},
        "pricing": {},
        "timings_ms": {},
    }
    monkeypatch.setattr("bankapp.services.gateway.call_service", lambda *_: (summary, 1.0))
    response = client("gateway").get("/checkout?order_id=ORD-1002")
    assert response.status_code == 200
    assert response.get_json()["checkout_status"] == expected


def test_checkout_reports_a_failing_dependency(monkeypatch):
    def fail(*_):
        raise UpstreamError("inventory", None, "ConnectionError", via="orders")

    monkeypatch.setattr("bankapp.services.gateway.call_service", fail)
    response = client("gateway").get("/checkout")
    assert response.status_code == 503
    assert response.get_json()["dependency"] == "inventory"
