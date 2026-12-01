"""Translation (text-to-text) provider abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod


class TranslationProvider(ABC):
    """Translate a sentence into the target language with context.

    Implementations receive the previous sentences as context and must
    return *only* the translated sentence.
    """

    name: str = "base"

    @abstractmethod
    async def translate(
        self,
        text: str,
        context: list[tuple[str, str]] | None = None,
        is_final: bool = True,
        target_language: str = "fa",
    ) -> str:
        """Return the translation of ``text``.

        ``context`` is a list of ``(source, translation)`` pairs of previous
        sentences, oldest first.
        """

    async def aclose(self) -> None:
        return None
