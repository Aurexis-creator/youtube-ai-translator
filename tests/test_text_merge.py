"""Tests for overlap trimming between consecutive transcripts."""

from core.audio.text_merge import trim_leading_overlap


def test_trims_exact_word_overlap():
    prev = "we will use docker compose to run"
    nxt = "docker compose to run the whole stack"
    assert trim_leading_overlap(prev, nxt) == "the whole stack"


def test_case_and_punctuation_tolerant():
    prev = "Try running npm install, then build."
    nxt = "npm INSTALL, then build. After that deploy."
    assert trim_leading_overlap(prev, nxt) == "After that deploy."


def test_no_overlap_returns_next_unchanged():
    prev = "first sentence about python"
    nxt = "second sentence about rust"
    assert trim_leading_overlap(prev, nxt) == nxt


def test_short_word_overlap_is_not_trimmed():
    # Only two very short words overlap -> too risky to trim.
    prev = "a b was here"
    nxt = "a b going forward"
    assert trim_leading_overlap(prev, nxt) == nxt


def test_empty_inputs():
    assert trim_leading_overlap("", "hello") == "hello"
    assert trim_leading_overlap("hello", "") == ""
