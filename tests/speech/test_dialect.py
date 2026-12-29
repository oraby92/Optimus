"""Tests for regional English variety & slang detection."""

from __future__ import annotations

import pytest

from ultron.speech.dialect import (
    detect_english_variety,
    language_switch_prompt,
    variety_hint,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bhai please prepone the meeting and do the needful", "en-IN"),
        ("seri da machi, I will check it", "en-IN"),
        ("Cheers mate, I'll queue by the lorry near my flatmate's place", "en-GB"),
        ("Grab an apartment near the sidewalk, awesome deal for 500 bucks", "en-US"),
        ("G'day, heading to brekkie this arvo, no worries mate", "en-AU"),
        ("Alamak, can or not? Very shiok lah", "en-SG"),
        ("Aiyah, add oil and don't lose face", "en-CN"),
        ("Open the calculator and add 2 plus 2", None),
        ("", None),
    ],
)
def test_detect_english_variety(text, expected):
    assert detect_english_variety(text) == expected


def test_detect_english_variety_returns_none_on_tie():
    assert detect_english_variety("color colour") is None


def test_language_switch_prompt_for_indian_english_only():
    prompt = language_switch_prompt("en-IN")
    assert prompt is not None
    assert "Hindi" in prompt and "Tamil" in prompt
    assert language_switch_prompt("en-GB") is None
    assert language_switch_prompt("en-US") is None
    assert language_switch_prompt(None) is None


def test_variety_hint():
    assert "Indian English" in variety_hint("en-IN")
    assert "British English" in variety_hint("en-GB")
    assert variety_hint(None) == ""
