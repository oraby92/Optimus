"""Tests for offline voice-navigation shortcut matching."""

from __future__ import annotations

import pytest

from ultron.server.voice_nav import execute_nav_command, match_nav_command


@pytest.mark.parametrize(
    ("text", "expected_name"),
    [
        ("scroll down", "scroll_down"),
        ("Please scroll up.", "scroll_up"),
        ("next tab", "next_tab"),
        ("previous tab", "prev_tab"),
        ("go back", "back"),
        ("refresh page", "refresh"),
        ("switch window", "switch_window"),
        ("minimize window", "minimize"),
        ("show desktop", "show_desktop"),
        ("copy", "copy"),
        ("paste", "paste"),
        ("undo", "undo"),
        ("select all", "select_all"),
        ("volume up", "volume_up"),
        ("mute", "mute"),
        ("play pause", "play_pause"),
    ],
)
def test_match_nav_command_exact(text, expected_name):
    cmd = match_nav_command(text)
    assert cmd is not None
    assert cmd.name == expected_name


@pytest.mark.parametrize(
    "text",
    [
        "",
        "tell me how to copy a file in python",
        "can you explain what volume up means",
        "open chrome and go to youtube to watch a video",
        "write a function that scrolls down the page",
    ],
)
def test_match_nav_command_ignores_long_or_conversational_text(text):
    assert match_nav_command(text) is None


def test_execute_nav_command_returns_false_on_non_windows(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    cmd = match_nav_command("next tab")
    assert cmd is not None
    assert execute_nav_command(cmd) is False
