"""FastAPI application entry point.

Run locally with:

    uvicorn backend.main:app --host 127.0.0.1 --port 8765
or
    python -m backend.main

No centrally hosted backend is required: this is designed to run on the
user's own machine (localhost) while the browser extension streams tab
audio to it over WebSocket.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import backend.api.routes as api_routes
import backend.websocket.router as ws_routes
from backend.config import get_settings
from backend.services.manager import SessionManager
from core import __version__

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    logging.getLogger().setLevel(settings.log_level.upper())

    app = FastAPI(
        title="YouTube AI Translator Backend",
        version=__version__,
        description="Local streaming backend: tab audio in, Persian subtitles out.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    app.state.settings = settings
    app.state.session_manager = SessionManager(settings)

    app.include_router(api_routes.router)
    app.include_router(ws_routes.router)

    @app.on_event("startup")
    async def _startup() -> None:  # pragma: no cover
        logger.info(
            "backend %s ready on %s:%s (9Router: %s)",
            __version__,
            settings.host,
            settings.port,
            settings.airouter_base_url if settings.airouter_combo else "AIROUTER_COMBO not set",
        )

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    settings = get_settings()
    uvicorn.run("backend.main:app", host=settings.host, port=settings.port, reload=False)
