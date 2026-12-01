"""Context manager: a bounded rolling window of previous sentences.

The translation model receives only the last ``maxlen`` finalized (and
pending provisional) sentences — never the whole transcript — to keep
prompts small, latency low and cost predictable.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass
class ContextEntry:
    segment_id: str
    source: str
    translated: str
    is_final: bool


class ContextManager:
    """Tracks previous sentences and guards against duplicate translations."""

    def __init__(self, maxlen: int = 6) -> None:
        self.maxlen = max(1, maxlen)
        self._entries: deque[ContextEntry] = deque(maxlen=self.maxlen)
        self._seen_ids: set[str] = set()
        self._last_provisional_id: str | None = None

    # ------------------------------------------------------------------ API
    def is_seen(self, segment_id: str) -> bool:
        """True when this segment id was already processed (duplicate guard)."""
        return segment_id in self._seen_ids

    def mark_processed(self, segment_id: str) -> None:
        self._seen_ids.add(segment_id)

    def add(self, segment_id: str, source: str, translated: str, is_final: bool) -> None:
        self._entries.append(
            ContextEntry(segment_id=segment_id, source=source, translated=translated, is_final=is_final)
        )
        self._seen_ids.add(segment_id)
        if not is_final:
            self._last_provisional_id = segment_id

    def clear_provisional(self) -> None:
        """Forget the pending provisional entry (used after a seek)."""
        self._last_provisional_id = None
        for entry in self._entries:
            entry.is_final = True

    def build(self) -> list[ContextEntry]:
        """Previous sentences, oldest first."""
        return list(self._entries)

    def last_provisional_id(self) -> str | None:
        return self._last_provisional_id

    def consume_provisional(self) -> str | None:
        """Return and clear the id of the provisional segment that the next
        final segment should supersede."""
        provisional = self._last_provisional_id
        self._last_provisional_id = None
        return provisional

    def reset(self) -> None:
        self._entries.clear()
        self._seen_ids.clear()
        self._last_provisional_id = None

    def __len__(self) -> int:  # pragma: no cover - convenience
        return len(self._entries)
