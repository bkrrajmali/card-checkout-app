"""orders: owns the orders schema. Calls customers, catalog and inventory."""
from __future__ import annotations

from decimal import Decimal

from flask import Flask, g, jsonify, request

from ..common import DOWNSTREAM_TIMEOUT as TIMEOUT
from ..common import Database, call_service, log, log_fields, send_json, service_url

GST_RATE = Decimal("0.18")


def register(app: Flask, db: Database) -> None:
    customers_url, catalog_url, inventory_url = service_url("customers"), service_url("catalog"), service_url("inventory")

    @app.post("/orders/<order_id>/issue")
    def issue(order_id: str):
        order, _ = db.query_one("SELECT order_id, customer_id, sku, quantity, status FROM orders.card_orders WHERE order_id = %s", (order_id,))
        if not order:
            return jsonify(error="order_not_found", order_id=order_id), 404
        if order["status"] == "ISSUED":
            paid, _ = db.query_one("SELECT payment_id, total_due::text AS total_due, created_at::text AS created_at FROM orders.payments WHERE order_id = %s", (order_id,))
            return jsonify(error="already_issued", order_id=order_id, payment=paid), 409

        customer, _ = call_service("customers", f"{customers_url}/customers/{order['customer_id']}", TIMEOUT)
        if customer.get("kyc_status") != "VERIFIED":
            return jsonify(error="kyc_not_verified", order_id=order_id, kyc_status=customer.get("kyc_status")), 422
        product, _ = call_service("catalog", f"{catalog_url}/products/{order['sku']}", TIMEOUT)

        # 1. reserve the card (inventory owns the stock)
        status, reservation, _ = send_json("inventory", "POST", f"{inventory_url}/stock/{order['sku']}/reserve", TIMEOUT,
                                          {"order_id": order_id, "quantity": order["quantity"]})
        if status == 409:
            return jsonify(error="out_of_stock", order_id=order_id, inventory=reservation), 409

        # 2. take payment and mark the order issued, atomically
        fee = Decimal(str(product["annual_fee"])) * order["quantity"]
        gst = (fee * GST_RATE).quantize(Decimal("0.01"))

        def work(cur):
            cur.execute("UPDATE orders.card_orders SET status = 'ISSUED', issued_at = now() "
                        "WHERE order_id = %s AND status = 'AWAITING_CHECKOUT' RETURNING issued_at::text AS issued_at", (order_id,))
            updated = cur.fetchone()
            if not updated:
                raise RuntimeError("order changed during issuance")
            cur.execute("INSERT INTO orders.payments (order_id, customer_id, sku, annual_fee, gst, total_due, request_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING payment_id, total_due::text AS total_due, created_at::text AS created_at",
                        (order_id, order["customer_id"], order["sku"], fee, gst, fee + gst, g.request_id))
            return updated, cur.fetchone()

        try:
            updated, payment = db.transaction(work)
        except Exception as exc:
            # 3. compensate: give the card back so stock never leaks
            log.error("issuance failed, releasing reservation", extra=log_fields(order_id=order_id, error=type(exc).__name__))
            send_json("inventory", "POST", f"{inventory_url}/stock/{order['sku']}/release", TIMEOUT, {"order_id": order_id})
            if isinstance(exc, RuntimeError):
                return jsonify(error="already_issued", order_id=order_id), 409
            raise

        log.info("card issued", extra=log_fields(order_id=order_id, sku=order["sku"], payment_id=payment["payment_id"], total_due=payment["total_due"]))
        return jsonify(
            result="ISSUED",
            order={**order, "status": "ISSUED", "issued_at": updated["issued_at"]},
            payment={**payment, "currency": product["currency"], "annual_fee": str(fee), "gst_18pct": str(gst)},
            customer={"customer_id": customer["customer_id"], "full_name": customer["full_name"]},
            product={"sku": product["sku"], "name": product["name"]},
            inventory=reservation,
        ), 201

    @app.get("/payments")
    def recent_payments():
        limit = min(max(int(request.args.get("limit", "8")), 1), 100)
        rows, _ = db.query_all(
            "SELECT payment_id, order_id, customer_id, sku, total_due::text AS total_due, created_at::text AS created_at "
            "FROM orders.payments ORDER BY payment_id DESC LIMIT %s", (limit,))
        totals, _ = db.query_one("SELECT count(*)::int AS payment_count, coalesce(sum(total_due), 0)::text AS collected FROM orders.payments", ())
        return jsonify(payments=rows, **totals)

    @app.get("/orders")
    def recent_orders():
        limit = min(max(int(request.args.get("limit", "12")), 1), 100)
        rows, _ = db.query_all(
            "SELECT order_id, customer_id, sku, quantity, channel, status, created_at::text AS created_at FROM orders.card_orders "
            "ORDER BY created_at DESC, order_id LIMIT %s",
            (limit,),
        )
        total, _ = db.query_one("SELECT count(*)::int AS n FROM orders.card_orders", ())
        return jsonify(orders=rows, total=total["n"])

    @app.get("/orders/<order_id>/summary")
    def order_summary(order_id: str):
        order, db_ms = db.query_one(
            "SELECT order_id, customer_id, sku, quantity, channel, status, created_at::text AS created_at, issued_at::text AS issued_at "
            "FROM orders.card_orders WHERE order_id = %s",
            (order_id,),
        )
        if not order:
            return jsonify(error="order_not_found", order_id=order_id), 404

        customer, c_ms = call_service("customers", f"{customers_url}/customers/{order['customer_id']}", TIMEOUT)
        product, p_ms = call_service("catalog", f"{catalog_url}/products/{order['sku']}", TIMEOUT)
        stock, s_ms = call_service("inventory", f"{inventory_url}/stock/{order['sku']}", TIMEOUT)

        fee = Decimal(str(product["annual_fee"])) * order["quantity"]
        gst = (fee * GST_RATE).quantize(Decimal("0.01"))
        return jsonify(
            order=order,
            customer=customer,
            product=product,
            inventory=stock,
            pricing={"currency": product["currency"], "annual_fee": str(fee), "gst_18pct": str(gst), "total_due": str(fee + gst)},
            timings_ms={"orders_db": round(db_ms, 1), "customers": round(c_ms, 1), "catalog": round(p_ms, 1), "inventory": round(s_ms, 1)},
        )
