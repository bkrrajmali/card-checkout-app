"""gateway: the edge. Serves the web page and /checkout, and calls orders. No database."""
from __future__ import annotations

import os
import time

from flask import Flask, g, jsonify, request, send_from_directory

from ..common import call_service, log, log_fields, send_json, service_url


def register(app: Flask) -> None:
    orders_url = service_url("orders")
    gateway_timeout = float(os.environ.get("GATEWAY_TIMEOUT_SECONDS", "8"))

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/api/orders")
    def list_orders():
        # Recent orders for the web app's order picker (and quick dummy-data checks).
        limit = min(max(int(request.args.get("limit", "12")), 1), 100)
        body, _ = call_service("orders", f"{orders_url}/orders?limit={limit}", gateway_timeout)
        return jsonify(body)

    @app.post("/checkout")
    def issue_card():
        # The write path: actually issue the card (reserve stock, take payment).
        order_id = (request.get_json(silent=True) or {}).get("order_id") or request.args.get("order_id", "")
        if not order_id:
            return jsonify(error="order_id_required"), 400
        status, body, ms = send_json("orders", "POST", f"{orders_url}/orders/{order_id}/issue", gateway_timeout)
        log.info("card issuance", extra=log_fields(order_id=order_id, status=status, result=body.get("error") or "issued", latency_ms=round(ms, 1)))
        return jsonify(request_id=g.request_id, **body), status

    @app.get("/api/payments")
    def list_payments():
        limit = min(max(int(request.args.get("limit", "8")), 1), 100)
        body, _ = call_service("orders", f"{orders_url}/payments?limit={limit}", gateway_timeout)
        return jsonify(body)

    @app.get("/checkout")
    def checkout():
        order_id = request.args.get("order_id", "ORD-1001")
        started = time.perf_counter()
        summary, orders_ms = call_service("orders", f"{orders_url}/orders/{order_id}/summary", gateway_timeout)
        total_ms = round((time.perf_counter() - started) * 1000, 1)
        if summary["order"].get("status") == "ISSUED":
            status = "ISSUED"
        else:
            status = "CONFIRMED" if summary["inventory"]["in_stock"] else "WAITLISTED"
        log.info("checkout completed", extra=log_fields(order_id=order_id, checkout_status=status, latency_ms=total_ms))
        return jsonify(
            request_id=g.request_id,
            checkout_status=status,
            order=summary["order"],
            customer=summary["customer"],
            product=summary["product"],
            inventory=summary["inventory"],
            pricing=summary["pricing"],
            timings_ms={"gateway_total": total_ms, "orders": round(orders_ms, 1), **summary["timings_ms"]},
        )
