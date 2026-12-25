"""customers: reads the customers schema."""
from __future__ import annotations

from flask import Flask, jsonify

from ..common import Database


def register(app: Flask, db: Database) -> None:
    @app.get("/customers/<customer_id>")
    def get_customer(customer_id: str):
        row, ms = db.query_one(
            "SELECT customer_id, full_name, email, segment, kyc_status, city, relationship_since::text AS relationship_since, credit_score "
            "FROM customers.account_holders WHERE customer_id = %s",
            (customer_id,),
        )
        if not row:
            return jsonify(error="customer_not_found"), 404
        row["db_ms"] = round(ms, 1)
        return jsonify(row)
