"""Launch the M-Agent dashboard server.

    python -m m_agent               # start on the configured host/port
    python -m m_agent --port 9000   # override the port
    python -m m_agent --no-browser  # do not open a browser window
"""
from __future__ import annotations

import argparse
import threading
import time
import webbrowser

import uvicorn

from . import __version__
from .config import get_config


def main(argv=None) -> int:
    cfg = get_config()
    parser = argparse.ArgumentParser(prog="m-agent", description="M-Agent dashboard server")
    parser.add_argument("--host", default=cfg.get("server.host", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(cfg.get("server.port", 8077)))
    parser.add_argument("--no-browser", action="store_true",
                        help="do not open the dashboard in a browser")
    parser.add_argument("--reload", action="store_true", help="dev auto-reload")
    parser.add_argument("--version", action="version", version=f"M-Agent {__version__}")
    args = parser.parse_args(argv)

    url = f"http://{args.host}:{args.port}/"
    open_browser = cfg.get("server.open_browser", True) and not args.no_browser
    if open_browser and not args.reload:
        def _open():
            time.sleep(1.2)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    print(f"M-Agent {__version__} — dashboard at {url}")
    print("Authorized security testing only. Ctrl+C to stop.")
    uvicorn.run("m_agent.server:app", host=args.host, port=args.port,
                reload=args.reload, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
