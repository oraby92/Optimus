"""Tests for enhanced hearing: fuzzy wake word, hallucination filter, STT fixes."""

from __future__ import annotations

import pytest

from ultron.ultron_desktop import _HALLUCINATION, is_wake_word, normalize_stt_text


@pytest.mark.parametrize(
    "heard",
    [
        "Ultron, what time is it?",
        "hey altron open chrome",
        "oltron tell me a joke",
        "ul tron check my mail",
        "ultren status",
        "all tron play music",
    ],
)
def test_is_wake_word_matches_exact_and_fuzzy(heard):
    assert is_wake_word(heard)


@pytest.mark.parametrize(
    "heard",
    [
        "",
        "hello world",
        "open the browser",
        "I am going to the store",
        "what is the weather today",
    ],
)
def test_is_wake_word_rejects_unrelated_phrases(heard):
    assert not is_wake_word(heard)


@pytest.mark.parametrize(
    "text",
    [
        "Thank you for watching!",
        "Thanks for watching",
        "All right, we'll see you next time.",
        "see you in the next video",
        "Subscribe!",
        "you",
    ],
)
def test_hallucination_filter_catches_common_artifacts(text):
    assert _HALLUCINATION.match(text)


def test_normalize_stt_text_applies_user_fixes():
    fixes = {"ultraman": "Ultron", "open claw": "OpenClaw"}
    assert (
        normalize_stt_text("  hey  ultraman   check open claw ", fixes)
        == "hey Ultron check OpenClaw"
    )
    assert normalize_stt_text("  hello   world  ", None) == "hello world"
