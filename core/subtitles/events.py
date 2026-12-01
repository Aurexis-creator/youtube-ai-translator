"""Subtitle events sent from the backend to the browser extension.

Every event keeps a stable ``id`` (the segment id) and video-clock
timestamps (``start_ms``/``end_ms``) so the extension can render subtitles
synchronized with the YouTube player even across pauses, seeks and speed
changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SubtitleEvent:
    seq: int
    id: str
    start_ms: float
    end_ms: float
    source: str
    translated: str
    is_final: bool = True
    supersedes_id: str | None = None
    language: str = "fa"

    def to_dict(self) -> dict:
        return {
            "type": "subtitle",
            "seq": self.seq,
            "id": self.id,
            "startMs": self.start_ms,
            "endMs": self.end_ms,
            "source": self.source,
            "translated": self.translated,
            "isFinal": self.is_final,
            "supersedesId": self.supersedes_id,
            "language": self.language,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SubtitleEvent:
        return cls(
            seq=int(data["seq"]),
            id=str(data["id"]),
            start_ms=float(data["startMs"]),
            end_ms=float(data["endMs"]),
            source=str(data.get("source", "")),
            translated=str(data.get("translated", "")),
            is_final=bool(data.get("isFinal", True)),
            supersedes_id=data.get("supersedesId"),
            language=str(data.get("language", "fa")),
        )


@dataclass
class SessionStats:
    """Counters used for the status API and debugging."""

    audio_frames: int = 0
    segments_finalized: int = 0
    segments_provisional: int = 0
    translated: int = 0
    skipped_duplicates: int = 0
    errors: int = 0
    extra: dict = field(default_factory=dict)
