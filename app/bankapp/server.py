"""Entry point: `python -m bankapp.server` with APP_SERVICE=<gateway|orders|customers|catalog|inventory>."""
import os
from importlib import import_module

from waitress import serve

from .common import Database, create_app, log, log_fields

# Each service lives in services/<name>.py. The value is its database schema.
SERVICES = {
    "gateway": None,
    "orders": "orders",
    "customers": "customers",
    "catalog": "catalog",
    "inventory": "inventory",
}


def build_app():
    name = os.environ.get("APP_SERVICE", "")
    if name not in SERVICES:
        raise SystemExit(f"APP_SERVICE must be one of {sorted(SERVICES)}; got {name!r}")
    schema = SERVICES[name]
    register = import_module(f".services.{name}", __package__).register
    app = create_app()
    if schema is None:
        register(app)
    else:
        register(app, Database(schema=schema))
    return app


app = build_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    log.info("service starting", extra=log_fields(port=port))
    # waitress: a production WSGI server, threaded (no fork)
    serve(app, host="0.0.0.0", port=port, threads=int(os.environ.get("THREADS", "16")), ident=None)
