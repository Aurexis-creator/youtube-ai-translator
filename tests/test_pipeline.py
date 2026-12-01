"""End-to-end pipeline tests with fake providers.

Covers: correct ordering, single translation per segment, provisional ->
final supersession, duplicate rejection, empty transcripts, provider error
handling and a full handle_audio integration with the real segmenter.
"""

import pytest

from core.audio.segmenter import Segmenter
from core.context.manager import ContextManager
from core.pipeline.pipeline import TranslationPipeline
from core.subtitles.ordering import SubtitleOrdering
from tests.conftest import (
    FakeTranscriptionProvider,
    FakeTranslationProvider,
    make_silence,
    make_tone,
)


def _pipeline(transcription=None, translation=None, **kwargs) -> tuple[TranslationPipeline, list[dict]]:
    events: list[dict] = []

    async def emit(event: dict) -> None:
        events.append(event)

    pipeline = TranslationPipeline(
        transcription=transcription or FakeTranscriptionProvider(),
        translation=translation or FakeTranslationProvider(),
        segmenter=kwargs.pop("segmenter", Segmenter()),
        context=kwargs.pop("context", ContextManager(maxlen=4)),
        ordering=SubtitleOrdering(),
        emit=emit,
        **kwargs,
    )
    return pipeline, events


async def test_each_segment_translated_once(make_segment, fake_transcription, fake_translation):
    pipeline, events = _pipeline(fake_transcription, fake_translation)
    await pipeline.handle_segment(make_segment(0))
    await pipeline.handle_segment(make_segment(1))
    await pipeline.handle_segment(make_segment(1))  # duplicate seq -> must be skipped
    subtitles = [e for e in events if e["type"] == "subtitle"]
    assert len(subtitles) == 2
    assert [s["id"] for s in subtitles] == ["seg-0", "seg-1"]
    assert pipeline.stats.skipped_duplicates == 1
    assert fake_translation.calls and fake_translation.calls[0]["text"] == "English sentence 1"


async def test_final_supersedes_pending_provisional(make_segment):
    pipeline, events = _pipeline()
    await pipeline.handle_segment(make_segment(0, is_final=False))
    await pipeline.handle_segment(make_segment(1, is_final=True))
    subtitles = [e for e in events if e["type"] == "subtitle"]
    assert subtitles[0]["isFinal"] is False
    assert subtitles[1]["supersedesId"] == "seg-0"
    assert subtitles[1]["isFinal"] is True


async def test_seek_clears_pending_provisional(make_segment):
    pipeline, events = _pipeline()
    await pipeline.handle_segment(make_segment(0, is_final=False))
    pipeline.on_seek()
    await pipeline.handle_segment(make_segment(1, is_final=True))
    subtitles = [e for e in events if e["type"] == "subtitle"]
    assert subtitles[-1]["supersedesId"] is None


async def test_empty_transcript_produces_no_event(make_segment):
    transcription = FakeTranscriptionProvider(empty_prefixes={1})
    pipeline, events = _pipeline(transcription=transcription)
    await pipeline.handle_segment(make_segment(0))
    assert [e for e in events if e["type"] == "subtitle"] == []
    assert pipeline.context.is_seen("seg-0")


async def test_provider_failure_emits_status_not_crash(make_segment):
    transcription = FakeTranscriptionProvider(fail_times=1)
    pipeline, events = _pipeline(transcription=transcription)
    await pipeline.handle_segment(make_segment(0))
    statuses = [e for e in events if e["type"] == "status"]
    assert statuses and statuses[0]["state"] == "error"
    assert pipeline.stats.errors == 1


async def test_translation_receives_previous_sentences_as_context(make_segment, fake_translation):
    pipeline, _ = _pipeline(translation=fake_translation)
    await pipeline.handle_segment(make_segment(0))
    await pipeline.handle_segment(make_segment(1))
    second_call = fake_translation.calls[1]
    assert second_call["context"] == [("English sentence 1", "[FA] English sentence 1")]


async def test_handle_audio_integration_with_segmenter():
    """Full flow: audio chunks -> segmenter -> transcription -> translation."""
    pipeline, events = _pipeline(
        segmenter=Segmenter(
            min_window_seconds=0.5,
            max_window_seconds=2.0,
            silence_seconds=0.3,
            overlap_seconds=0.5,
        )
    )
    await pipeline.handle_audio(make_tone(1.0))
    await pipeline.handle_audio(make_silence(0.5))  # final #1
    await pipeline.handle_audio(make_tone(2.5))  # provisional #2
    await pipeline.handle_audio(make_silence(0.5))  # final #3 (supersedes #2)

    subtitles = [e for e in events if e["type"] == "subtitle"]
    assert len(subtitles) == 3
    assert subtitles[0]["isFinal"] is True
    assert subtitles[1]["isFinal"] is False
    assert subtitles[2]["supersedesId"] == subtitles[1]["id"]
    # timestamps are on the video clock and ordered
    assert subtitles[0]["startMs"] == pytest.approx(0, abs=5)
    assert subtitles[2]["endMs"] >= subtitles[1]["endMs"]
    assert pipeline.stats.translated == 3
    assert pipeline.stats.audio_frames == 4
