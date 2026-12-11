"""Start Card Ledger with the Waitress production server."""
from waitress import serve

from app import create_app
from app.config import Config

app = create_app()

if __name__ == "__main__":
    cfg = Config()
    print(f"Card Ledger listening on http://{cfg.HOST}:{cfg.PORT}")
    # Single process: the background scheduler lives inside it. Threads handle concurrent requests.
    serve(app, host=cfg.HOST, port=cfg.PORT, threads=6)
