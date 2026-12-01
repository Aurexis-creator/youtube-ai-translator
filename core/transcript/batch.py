"""Batch translation of caption cues.

One request translates many consecutive cues at once, so a whole video
needs only a handful of requests (instead of one request per sentence).
The model must return a JSON array with exactly one string per input line;
if it does not, the caller falls back to translating cue by cue.
"""

from __future__ import annotations

import json
import re

BATCH_SYSTEM_PROMPT = """\
You are a professional subtitle translator for English technical/educational \
videos (programming, cybersecurity, AI, technology tutorials).

You receive a JSON array of consecutive subtitle lines. They come from \
automatic captions, so punctuation may be missing and a sentence may be split \
across several lines. Translate every line into natural, fluent Persian \
(Farsi) subtitles.

Rules:
- Translate meaning, not words; the Persian must read naturally.
- Keep technical terms, product/tool names, commands, flags, file names, \
code identifiers and APIs in their original Latin form (Docker, pip install, \
README.md) unless a very common Persian equivalent exists.
- Keep numbers, units and versions exactly as spoken.
- Output EXACTLY one translated string per input line, in the same order, as \
a JSON array of strings. Same length as the input. No extra text, no \
markdown, no explanations.
- If a sentence continues across lines, split the Persian translation \
sensibly across those lines; never merge lines or drop content.
"""


def build_batch_user_message(
    lines: list[str],
    context: list[tuple[str, str]] | None = None,
    glossary: list[str] | None = None,
    target_language: str = "fa",
) -> str:
    parts: list[str] = []
    if glossary:
        parts.append("Keep these terms consistent: " + ", ".join(glossary))
    if context:
        shown = "\n".join(f"- {src} => {tr}" for src, tr in context[-6:])
        parts.append("Already translated lines just before this batch (for context only, do NOT repeat them):\n" + shown)
    parts.append(
        f"Target language: {target_language}. Translate these {len(lines)} lines. "
        "Return only a JSON array with exactly "
        f"{len(lines)} strings.\n" + json.dumps(lines, ensure_ascii=False)
    )
    return "\n\n".join(parts)


_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
_NUMBERED_RE = re.compile(r"^\s*\d+\s*[.)\-:]\s*(.+)$")


def parse_batch_response(text: str, expected: int) -> list[str]:
    """Parse the model output into exactly ``expected`` strings or raise ValueError."""
    body = _FENCE_RE.sub("", text.strip()).strip()

    # 1) JSON array (the requested format), possibly surrounded by prose.
    candidates = [body]
    start, end = body.find("["), body.rfind("]")
    if 0 <= start < end:
        candidates.append(body[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list) and all(isinstance(item, str) for item in data):
            if len(data) == expected:
                return [item.strip() for item in data]
            raise ValueError(f"model returned {len(data)} lines, expected {expected}")

    # 2) Numbered list fallback ("1. ...").
    numbered = [m.group(1).strip() for line in body.splitlines() if (m := _NUMBERED_RE.match(line))]
    if len(numbered) == expected:
        return numbered
    raise ValueError("could not parse batch translation response")


# --------------------------------------------------------------------------
# Numbered format (used by the batch translator): "1| text" in, "1| ترجمه" out.
# Matching by id means a merged/dropped line only affects that line, which is
# then re-requested on its own instead of redoing (or fanning out) the batch.

NUMBERED_SYSTEM_PROMPT = """\
You are a professional subtitle translator for English technical/educational \
videos (programming, cybersecurity, AI, technology tutorials).

You receive numbered subtitle lines in the form `ID| text`. They come from \
automatic captions, so punctuation may be missing and a sentence may be split \
across several lines. Translate every line into natural, fluent Persian \
(Farsi) subtitles.

Rules:
- Translate meaning, not words; the Persian must read naturally and \
conversationally, as a native speaker would say it.
- Keep technical terms, product/tool names, commands, flags, file names, \
code identifiers and APIs in their original Latin form (Docker, pip install, \
README.md) unless a very common Persian equivalent exists.
- Keep numbers, units, versions and names exactly as spoken.
- Output ONE line per input line in the form `ID| translation`, using the \
same ID. Never merge lines, never skip an ID, never add IDs. If a sentence \
continues across lines, split the Persian sensibly across those lines.
- No extra text, no markdown, no explanations, no blank lines.
"""


def build_numbered_message(
    lines: list[str],
    context: list[tuple[str, str]] | None = None,
    glossary: list[str] | None = None,
    target_language: str = "fa",
) -> str:
    parts: list[str] = []
    if glossary:
        parts.append("Keep these terms consistent: " + ", ".join(glossary))
    if context:
        shown = "\n".join(f"- {src} => {tr}" for src, tr in context[-6:])
        parts.append(
            "Already translated lines just before this batch (context only, do NOT repeat them):\n" + shown
        )
    body = "\n".join(f"{i}| {text}" for i, text in enumerate(lines, 1))
    parts.append(f"Target language: {target_language}. Translate these {len(lines)} lines:\n{body}")
    return "\n\n".join(parts)


_ID_LINE_RE = re.compile(r"^\s*(\d+)\s*[|\uFF5C:\uFF1A.)\-]\s*(.*)$")


def parse_numbered_response(text: str, expected: int) -> dict[int, str]:
    """Map id (1..expected) -> translation. Missing ids are simply absent."""
    body = _FENCE_RE.sub("", text.strip()).strip()
    found: dict[int, str] = {}
    last: int | None = None
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _ID_LINE_RE.match(line)
        if match:
            ident = int(match.group(1))
            if 1 <= ident <= expected and ident not in found:
                found[ident] = match.group(2).strip()
                last = ident
                continue
        if last is not None and not match:
            found[last] = (found[last] + " " + line).strip()  # wrapped continuation
    if found:
        return {k: v for k, v in found.items() if v}
    # Legacy JSON array of exactly the right length.
    try:
        data = json.loads(body)
        if isinstance(data, list) and len(data) == expected and all(isinstance(x, str) for x in data):
            return {i: x.strip() for i, x in enumerate(data, 1) if x.strip()}
    except json.JSONDecodeError:
        pass
    return {}


_ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")
_CODEISH_RE = re.compile(r"[_/\\{}()<>=]|--|\.\w{1,4}\b|\d{3,}")
_WORD_RE = re.compile(r"[A-Za-z]{3,}")


def needs_repair(source: str, translated: str, target_language: str = "fa") -> bool:
    """Cheap deterministic check for lines the model clearly left untranslated."""
    if not translated.strip():
        return True
    if target_language not in ("fa", "ar", "ur", "ps"):
        return False
    if _ARABIC_SCRIPT_RE.search(translated):
        return False
    if len(_WORD_RE.findall(source)) < 3 or _CODEISH_RE.search(source):
        return False  # short/technical lines may legitimately stay Latin
    return True
