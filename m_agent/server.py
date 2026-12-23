"""FastAPI application: the API under /api and the static dashboard at /."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.routes import router
from .config import ROOT, get_config


def create_app() -> FastAPI:
    app = FastAPI(title="M-Agent", version=__version__,
                  description="Local Ollama-powered cybersecurity agent on MForce.")
    app.include_router(router, prefix="/api")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "version": __version__}

    # Ensure runtime dirs exist on startup.
    @app.on_event("startup")
    async def _startup():
        cfg = get_config()
        for d in (cfg.database_path.parent, cfg.skills_dir, cfg.tools_dir, cfg.quarantine_dir):
            Path(d).mkdir(parents=True, exist_ok=True)

    web_dir = ROOT / "web"
    if web_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(web_dir), html=True), name="dashboard")
    return app


app = create_app()
