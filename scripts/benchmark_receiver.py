"""Private benchmark-only loopback HTTP receiver subprocess."""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--receive-dir", required=True)
    args = parser.parse_args()
    receive_dir = Path(args.receive_dir).resolve()
    receive_dir.mkdir(parents=True, exist_ok=True)
    os.environ["AIRFLICK_RECEIVE_DIR"] = str(receive_dir)
    import server

    server.DESKTOP_DIR = str(receive_dir)
    server.STAGING_DIR = str(receive_dir / ".airflick-staging")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    # Werkzeug is used only as an isolated loopback benchmark endpoint when the
    # optional production Waitress package is absent from this test environment.
    instance = make_server("127.0.0.1", args.port, server.app, threaded=False)
    print(json.dumps({"event": "ready", "host": "127.0.0.1", "port": instance.server_port,
                      "device_token": server.DEVICE_TOKEN,
                      "profile": server.TRANSFER_PROFILE,
                      "chunk_size": server._preferred_chunk_size()}), flush=True)
    instance.serve_forever()


if __name__ == "__main__":
    main()
