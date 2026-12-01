"""Tests for the rolling context manager."""

from core.context.manager import ContextManager


def test_build_returns_entries_oldest_first():
    ctx = ContextManager(maxlen=3)
    ctx.add("s1", "one", "یک", is_final=True)
    ctx.add("s2", "two", "دو", is_final=True)
    entries = ctx.build()
    assert [e.segment_id for e in entries] == ["s1", "s2"]


def test_rolling_window_drops_old_entries():
    ctx = ContextManager(maxlen=2)
    ctx.add("s1", "one", "یک", is_final=True)
    ctx.add("s2", "two", "دو", is_final=True)
    ctx.add("s3", "three", "سه", is_final=True)
    assert [e.segment_id for e in ctx.build()] == ["s2", "s3"]


def test_seen_and_mark_processed_guard_duplicates():
    ctx = ContextManager()
    assert not ctx.is_seen("s1")
    ctx.mark_processed("s1")
    assert ctx.is_seen("s1")


def test_provisional_tracking_and_consumption():
    ctx = ContextManager()
    ctx.add("p1", "partial", "بخش", is_final=False)
    assert ctx.last_provisional_id() == "p1"
    assert ctx.consume_provisional() == "p1"
    assert ctx.last_provisional_id() is None


def test_clear_provisional_promotes_entries():
    ctx = ContextManager()
    ctx.add("p1", "partial", "بخش", is_final=False)
    ctx.add("f1", "final", "پایانی", is_final=True)
    ctx.clear_provisional()
    assert ctx.last_provisional_id() is None
    assert all(e.is_final for e in ctx.build())


def test_reset_clears_everything():
    ctx = ContextManager()
    ctx.add("s1", "one", "یک", is_final=True)
    ctx.mark_processed("s2")
    ctx.reset()
    assert len(ctx) == 0
    assert not ctx.is_seen("s1")
    assert not ctx.is_seen("s2")
