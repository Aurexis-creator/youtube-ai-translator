"""Outgoing subtitle ordering and duplicate suppression.

Even though the pipeline processes segments sequentially, this small
gatekeeper guarantees the invariants the project requires:

* monotonically increasing ``seq`` per session,
* one event per segment id (never the same finalized segment twice),
* events sorted by video start time within a batch.
"""

from __future__ import annotations

import itertools

from core.subtitles.events import SubtitleEvent


class SubtitleOrdering:
    def __init__(self) -> None:
        self._seq_counter = itertools.count()
        self._issued_ids: set[str] = set()

    def make_event(
        self,
        segment_id: str,
        start_ms: float | None,
        end_ms: float | None,
        source: str,
        translated: str,
        is_final: bool,
        supersedes_id: str | None = None,
        language: str = "fa",
    ) -> SubtitleEvent | None:
        """Build an event with the next seq, or ``None`` for duplicates."""
        if segment_id in self._issued_ids:
            return None
        self._issued_ids.add(segment_id)
        start = float(start_ms) if start_ms is not None else 0.0
        end = float(end_ms) if end_ms is not None else start + 4000.0
        if end < start:
            end = start
        return SubtitleEvent(
            seq=next(self._seq_counter),
            id=segment_id,
            start_ms=start,
            end_ms=end,
            source=source,
            translated=translated,
            is_final=is_final,
            supersedes_id=supersedes_id,
            language=language,
        )

    def sort_batch(self, events: list[SubtitleEvent]) -> list[SubtitleEvent]:
        return sorted(events, key=lambda e: (e.start_ms, e.seq))

    @property
    def issued(self) -> int:
        return len(self._issued_ids)
