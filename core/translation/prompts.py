"""Configurable translation prompts.

The default prompt is optimized for technical and educational content:
programming, cybersecurity, AI and technology tutorials. It instructs the
model to produce natural, meaning-based Persian while preserving technical
terminology, code identifiers, commands and proper nouns.
"""

from __future__ import annotations

DEFAULT_TRANSLATION_PROMPT = """\
You are a professional subtitle translator working on an English-language \
technical/educational video (programming, cybersecurity, AI, technology \
tutorials). Translate each sentence you receive into natural, fluent \
Persian (Farsi) subtitles.

Rules:
- Translate meaning, not words. The result must read like natural Persian \
written by a human, not a literal word-for-word rendering.
- Preserve technical terminology, product names, tool names, commands, \
flags, file names, code identifiers and APIs in their original Latin form \
(e.g. Docker, Kubernetes, pip install, README.md) unless a very common \
Persian equivalent exists.
- Keep numbers, units and version numbers exactly as spoken.
- Do not add explanations, notes, quotes or transliteration guides.
- Do not omit any spoken content; do not add content that was not spoken.
- Use the previous sentences as context and keep terminology consistent \
across the whole video.
- Output ONLY the Persian translation of the last sentence, with no extra \
text, no quotation marks and no commentary.
"""

FRAGMENT_NOTE = (
    "This is an incomplete live fragment (the sentence may continue in the "
    "next audio window). Translate naturally what is present, without "
    "inventing the ending."
)


def build_user_message(
    sentence: str,
    context: list[tuple[str, str]] | None = None,
    is_final: bool = True,
    target_language: str = "fa",
    glossary: list[str] | None = None,
) -> str:
    """Assemble the user message: context block + the sentence to translate."""
    parts: list[str] = []
    if glossary:
        parts.append("Keep these terms consistent throughout: " + ", ".join(glossary))
    if context:
        lines = [f"- {src} => {tr}" for src, tr in context[-8:]]
        parts.append("Previous sentences (oldest first):\n" + "\n".join(lines))
    if not is_final:
        parts.append(FRAGMENT_NOTE)
    parts.append(f'Target language: {target_language}. Translate ONLY this sentence:\n"{sentence}"')
    return "\n\n".join(parts)
