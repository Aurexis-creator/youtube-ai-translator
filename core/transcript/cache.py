"""On-disk cache of finished translations, one JSON file per video and language.

A video is translated once; afterwards the subtitles come straight from disk
(no API request), survive closing the tab, and can be exported as ``.srt``.
Partial work is kept too, so an interrupted translation resumes where it
stopped. Cached lines are matched to the current caption track by their
source text and start time, so a different/updated track simply re-translates
the lines that no longer match.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
FORMAT_VERSION = 1


def cue_key(start_ms: float, text: str) -> str:
    """Stable key linking a cached line to the caption cue it translates."""
    return f"{int(round(float(start_ms) / 100.0))}|{' '.join(text.split())}"


class TranslationCache:
    def __init__(self, directory: str | os.PathLike = "cache", enabled: bool = True) -> None:
        self.directory = Path(directory)
        self.enabled = enabled

    # ------------------------------------------------------------- helpers
    def path(self, video_id: str, language: str) -> Path:
        if not _VIDEO_ID_RE.match(video_id or ""):
            raise ValueError("invalid video id")
        if not _LANG_RE.match(language or ""):
            raise ValueError("invalid language")
        return self.directory / f"{video_id}.{language}.json"

    def load(self, video_id: str, language: str) -> list[tuple[float, float, str, str]]:
        """Cached rows ``(start_ms, end_ms, source, translated)``; ``[]`` if none/unreadable."""
        if not self.enabled:
            return []
        try:
            data = json.loads(self.path(video_id, language).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        rows: list[tuple[float, float, str, str]] = []
        for row in data.get("cues", []) if isinstance(data, dict) else []:
            try:
                start, end, source, translated = row
                if isinstance(source, str) and isinstance(translated, str) and translated.strip():
                    rows.append((float(start), float(end), source, translated))
            except (TypeError, ValueError):
                continue
        return rows

    def lookup(self, video_id: str, language: str) -> dict[str, str]:
        """``cue_key -> translated`` for matching cached lines against fresh cues."""
        return {cue_key(s, src): tr for s, _e, src, tr in self.load(video_id, language)}

    def save(
        self,
        video_id: str,
        language: str,
        rows: list[tuple[float, float, str, str]],
    ) -> bool:
        """Merge ``rows`` into the cache (new translations win). Never raises."""
        if not self.enabled or not rows:
            return False
        try:
            merged: dict[str, tuple[float, float, str, str]] = {
                cue_key(r[0], r[2]): r for r in self.load(video_id, language)
            }
            for row in rows:
                if row[3].strip():
                    merged[cue_key(row[0], row[2])] = row
            ordered = sorted(merged.values(), key=lambda r: r[0])
            payload = {
                "version": FORMAT_VERSION,
                "videoId": video_id,
                "language": language,
                "savedAt": int(time.time()),
                "cues": [list(r) for r in ordered],
            }
            target = self.path(video_id, language)
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False)
                os.replace(tmp, target)  # atomic: a crash never leaves a half file
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            return True
        except Exception:  # noqa: BLE001 - the cache must never break translation
            logger.warning("could not save translation cache for %s", video_id, exc_info=True)
            return False

    def delete(self, video_id: str, language: str) -> bool:
        try:
            self.path(video_id, language).unlink()
            return True
        except FileNotFoundError:
            return False
