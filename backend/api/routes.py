"""REST API: health, version and session stats."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

from core import __version__

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["api"])


@router.get("/health")
async def health(request: Request):
    """Liveness probe used by the extension popup's 'Test connection' button."""
    settings = request.app.state.settings
    return {
        "status": "ok",
        "version": __version__,
        "demoSupported": True,
        "providers": {
            "transcription": ["airouter", "custom"],
            "translation": ["airouter", "custom"],
        },
        "models": {
            "transcription": settings.airouter_transcription_model or settings.airouter_combo,
            "translation": settings.airouter_translation_model or settings.airouter_combo,
        },
        "airouterConfigured": bool(settings.airouter_combo and settings.airouter_base_url),
    }


@router.get("/sessions")
async def sessions(request: Request):
    manager = request.app.state.session_manager
    return {"active": manager.active_count}
