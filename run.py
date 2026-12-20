"""Start Card Ledger with the Waitress production server."""
import os

from waitress import serve

from app import create_app
from app.config import Config

app = create_app()

if __name__ == "__main__":
    cfg = Config()
    print(f"Card Ledger listening on http://{cfg.HOST}:{cfg.PORT}")
    extra = {}
    if os.environ.get("CCD_BEHIND_PROXY") == "1":
        # Keep X-Forwarded-* headers; werkzeug's ProxyFix (see app/__init__.py) reads exactly one hop of them.
        extra["clear_untrusted_proxy_headers"] = False
    # Single process: the background scheduler lives inside it. Threads handle concurrent requests.
    serve(app, host=cfg.HOST, port=cfg.PORT, threads=6, **extra)
