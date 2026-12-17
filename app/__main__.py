import os
from pathlib import Path

from .server import make_server
from .store import Store

ROOT = Path(__file__).resolve().parent.parent

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    server = make_server(Store(ROOT / "data", ROOT / "actions_log.jsonl"), host, port)
    print(f"Listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
