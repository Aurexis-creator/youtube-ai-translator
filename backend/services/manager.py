"""Session manager: creates, tracks and cleans up sessions."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid

from backend.config import Settings
from backend.services.demo import DemoSession
from backend.services.session import Session
from backend.services.video import VideoSession
from backend.websocket.protocol import validate_hello
from core.transcript.cache import TranslationCache
from core.audio.segmenter import Segmenter
from core.context.manager import ContextManager
from core.pipeline.pipeline import TranslationPipeline
from core.subtitles.events import SessionStats
from core.subtitles.ordering import SubtitleOrdering
from core.transcription.base import TranscriptionProvider
from core.translation.base import TranslationProvider
from providers.registry import build_transcription_provider, build_translation_provider
from providers.translation.batch import build_batch_fn

logger = logging.getLogger(__name__)


class SessionManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.sessions: dict[str, Session | DemoSession | VideoSession] = {}
        # One cap for ALL caption sessions, so reconnects/tabs cannot multiply requests.
        self.cache = TranslationCache(settings.cache_dir, settings.cache_enabled)
        self.translation_limiter = asyncio.Semaphore(max(1, settings.transcript_concurrency))

    def create(
        self,
        hello_config: dict | None,
        send,
    ) -> tuple[Session | DemoSession | VideoSession, dict]:
        """Create a session from a hello message. Returns (session, ack)."""
        config = validate_hello(hello_config)
        session_id = uuid.uuid4().hex[:12]
        demo = config.get("demo", self.settings.demo_default)
        if demo:
            session = DemoSession(
                session_id=session_id,
                send=send,
                interval=config.get("demoInterval", self.settings.demo_interval_seconds),
                count=config.get("demoCount"),
            )
            self.sessions[session_id] = session
            logger.info("demo session %s created", session_id)
            return session, {"type": "session", "sessionId": session_id, "demo": True}

        if config.get("mode") == "captions":
            translation_only: TranslationProvider = build_translation_provider(
                config.get("translationProvider", "airouter"), self.settings
            )
            session = VideoSession(
                session_id=session_id,
                send=send,
                translation=translation_only,
                batch_fn=build_batch_fn(translation_only, self.settings.glossary_list),
                source_language=config.get("sourceLanguage", self.settings.source_language),
                target_language=config.get("targetLanguage", self.settings.target_language),
                batch_size=self.settings.transcript_batch_size,
                concurrency=self.settings.transcript_concurrency,
                limiter=self.translation_limiter,
                cache=self.cache,
                video_id=config.get("videoId"),
            )
            self.sessions[session_id] = session
            logger.info("caption session %s created (translation=%s)", session_id, translation_only.name)
            return session, {
                "type": "session",
                "sessionId": session_id,
                "demo": False,
                "mode": "captions",
                "translationProvider": translation_only.name,
                "sourceLanguage": session.source_language,
                "targetLanguage": session.target_language,
            }

        transcription: TranscriptionProvider = build_transcription_provider(
            config.get("transcriptionProvider", "airouter"), self.settings
        )
        translation: TranslationProvider = build_translation_provider(
            config.get("translationProvider", "airouter"), self.settings
        )
        segmenter = Segmenter(
            min_window_seconds=self.settings.min_window_seconds,
            max_window_seconds=self.settings.max_window_seconds,
            silence_seconds=self.settings.silence_seconds,
            silence_threshold=self.settings.silence_threshold,
            overlap_seconds=self.settings.overlap_seconds,
        )
        pipeline = TranslationPipeline(
            transcription=transcription,
            translation=translation,
            segmenter=segmenter,
            context=ContextManager(maxlen=self.settings.context_window),
            ordering=SubtitleOrdering(),
            emit=None,  # replaced below with the locked session sender
            source_language=config.get("sourceLanguage", self.settings.source_language),
            target_language=config.get("targetLanguage", self.settings.target_language),
            glossary=self.settings.glossary_list,
            stats=SessionStats(),
        )
        session = Session(session_id=session_id, pipeline=pipeline, send=send)
        pipeline.emit = session.send
        self.sessions[session_id] = session
        logger.info("session %s created (transcription=%s, translation=%s)",
                    session_id, transcription.name, translation.name)
        return session, {
            "type": "session",
            "sessionId": session_id,
            "demo": False,
            "transcriptionProvider": transcription.name,
            "translationProvider": translation.name,
            "sourceLanguage": pipeline.source_language,
            "targetLanguage": pipeline.target_language,
        }

    async def start(self, session: Session | DemoSession) -> None:
        await session.start()

    def get(self, session_id: str) -> Session | DemoSession | None:
        return self.sessions.get(session_id)

    async def remove(self, session_id: str) -> None:
        session = self.sessions.pop(session_id, None)
        if session:
            await session.close()
            logger.info("session %s removed (lifetime %.1fs)",
                        session_id, time.time() - session.created_at)

    @property
    def active_count(self) -> int:
        return len(self.sessions)
