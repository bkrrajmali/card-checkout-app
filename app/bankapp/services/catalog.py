"""catalog: reads the catalog schema."""
from __future__ import annotations

from flask import Flask, jsonify

from ..common import Database


def register(app: Flask, db: Database) -> None:
    @app.get("/products/<sku>")
    def get_product(sku: str):
        row, ms = db.query_one(
            "SELECT sku, name, network, tier, annual_fee::text AS annual_fee, currency, reward_rate, features "
            "FROM catalog.card_products WHERE sku = %s",
            (sku,),
        )
        if not row:
            return jsonify(error="product_not_found"), 404
        row["reward_rate"] = str(row["reward_rate"])
        row["db_ms"] = round(ms, 1)
        return jsonify(row)
