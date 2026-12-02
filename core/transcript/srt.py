"""Build ``.srt`` subtitle files from translated rows.

Persian lines get a right-to-left embedding mark so punctuation lands on the
correct side in players that do not apply bidi rules to subtitles.
"""

from __future__ import annotations

RLE = "‫"  # right-to-left embedding
PDF = "‬"  # pop directional formatting
_RTL_LANGUAGES = ("fa", "ar", "ur", "he", "ps")


def format_timestamp(ms: float) -> str:
    total = max(0, int(round(ms)))
    hours, rest = divmod(total, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def build_srt(
    rows: list[tuple[float, float, str, str]],
    bilingual: bool = False,
    language: str = "fa",
) -> str:
    """``rows`` are ``(start_ms, end_ms, source, translated)``; untranslated rows are skipped."""
    rtl = language.split("-")[0].lower() in _RTL_LANGUAGES
    blocks: list[str] = []
    for start, end, source, translated in sorted(rows, key=lambda r: r[0]):
        translated = " ".join(translated.split())
        if not translated:
            continue
        end = max(end, start + 500)  # a zero/negative duration is invisible in players
        lines = []
        if bilingual and source.strip():
            lines.append(" ".join(source.split()))
        lines.append(f"{RLE}{translated}{PDF}" if rtl else translated)
        blocks.append(
            f"{len(blocks) + 1}\n{format_timestamp(start)} --> {format_timestamp(end)}\n"
            + "\n".join(lines)
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")
