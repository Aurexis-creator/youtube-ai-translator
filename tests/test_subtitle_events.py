"""Tests for subtitle events and ordering."""

from core.subtitles.events import SubtitleEvent
from core.subtitles.ordering import SubtitleOrdering


def test_event_dict_roundtrip():
    event = SubtitleEvent(
        seq=3,
        id="seg-3",
        start_ms=1000,
        end_ms=5000,
        source="Hello world",
        translated="سلام دنیا",
        is_final=True,
        supersedes_id="seg-2",
    )
    data = event.to_dict()
    assert data["type"] == "subtitle"
    assert data["startMs"] == 1000
    restored = SubtitleEvent.from_dict(data)
    assert restored == event


def test_ordering_assigns_monotonic_seq():
    ordering = SubtitleOrdering()
    e1 = ordering.make_event("a", 0, 1000, "src", "ترجمه", True)
    e2 = ordering.make_event("b", 1000, 2000, "src", "ترجمه", True)
    assert e1.seq == 0 and e2.seq == 1


def test_duplicate_segment_id_is_rejected():
    ordering = SubtitleOrdering()
    assert ordering.make_event("a", 0, 1000, "src", "ترجمه", True) is not None
    assert ordering.make_event("a", 0, 1000, "src", "ترجمه", True) is None


def test_sort_batch_orders_by_start_time():
    ordering = SubtitleOrdering()
    late = ordering.make_event("late", 5000, 6000, "s", "t", True)
    early = ordering.make_event("early", 0, 1000, "s", "t", True)
    ordered = ordering.sort_batch([late, early])
    assert [e.id for e in ordered] == ["early", "late"]


def test_end_clamped_to_start():
    ordering = SubtitleOrdering()
    event = ordering.make_event("a", 5000, 1000, "s", "t", True)
    assert event.end_ms >= event.start_ms


def test_missing_timestamps_get_fallback_window():
    ordering = SubtitleOrdering()
    event = ordering.make_event("a", None, None, "s", "t", True)
    assert event.end_ms == event.start_ms + 4000
