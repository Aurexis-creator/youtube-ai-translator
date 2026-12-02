"""Saved translations: disk cache, .srt export, session reuse, API routes."""

import asyncio
from types import SimpleNamespace

import pytest

from backend.services.video import VideoSession
from core.transcript.cache import TranslationCache, cue_key
from core.transcript.cues import Cue
from core.transcript.srt import PDF, RLE, build_srt, format_timestamp
from tests.conftest import FakeTranslationProvider

VID = "dQw4w9WgXcQ"


def _cues(n: int) -> list[Cue]:
    return [Cue(index=i, start_ms=i * 4000.0, end_ms=i * 4000.0 + 3000.0, text=f"line {i}") for i in range(n)]


# ----------------------------------------------------------------- cache
def test_cache_roundtrip_merge_and_delete(tmp_path):
    cache = TranslationCache(tmp_path)
    assert cache.load(VID, "fa") == []
    assert cache.save(VID, "fa", [(0, 1000, "a", "الف"), (2000, 3000, "b", "ب")])
    assert cache.save(VID, "fa", [(2000, 3000, "b", "ب۲"), (4000, 5000, "c", "ج")])  # merge, new wins
    rows = cache.load(VID, "fa")
    assert [r[3] for r in rows] == ["الف", "ب۲", "ج"]
    assert cache.lookup(VID, "fa")[cue_key(0, "a")] == "الف"
    assert cache.delete(VID, "fa") is True
    assert cache.delete(VID, "fa") is False
    assert cache.load(VID, "fa") == []


def test_cache_ignores_empty_translations_and_corrupt_files(tmp_path):
    cache = TranslationCache(tmp_path)
    cache.save(VID, "fa", [(0, 1000, "a", "  "), (1000, 2000, "b", "ب")])
    assert [r[2] for r in cache.load(VID, "fa")] == ["b"]
    cache.path(VID, "fa").write_text("{not json", encoding="utf-8")
    assert cache.load(VID, "fa") == []  # unreadable file behaves like "no cache"


def test_cache_rejects_path_tricks_and_can_be_disabled(tmp_path):
    cache = TranslationCache(tmp_path)
    for bad in ("../etc/passwd", "short", "a" * 12, ""):
        with pytest.raises(ValueError):
            cache.path(bad, "fa")
    with pytest.raises(ValueError):
        cache.path(VID, "../x")
    off = TranslationCache(tmp_path, enabled=False)
    assert off.save(VID, "fa", [(0, 1, "a", "الف")]) is False
    assert off.load(VID, "fa") == []


# ------------------------------------------------------------------- srt
def test_srt_format_and_bidi_marks():
    assert format_timestamp(3_723_456) == "01:02:03,456"
    rows = [(1000, 2500, "Hello there", "سلام"), (3000, 3000, "Bye", "خداحافظ"), (5000, 6000, "x", "  ")]
    out = build_srt(rows)
    assert out.startswith("1\n00:00:01,000 --> 00:00:02,500\n")
    assert f"{RLE}سلام{PDF}" in out
    assert "00:00:03,000 --> 00:00:03,500" in out  # zero duration widened
    assert "\n3\n" not in out and out.count(" --> ") == 2  # untranslated row skipped
    bi = build_srt(rows, bilingual=True)
    assert "Hello there\n" in bi
    assert build_srt([]) == ""


# ---------------------------------------------------- session uses the cache
async def _run_session(cache, cues, counter):
    events = []

    async def send(payload):
        events.append(payload)

    async def batch(lines, context, target):
        counter["calls"] += 1
        return [f"[FA] {x}" for x in lines]

    async def fetch(video_id, languages):
        return cues

    session = VideoSession(
        "s1", send, FakeTranslationProvider(), batch,
        batch_size=2, video_id=VID, fetch=fetch, cache=cache,
    )
    await session.start()
    await session._load_task
    await session.close()
    return events


async def test_second_session_is_served_from_cache_without_translating(tmp_path):
    cache = TranslationCache(tmp_path)
    counter = {"calls": 0}
    first = await _run_session(cache, _cues(6), counter)
    assert counter["calls"] == 3
    assert len([e for e in first if e["type"] == "subtitle"]) == 6
    assert len(cache.load(VID, "fa")) == 6

    counter["calls"] = 0
    second = await _run_session(cache, _cues(6), counter)
    assert counter["calls"] == 0  # nothing sent to the model
    subs = [e for e in second if e["type"] == "subtitle"]
    assert [e["translated"] for e in subs] == [f"[FA] line {i}" for i in range(6)]
    assert second[-1]["state"] == "subtitles-ready" and "saved translation" in second[-1]["detail"]


async def test_changed_caption_lines_are_translated_again(tmp_path):
    cache = TranslationCache(tmp_path)
    counter = {"calls": 0}
    await _run_session(cache, _cues(4), counter)
    counter["calls"] = 0
    changed = _cues(4)
    changed[1] = Cue(index=1, start_ms=4000.0, end_ms=7000.0, text="a new sentence")
    events = await _run_session(cache, changed, counter)
    assert counter["calls"] == 1  # only the batch holding the changed line
    assert "[FA] a new sentence" in [e["translated"] for e in events if e["type"] == "subtitle"]


async def test_partial_work_is_saved_when_the_session_is_closed_early(tmp_path):
    cache = TranslationCache(tmp_path)
    gate = asyncio.Event()
    calls = {"n": 0}

    async def batch(lines, context, target):
        calls["n"] += 1
        if calls["n"] > 1:
            await gate.wait()  # block the 2nd batch forever
        return [f"[FA] {x}" for x in lines]

    async def send(payload):
        pass

    async def fetch(video_id, languages):
        return _cues(6)

    session = VideoSession("s1", send, FakeTranslationProvider(), batch, batch_size=2,
                           video_id=VID, fetch=fetch, cache=cache)
    await session.start()
    for _ in range(50):
        await asyncio.sleep(0.01)
        if calls["n"] >= 2:
            break
    await session.close()  # cancelled mid-translation
    assert 1 <= len(cache.load(VID, "fa")) < 6


# ---------------------------------------------------------------- routes
async def test_api_routes_download_info_and_delete(tmp_path):
    from backend.api import routes

    cache = TranslationCache(tmp_path)
    cache.save(VID, "fa", [(1000, 2000, "Hello", "سلام")])
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        session_manager=SimpleNamespace(cache=cache))))

    response = await routes.download_subtitles(request, VID, "fa", False)
    assert response.status_code == 200
    assert response.body.startswith(b"\xef\xbb\xbf1\n")  # UTF-8 BOM
    assert "سلام".encode() in response.body
    assert VID in response.headers["content-disposition"]

    assert (await routes.cache_info(request, VID, "fa")) == {"cached": True, "lines": 1}
    assert (await routes.cache_delete(request, VID, "fa")) == {"deleted": True}
    assert (await routes.download_subtitles(request, VID, "fa", False)).status_code == 404
    assert (await routes.download_subtitles(request, "../../x", "fa", False)).status_code == 400
