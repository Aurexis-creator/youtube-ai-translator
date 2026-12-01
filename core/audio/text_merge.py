"""Overlap trimming for transcription texts.

Provisional segments keep a short audio overlap so that the following final
segment contains the completion of the interrupted sentence. That overlap
means the final transcript often *starts* with words already present at the
end of the previous transcript. ``trim_leading_overlap`` removes that
duplicated prefix in a punctuation/case-tolerant way so no sentence is
translated or displayed twice.
"""

from __future__ import annotations

import re

_WORD_RE = re.compile(r"[^\s]+")
_MAX_LOOKBACK_WORDS = 12


def _normalize(token: str) -> str:
    return re.sub(r"[^\w<>]", "", token, flags=re.UNICODE).lower()


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def trim_leading_overlap(previous: str, next_text: str) -> str:
    """Remove the duplicated leading words of ``next_text`` already contained
    in the tail of ``previous``. Returns ``next_text`` unchanged when there is
    no reliable overlap."""
    prev_words = _words(previous)
    next_words = _words(next_text)
    if not prev_words or not next_words:
        return next_text

    max_k = min(_MAX_LOOKBACK_WORDS, len(prev_words), len(next_words))
    for k in range(max_k, 1, -1):
        prev_tail = [_normalize(w) for w in prev_words[-k:]]
        next_head = [_normalize(w) for w in next_words[:k]]
        # Require all normalized tokens to match and at least one long token
        # to avoid false positives on very short words.
        if prev_tail == next_head and any(len(t) >= 3 for t in prev_tail):
            return _rebuild(next_text, skip_words=k)
    return next_text


def _rebuild(text: str, skip_words: int) -> str:
    """Return ``text`` with the first ``skip_words`` tokens removed,
    preserving the original spacing/punctuation of the remainder."""
    matches = list(_WORD_RE.finditer(text))
    if skip_words >= len(matches):
        return ""
    cut = matches[skip_words].start()
    return text[cut:].lstrip()
