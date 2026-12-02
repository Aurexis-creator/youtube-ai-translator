"""REST API: health, version and session stats."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response

from core import __version__
from core.transcript.srt import build_srt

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


def _cache_or_400(request: Request, video_id: str, lang: str):
    cache = request.app.state.session_manager.cache
    try:
        cache.path(video_id, lang)  # validates the id / language (no path tricks)
    except ValueError as exc:
        return cache, JSONResponse({"error": str(exc)}, status_code=400)
    return cache, None


@router.get("/subtitles/{video_id}")
async def download_subtitles(
    request: Request,
    video_id: str,
    lang: str = "fa",
    bilingual: bool = Query(False),
):
    """The saved translation of a video as an ``.srt`` file (UTF-8 with BOM)."""
    cache, error = _cache_or_400(request, video_id, lang)
    if error:
        return error
    rows = cache.load(video_id, lang)
    if not rows:
        return JSONResponse({"error": "not-translated-yet"}, status_code=404)
    name = f"{video_id}.{lang}{'.bilingual' if bilingual else ''}.srt"
    body = build_srt(rows, bilingual=bilingual, language=lang).encode("utf-8-sig")
    return Response(
        content=body,
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/cache/{video_id}")
async def cache_info(request: Request, video_id: str, lang: str = "fa"):
    cache, error = _cache_or_400(request, video_id, lang)
    if error:
        return error
    return {"cached": bool(cache.load(video_id, lang)), "lines": len(cache.load(video_id, lang))}


@router.delete("/cache/{video_id}")
async def cache_delete(request: Request, video_id: str, lang: str = "fa"):
    """Forget a saved translation so the next Start translates the video again."""
    cache, error = _cache_or_400(request, video_id, lang)
    if error:
        return error
    return {"deleted": cache.delete(video_id, lang)}
