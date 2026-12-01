"""Pluggable AI providers.

Adding a new provider means implementing ``core.transcription.base.TranscriptionProvider``
or ``core.translation.base.TranslationProvider`` and registering it in
``providers/registry.py`` — no core code changes required.
"""
