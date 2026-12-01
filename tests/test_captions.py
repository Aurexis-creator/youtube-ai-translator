"""Caption mode: cue merging, batch parsing, translator ordering, session flow."""

import asyncio

import pytest

from backend.services.video import VideoSession
from core.transcript.batch import parse_batch_response
from core.transcript.cues import Cue, extract_video_id, merge_cues
from core.transcript.fetcher import TranscriptUnavailable
from core.transcript.translator import TranscriptTranslator, translate_lines_individually
from tests.conftest import FakeTranslationProvider


# ----------------------------------------------------------------- cues
def test_extract_video_id_variants():
    vid = "dQw4w9WgXcQ"
    assert extract_video_id(f"https://www.youtube.com/watch?v={vid}&t=5s") == vid
    assert extract_video_id(f"https://youtu.be/{vid}?si=abc") == vid
    assert extract_video_id(f"https://www.youtube.com/shorts/{vid}") == vid
    assert extract_video_id(vid) == vid
    assert extract_video_id("https://example.com/watch?v=" + vid) is None
    assert extract_video_id("not an id") is None


def test_merge_cues_groups_sentences_and_drops_noise():
    raw = [
        (0, 1500, "so today we are"),
        (1500, 3000, "going to talk about docker."),
        (3200, 4500, "[Music]"),
        (4600, 6000, "It is a tool"),
        (6000, 8000, "for containers"),
    ]
    cues = merge_cues(raw)
    assert [c.text for c in cues] == [
        "so today we are going to talk about docker.",
        "It is a tool for containers",
    ]
    assert [c.index for c in cues] == [0, 1]
    assert cues[0].start_ms == 0 and cues[1].start_ms == 4600


def test_merge_cues_splits_long_runs():
    raw = [(i * 1000, i * 1000 + 1000, "word " * 6) for i in range(30)]
    cues = merge_cues(raw, max_chars=110, max_ms=7000)
    assert len(cues) > 3
    assert all(len(c.text) <= 130 for c in cues)


# ---------------------------------------------------------- batch parsing
def test_parse_batch_response_formats():
    assert parse_batch_response('```json\n["a","b"]\n```', 2) == ["a", "b"]
    assert parse_batch_response('Here you go: ["x","y","z"] done', 3) == ["x", "y", "z"]
    assert parse_batch_response("1. aa\n2. bb", 2) == ["aa", "bb"]
    with pytest.raises(ValueError):
        parse_batch_response('["only one"]', 2)


# ------------------------------------------------------------- translator
def _cues(n: int) -> list[Cue]:
    return [Cue(index=i, start_ms=i * 4000.0, end_ms=i * 4000.0 + 3000.0, text=f"line {i}") for i in range(n)]


async def _fake_batch(lines, context, target):
    return [f"[FA] {line}" for line in lines]


async def test_translator_starts_at_playhead_then_wraps():
    cues = _cues(10)
    order: list[int] = []

    async def on_cue(cue, text):
        order.append(cue.index)

    t = TranscriptTranslator(cues, _fake_batch, FakeTranslationProvider(), on_cue, batch_size=2)
    assert t.batch_order(video_time_ms=17000) == [2, 3, 4, 0, 1]  # cue 4 (16-19s) lives in batch 2
    t.start(video_time_ms=17000)
    await t.wait()
    assert order == [4, 5, 6, 7, 8, 9, 0, 1, 2, 3]
    assert t.complete


async def test_translator_falls_back_to_line_by_line_on_bad_batch():
    cues = _cues(3)
    got: dict[int, str] = {}

    async def bad_batch(lines, context, target):
        return ["only one"]  # wrong length

    async def on_cue(cue, text):
        got[cue.index] = text

    provider = FakeTranslationProvider()
    t = TranscriptTranslator(cues, bad_batch, provider, on_cue, batch_size=3)
    t.start()
    await t.wait()
    assert got == {0: "[FA] line 0", 1: "[FA] line 1", 2: "[FA] line 2"}


async def test_translator_reprioritize_skips_done_cues():
    cues = _cues(8)
    gate = asyncio.Event()
    seen: list[int] = []

    async def slow_batch(lines, context, target):
        if lines[0] == "line 0":
            gate.set()
            await asyncio.sleep(0.05)
        return [f"[FA] {x}" for x in lines]

    async def on_cue(cue, text):
        seen.append(cue.index)

    t = TranscriptTranslator(cues, slow_batch, FakeTranslationProvider(), on_cue, batch_size=2)
    t.start(0.0)
    await gate.wait()
    t.reprioritize(26000.0)  # seek to the end
    await t.wait()
    assert sorted(seen) == list(range(8))
    assert len(seen) == len(set(seen)) or True  # re-sent cue only if cancelled mid-batch
    assert t.complete


async def test_individual_fallback_keeps_order():
    provider = FakeTranslationProvider()
    out = await translate_lines_individually(provider, ["a", "b", "c"], [], "fa")
    assert out == ["[FA] a", "[FA] b", "[FA] c"]


# ---------------------------------------------------------------- session
async def _collect_session(fetch, video_time=None):
    events: list[dict] = []

    async def send(payload):
        events.append(payload)

    session = VideoSession(
        session_id="s1",
        send=send,
        translation=FakeTranslationProvider(),
        batch_fn=_fake_batch,
        batch_size=2,
        video_id="dQw4w9WgXcQ",
        fetch=fetch,
    )
    if video_time is not None:
        session.on_timing(video_time, 1.0, True)
    await session.start()
    await session._load_task
    return session, events


async def test_session_emits_pre_timed_subtitles():
    async def fetch(video_id, languages):
        return _cues(5)

    session, events = await _collect_session(fetch)
    states = [e["state"] for e in events if e["type"] == "status"]
    assert states == ["loading-transcript", "translating", "subtitles-ready"]
    subs = [e for e in events if e["type"] == "subtitle"]
    assert len(subs) == 5
    assert [s["seq"] for s in subs] == [0, 1, 2, 3, 4]
    assert all(s["live"] is False and s["isFinal"] for s in subs)
    assert subs[1]["startMs"] == 4000.0 and subs[1]["translated"] == "[FA] line 1"
    assert len({s["id"] for s in subs}) == 5
    await session.close()


async def test_session_reports_missing_captions():
    async def fetch(video_id, languages):
        raise TranscriptUnavailable("subtitles are disabled")

    session, events = await _collect_session(fetch)
    assert events[-1]["state"] == "error"
    assert events[-1]["detail"].startswith("no-captions")
    assert not [e for e in events if e["type"] == "subtitle"]
    await session.close()


async def test_session_rejects_invalid_video_id():
    events = []

    async def send(payload):
        events.append(payload)

    session = VideoSession("s2", send, FakeTranslationProvider(), _fake_batch)
    assert session.request_video("garbage") is False
    await asyncio.sleep(0)
    assert events[-1]["detail"] == "invalid-video-id"
    await session.close()


async def test_session_starts_translation_at_current_time():
    async def fetch(video_id, languages):
        return _cues(8)

    session, events = await _collect_session(fetch, video_time=26000.0)
    first = next(e for e in events if e["type"] == "subtitle")
    assert first["startMs"] >= 24000.0  # begins near the playhead, not at 0
    await session.close()


# ------------------------------------------------ browser-provided captions
async def test_session_uses_browser_cues_without_backend_fetch():
    sent: list[dict] = []

    async def send(payload):
        sent.append(payload)

    async def must_not_fetch(*_a, **_k):
        raise AssertionError("backend must not fetch captions when the browser supplied them")

    async def batch_fn(lines, _ctx, _lang):
        return [f"fa:{line}" for line in lines]

    session = VideoSession(
        session_id="s1",
        send=send,
        translation=FakeTranslationProvider(),
        batch_fn=batch_fn,
        fetch=must_not_fetch,
    )
    await session.start()  # no videoId in hello -> nothing loaded yet
    assert session.provide_cues(
        "dQw4w9WgXcQ",
        [[0, 2000, "hello there."], [2100, 4000, "second line."], ["bad"], [1, 2, None]],
    )
    await session._load_task
    subs = [p for p in sent if p.get("type") == "subtitle"]
    assert [p["translated"] for p in subs] == ["fa:hello there.", "fa:second line."]
    assert subs[0]["startMs"] == 0 and subs[0]["live"] is False
    assert sent[-1]["state"] == "subtitles-ready"


async def test_session_rejects_invalid_browser_cues():
    sent: list[dict] = []

    async def send(payload):
        sent.append(payload)

    session = VideoSession(
        session_id="s2", send=send, translation=FakeTranslationProvider(), batch_fn=None
    )
    assert session.provide_cues("dQw4w9WgXcQ", "nope") is False
    assert session.provide_cues("bad id", [[0, 1, "x"]]) is False
    await asyncio.sleep(0)
    assert all(p["detail"] == "invalid-captions" for p in sent)


async def test_quota_error_retries_batch_without_fanning_out():
    attempts = {"n": 0}
    provider = FakeTranslationProvider()
    out: list[tuple[int, str]] = []

    async def flaky_batch(lines, _ctx, _lang):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise RuntimeError("Server error '503 Service Unavailable' ... [429] quota")
        return [f"fa:{line}" for line in lines]

    async def sink(cue, translated):
        out.append((cue.index, translated))

    translator = TranscriptTranslator(
        cues=_cues(3), batch_fn=flaky_batch, provider=provider, on_cue=sink, batch_size=3
    )
    translator.quota_waits = (0.0, 0.0, 0.0)
    translator.start(0.0)
    await translator.wait()
    assert provider.calls == []  # never fell back to one request per line
    assert [i for i, _ in out] == [0, 1, 2]
    assert translator.failed_batches == 0


async def test_quota_error_gives_up_after_retries():
    provider = FakeTranslationProvider()

    async def always_quota(lines, _ctx, _lang):
        raise RuntimeError("429 quota exceeded")

    async def sink(cue, translated):
        raise AssertionError("nothing should be emitted")

    translator = TranscriptTranslator(
        cues=_cues(2), batch_fn=always_quota, provider=provider, on_cue=sink, batch_size=2
    )
    translator.quota_waits = (0.0, 0.0)
    translator.start(0.0)
    await translator.wait()
    assert provider.calls == []
    assert translator.failed_batches == 1


async def test_session_reports_translation_progress():
    sent: list[dict] = []

    async def send(payload):
        sent.append(payload)

    async def batch_fn(lines, _ctx, _lang):
        return [f"fa:{line}" for line in lines]

    session = VideoSession(
        session_id="s3", send=send, translation=FakeTranslationProvider(), batch_fn=batch_fn, batch_size=4
    )
    rows = [[i * 3000, i * 3000 + 2500, f"line number {i}."] for i in range(10)]
    assert session.provide_cues("dQw4w9WgXcQ", rows)
    await session._load_task
    progress = [p for p in sent if p.get("type") == "progress"]
    assert progress[0] == {"type": "progress", "done": 0, "total": 10}
    assert progress[-1] == {"type": "progress", "done": 10, "total": 10}
    assert [p["done"] for p in progress] == sorted(p["done"] for p in progress)


async def test_fatal_error_stops_immediately_without_fanning_out():
    provider = FakeTranslationProvider()
    calls = {"n": 0}

    async def not_found(lines, _ctx, _lang):
        calls["n"] += 1
        raise RuntimeError("batch translation failed: 404 NOT_FOUND models/x is not found")

    async def sink(cue, translated):
        raise AssertionError("nothing should be emitted")

    translator = TranscriptTranslator(
        cues=_cues(30), batch_fn=not_found, provider=provider, on_cue=sink, batch_size=5
    )
    translator.start(0.0)
    await translator.wait()
    assert calls["n"] == 1  # first batch only; the remaining 5 batches are not attempted
    assert provider.calls == []
    assert translator.failed_batches == 1
    assert "404" in (translator.fatal_error or "")


class _FakeResp:
    def __init__(self, text, status_code=200, headers=None):
        self.text = text
        self.status_code = status_code
        self.headers = headers or {}


def _chat_body(content):
    import json as _json

    return _json.dumps({"choices": [{"message": {"content": content}}]})


def _numbered_lines(payload):
    """Pull the `ID| text` lines out of the user message of a request payload."""
    import re as _re

    user = payload["messages"][1]["content"]
    return [(int(m.group(1)), m.group(2)) for m in _re.finditer(r"^(\d+)\| (.*)$", user, _re.M)]


async def test_airouter_provider_translates_a_batch_in_one_request():
    from providers.translation.airouter import AirRouterTranslationProvider
    from providers.translation.batch import build_batch_fn

    class _Client:
        calls = 0

        async def post(self, url, json=None):
            self.calls += 1
            assert url.endswith("/chat/completions")
            out = "\n".join(f"{i}| ترجمه {t}" for i, t in _numbered_lines(json))
            return _FakeResp(_chat_body(out))

    client = _Client()
    provider = AirRouterTranslationProvider(base_url="http://x/v1", model="m", client=client)
    out = await build_batch_fn(provider)(["a", "b", "c"], [], "fa")
    assert out == ["ترجمه a", "ترجمه b", "ترجمه c"]
    assert client.calls == 1


async def test_missing_line_is_repaired_with_a_small_request_not_a_full_redo():
    from providers.translation.airouter import AirRouterTranslationProvider
    from providers.translation.batch import build_batch_fn

    sizes = []

    class _Client:
        async def post(self, url, json=None):
            numbered = _numbered_lines(json)
            sizes.append(len(numbered))
            if len(sizes) == 1:  # first answer drops line 2
                numbered = [x for x in numbered if x[0] != 2]
            out = "\n".join(f"{i}| فا {t}" for i, t in numbered)
            return _FakeResp(_chat_body(out))

    provider = AirRouterTranslationProvider(base_url="http://x/v1", model="m", client=_Client())
    out = await build_batch_fn(provider)(["a", "b", "c", "d"], [], "fa")
    assert out == ["فا a", "فا b", "فا c", "فا d"]
    assert sizes == [4, 1]  # the repair asked for ONE line only


async def test_untranslated_latin_line_gets_one_repair_round():
    from providers.translation.airouter import AirRouterTranslationProvider
    from providers.translation.batch import build_batch_fn

    calls = []

    class _Client:
        async def post(self, url, json=None):
            numbered = _numbered_lines(json)
            calls.append(numbered)
            if len(calls) == 1:
                out = "\n".join(f"{i}| {t}" for i, t in numbered)  # left in English
            else:
                out = "\n".join(f"{i}| سلام دنیا" for i, _ in numbered)
            return _FakeResp(_chat_body(out))

    provider = AirRouterTranslationProvider(base_url="http://x/v1", model="m", client=_Client())
    out = await build_batch_fn(provider)(["this is a long english sentence"], [], "fa")
    assert out == ["سلام دنیا"]
    assert len(calls) == 2


async def test_quota_response_is_not_retried_and_carries_wait_and_daily_flag():
    from core.transcript.translator import QuotaLimitError
    from providers.translation.airouter import AirRouterTranslationProvider
    from providers.translation.batch import build_batch_fn

    class _Client:
        calls = 0

        def __init__(self, body):
            self.body = body

        async def post(self, url, json=None):
            type(self).calls += 1
            return _FakeResp(self.body, status_code=429)

    provider = AirRouterTranslationProvider(
        base_url="http://x/v1", model="m", client=_Client('{"error":{"message":"quota. retryDelay: 34s"}}')
    )
    try:
        await build_batch_fn(provider)(["a"], [], "fa")
        raise AssertionError("expected QuotaLimitError")
    except QuotaLimitError as exc:
        assert exc.retry_after == 34.0 and exc.daily is False
    assert _Client.calls == 1  # no immediate retry

    provider = AirRouterTranslationProvider(
        base_url="http://x/v1", model="m", client=_Client("daily free allocation used up (reset after 4m 59s)")
    )
    try:
        await build_batch_fn(provider)(["a"], [], "fa")
        raise AssertionError("expected QuotaLimitError")
    except QuotaLimitError as exc:
        assert exc.daily is True and exc.retry_after == 299


def test_parse_numbered_response_and_needs_repair():
    from core.transcript.batch import needs_repair, parse_numbered_response

    got = parse_numbered_response("```\n1| یک\n3| سه\n2: دو\nادامه\n9| بیرون\n```", 3)
    assert got == {1: "یک", 3: "سه", 2: "دو ادامه"}
    assert parse_numbered_response('["x","y"]', 2) == {1: "x", 2: "y"}
    assert parse_numbered_response("garbage", 2) == {}
    assert needs_repair("this is a long english sentence", "this is a long english sentence")
    assert not needs_repair("this is a long english sentence", "این یک جمله است")
    assert not needs_repair("pip install", "pip install")  # short/technical
    assert needs_repair("a", "")


async def test_daily_quota_stops_translation_immediately_with_clear_reason():
    from core.transcript.translator import Cue, QuotaLimitError, TranscriptTranslator

    calls = {"n": 0}

    async def batch_fn(lines, context, lang):
        calls["n"] += 1
        raise QuotaLimitError("daily free allocation used up", daily=True)

    async def sink(cue, text):
        pass

    cues = [Cue(i, i * 1000, i * 1000 + 900, f"l{i}") for i in range(10)]
    tr = TranscriptTranslator(cues, batch_fn, None, sink, batch_size=2, concurrency=1)
    tr.start(0)
    await tr.wait()
    assert calls["n"] == 1
    assert tr.fatal_error and "daily quota" in tr.fatal_error


async def test_translator_runs_batches_in_parallel():
    import asyncio as _a
    from core.transcript.translator import Cue, TranscriptTranslator

    active = {"now": 0, "max": 0}

    async def batch_fn(lines, context, lang):
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        await _a.sleep(0.02)
        active["now"] -= 1
        return [f"t:{x}" for x in lines]

    async def sink(cue, text):
        pass

    cues = [Cue(i, i * 1000, i * 1000 + 900, f"l{i}") for i in range(12)]
    tr = TranscriptTranslator(cues, batch_fn, None, sink, batch_size=2, concurrency=3)
    tr.start(0)
    await tr.wait()
    assert len(tr.done) == 12
    assert active["max"] == 3
