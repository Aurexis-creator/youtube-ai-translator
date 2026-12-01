"""Caption cues: parsing video ids and merging raw caption lines.

YouTube captions (especially auto-generated ones) come as many short,
often mid-sentence fragments. Translating each fragment alone gives poor
Persian, and showing hundreds of 1-second flashes is unreadable. The
merger groups fragments into readable, sentence-like cues while keeping
timestamps on the video clock.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SENTENCE_END = re.compile(r"[.!?؟…]['\")\]]?$")
_NOISE_RE = re.compile(r"^\s*[\[(♪].*?[\])♪]\s*$")  # [Music], (applause), ♪ ...


@dataclass
class Cue:
    index: int
    start_ms: float
    end_ms: float
    text: str


def extract_video_id(value: str) -> str | None:
    """Return the 11-char video id from a URL or a bare id, else ``None``."""
    if not value:
        return None
    value = value.strip()
    if _ID_RE.match(value):
        return value
    try:
        url = urlparse(value)
    except ValueError:
        return None
    host = (url.hostname or "").lower()
    if host.endswith("youtu.be"):
        candidate = url.path.lstrip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        parts = [p for p in url.path.split("/") if p]
        if parts and parts[0] in {"shorts", "embed", "live", "v"} and len(parts) > 1:
            candidate = parts[1]
        else:
            candidate = (parse_qs(url.query).get("v") or [""])[0]
    else:
        return None
    return candidate if _ID_RE.match(candidate or "") else None


def _clean(text: str) -> str:
    return " ".join(text.replace("\n", " ").split())


def merge_cues(
    raw: list[tuple[float, float, str]],
    max_chars: int = 110,
    max_ms: float = 7000.0,
    gap_ms: float = 1200.0,
    bridge_ms: float = 1200.0,
) -> list[Cue]:
    """Merge raw ``(start_ms, end_ms, text)`` caption lines into cues.

    A cue is closed when the text ends a sentence, grows past ``max_chars``
    or ``max_ms``, or when a pause longer than ``gap_ms`` follows. Short
    silences up to ``bridge_ms`` are bridged so subtitles do not flicker.
    """
    lines = sorted(
        ((float(s), float(e), _clean(t)) for s, e, t in raw if t and _clean(t)),
        key=lambda item: item[0],
    )
    lines = [(s, e, t) for s, e, t in lines if not _NOISE_RE.match(t)]

    groups: list[list[float | str]] = []  # [start, end, text]
    current: list[float | str] | None = None
    for start, end, text in lines:
        end = max(end, start + 200.0)
        if current is not None:
            cur_start, cur_end, cur_text = current  # type: ignore[misc]
            too_long = len(str(cur_text)) + 1 + len(text) > max_chars or (end - float(cur_start)) > max_ms
            paused = start - float(cur_end) > gap_ms
            sentence_done = bool(_SENTENCE_END.search(str(cur_text)))
            if too_long or paused or sentence_done:
                groups.append(current)
                current = None
        if current is None:
            current = [start, end, text]
        else:
            current[1] = max(float(current[1]), end)
            current[2] = f"{current[2]} {text}"
    if current is not None:
        groups.append(current)

    cues: list[Cue] = []
    for i, (start, end, text) in enumerate(groups):
        end = float(end)
        if i + 1 < len(groups):
            next_start = float(groups[i + 1][0])
            if 0 <= next_start - end <= bridge_ms:
                end = next_start - 1.0  # bridge a short silence so text does not flicker
        cues.append(Cue(index=i, start_ms=round(float(start), 1), end_ms=round(end, 1), text=str(text)))
    return cues
