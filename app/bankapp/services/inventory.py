"""inventory: owns the inventory schema (stock and reservations)."""
from __future__ import annotations

from flask import Flask, jsonify, request

from ..common import Database, log, log_fields


def register(app: Flask, db: Database) -> None:
    @app.post("/stock/<sku>/reserve")
    def reserve(sku: str):
        req = request.get_json(silent=True) or {}
        order_id, qty = req.get("order_id"), int(req.get("quantity", 1))
        if not order_id or qty < 1:
            return jsonify(error="order_id_and_quantity_required"), 400

        def work(cur):
            cur.execute("SELECT order_id, quantity FROM inventory.reservations WHERE order_id = %s", (order_id,))
            if cur.fetchone():
                return 200, "already_reserved"  # idempotent retry
            cur.execute("SELECT available_units, reserved_units FROM inventory.card_stock WHERE sku = %s FOR UPDATE", (sku,))
            row = cur.fetchone()
            if not row:
                return 404, "sku_not_stocked"
            if row["available_units"] - row["reserved_units"] < qty:
                return 409, "out_of_stock"
            cur.execute("UPDATE inventory.card_stock SET reserved_units = reserved_units + %s, updated_at = now() WHERE sku = %s", (qty, sku))
            cur.execute("INSERT INTO inventory.reservations (order_id, sku, quantity) VALUES (%s, %s, %s)", (order_id, sku, qty))
            return 201, "reserved"

        status, result = db.transaction(work)
        stock, _ = db.query_one("SELECT sku, issuance_center, available_units, reserved_units, "
                                "(available_units - reserved_units) AS free_units FROM inventory.card_stock WHERE sku = %s", (sku,))
        log.info("stock reservation", extra=log_fields(sku=sku, order_id=order_id, quantity=qty, result=result))
        return jsonify(result=result, order_id=order_id, quantity=qty, stock=stock), status

    @app.post("/stock/<sku>/release")
    def release(sku: str):
        order_id = (request.get_json(silent=True) or {}).get("order_id")

        def work(cur):
            cur.execute("DELETE FROM inventory.reservations WHERE order_id = %s AND sku = %s RETURNING quantity", (order_id, sku))
            row = cur.fetchone()
            if row:
                cur.execute("UPDATE inventory.card_stock SET reserved_units = reserved_units - %s, updated_at = now() WHERE sku = %s", (row["quantity"], sku))
            return bool(row)

        released = db.transaction(work)
        log.warning("stock reservation released", extra=log_fields(sku=sku, order_id=order_id, released=released))
        return jsonify(result="released" if released else "nothing_to_release", order_id=order_id)

    @app.get("/stock/<sku>")
    def get_stock(sku: str):
        row, ms = db.query_one(
            "SELECT s.sku, s.issuance_center, s.available_units, s.reserved_units, "
            "(s.available_units - s.reserved_units) > 0 AS in_stock, s.updated_at::text AS updated_at "
            "FROM inventory.card_stock s WHERE s.sku = %s",
            (sku,),
        )
        if not row:
            return jsonify(error="sku_not_stocked"), 404
        row["db_ms"] = round(ms, 1)
        return jsonify(row)
