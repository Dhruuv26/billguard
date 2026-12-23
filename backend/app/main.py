"""FastAPI app factory.  Run:  uvicorn app.main:app --reload"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.formparsers import MultiPartParser

from .api import errors
from .api.middleware import Guard
from .api.routes import api
from .config import Settings
from .extraction import router as extraction_router


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings()
    # Keep uploads in memory: Starlette would otherwise spill files over 1 MB to a temp file on disk.
    MultiPartParser.spool_max_size = s.max_upload_bytes + 1024
    app = FastAPI(title="BillGuard", version="0.5.0",
                  description="Finds where an invoice breaks the contract. Uploads are processed in memory and never stored.")
    app.state.settings = s
    extraction_router.configure(s)
    errors.install(app)
    app.add_middleware(Guard, settings=s)
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_methods=["GET", "POST"], allow_headers=["*"])
    app.include_router(api)
    if s.static_dir and Path(s.static_dir).is_dir():  # single-container deploy: serve the built frontend
        app.mount("/", StaticFiles(directory=s.static_dir, html=True), name="web")
    return app


app = create_app()
