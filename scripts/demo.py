"""Start the demo on a free port with a fresh, throwaway database, then open the page."""
from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        os.environ.update(RAG_DEMO="1", RAG_DB_PATH=str(Path(folder) / "demo.db"), RAG_ANSWERER="extractive")
        from rag.api import create_app
        listener.bind(("127.0.0.1", int(os.getenv("PORT", "0"))))  # this machine only: demo tokens are public
        listener.listen()  # before the address is shown: a browser that arrives early waits, not fails
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        print(f"Secure RAG demo: {url}  (Ctrl+C to stop)", flush=True)
        if "--no-open" not in sys.argv:
            threading.Timer(1.0, webbrowser.open, [url]).start()
        uvicorn.Server(uvicorn.Config(create_app(), log_level="warning")).run(sockets=[listener])


if __name__ == "__main__":
    main()
