"""Tests for CPU/Ollama local latency fixes and OmniRoute connect cooldown."""

from __future__ import annotations

import contextlib
import json
import time
from typing import Any

import httpx
import pytest

from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def _reset_brain_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(b._BRAIN, "model", "")
    monkeypatch.setitem(b._BRAIN, "ms", 0)
    monkeypatch.delitem(b._BRAIN, "t", raising=False)


def test_omniroute_cooldown_is_reset_between_tests() -> None:
    assert b._OMNIROUTE_DOWN_UNTIL == 0.0
    b._OMNIROUTE_DOWN_UNTIL = time.monotonic() + 30.0


def test_omniroute_cooldown_starts_clear_after_prior_leak() -> None:
    assert b._OMNIROUTE_DOWN_UNTIL == 0.0


def _exhaust(gen) -> tuple[list[str], dict[str, Any]]:
    chunks: list[str] = []
    while True:
        try:
            chunks.append(next(gen))
        except StopIteration as stop:
            return chunks, stop.value


def test_local_payload_disables_thinking_sets_cpu_bounds_and_strips_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ULTRON_NUM_CTX", raising=False)
    monkeypatch.delenv("ULTRON_LOCAL_MAX_TOKENS", raising=False)

    messages = [
        {"role": "system", "content": "Be concise."},
        {
            "role": "assistant",
            "content": "Checking status.",
            "tool_calls": [{"id": "call_1", "function": {"name": "status"}}],
        },
        {"role": "tool", "content": '{"ok": true}'},
        {"role": "user", "content": "hi"},
    ]
    payload = b._local_payload(messages, stream=True)

    assert payload["model"] == b.LOCAL_MODEL
    assert payload["stream"] is True
    assert payload["think"] is False
    assert payload["options"] == {
        "num_ctx": 8192,
        "num_predict": 300,
        "temperature": 0.2,
    }
    assert payload["messages"] == [
        {"role": "system", "content": "Be concise."},
        {"role": "assistant", "content": "Checking status."},
        {"role": "user", "content": "hi"},
    ]

    monkeypatch.setenv("ULTRON_NUM_CTX", "4096")
    monkeypatch.setenv("ULTRON_LOCAL_MAX_TOKENS", "180")
    custom = b._local_payload([{"role": "user", "content": "hi"}], stream=False)
    assert custom["stream"] is False
    assert custom["options"] == {
        "num_ctx": 4096,
        "num_predict": 180,
        "temperature": 0.2,
    }

    monkeypatch.setenv("ULTRON_NUM_CTX", "not-an-int")
    assert b._int_env("ULTRON_NUM_CTX", 8192) == 8192


def test_local_uses_ollama_api_chat_and_normalizes_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"message": {"role": "assistant", "content": "Fast local reply."}}

    def fake_post(
        url: str, *, json: dict[str, Any], timeout: Any, **_: Any
    ) -> _FakeResp:
        seen.append((url, json))
        return _FakeResp()

    monkeypatch.setattr(b.httpx, "post", fake_post)
    out = b._local([{"role": "user", "content": "hi"}])

    assert len(seen) == 1
    assert seen[0][0] == f"{b.LOCAL_URL}/api/chat"
    assert seen[0][1]["stream"] is False
    assert seen[0][1]["think"] is False
    assert out == {"role": "assistant", "content": "Fast local reply."}
    assert b._BRAIN["model"] == b.LOCAL_MODEL


def test_chat_stream_streams_local_tokens_when_omniroute_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda model: (f"{b.OMNIROUTE}/v1/chat/completions", {}, model),
    )

    class _FakeStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps({"message": {"content": "Hello "}, "done": False})
            yield ""
            yield "not-valid-json"
            yield json.dumps({"message": {"content": "world!"}, "done": True})

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen.append((url, json))
        if url == f"{b.LOCAL_URL}/api/chat":
            yield _FakeStreamResp()
            return
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    chunks, reply = _exhaust(b._chat_stream([{"role": "user", "content": "hi"}]))

    assert seen[0][0] == f"{b.OMNIROUTE}/v1/chat/completions"
    assert seen[1][0] == f"{b.LOCAL_URL}/api/chat"
    assert seen[1][1]["stream"] is True
    assert seen[1][1]["think"] is False
    assert chunks == ["Hello ", "world!"]
    assert reply == {"role": "assistant", "content": "Hello world!"}
    assert b._BRAIN["model"] == b.LOCAL_MODEL


def test_local_stream_updates_brain_when_stream_ends_without_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _EmptyStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps({"done": True})

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        assert url == f"{b.LOCAL_URL}/api/chat"
        yield _EmptyStreamResp()

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    chunks, reply = _exhaust(b._local_stream([{"role": "user", "content": "hi"}]))

    assert chunks == []
    assert reply == {"role": "assistant", "content": ""}
    assert b._BRAIN["model"] == b.LOCAL_MODEL
    assert isinstance(b._BRAIN["ms"], int)


def test_omniroute_cooldown_skips_repeat_connect_waits_and_clears_on_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_urls: list[str] = []
    omniroute_healthy = False
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda model: (f"{b.OMNIROUTE}/v1/chat/completions", {}, model),
    )

    class _FakeLocalStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps({"message": {"content": "Local"}, "done": True})

    class _FakeCloudStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield "data: " + json.dumps({"choices": [{"delta": {"content": "Cloud"}}]})
            yield "data: [DONE]"

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen_urls.append(url)
        if url == f"{b.LOCAL_URL}/api/chat":
            yield _FakeLocalStreamResp()
            return
        if not omniroute_healthy:
            raise httpx.ConnectError("connection refused")
        yield _FakeCloudStreamResp()

    monkeypatch.setattr(b.httpx, "stream", fake_stream)

    # First call hits OmniRoute, fails to connect, arms cooldown, and falls back.
    chunks1, reply1 = _exhaust(b._chat_stream([{"role": "user", "content": "one"}]))
    assert chunks1 == ["Local"]
    assert reply1 == {"role": "assistant", "content": "Local"}
    assert seen_urls == [
        f"{b.OMNIROUTE}/v1/chat/completions",
        f"{b.LOCAL_URL}/api/chat",
    ]
    assert b._OMNIROUTE_DOWN_UNTIL > 0.0

    # Second call within cooldown skips OmniRoute completely (zero 2s connect wait).
    seen_urls.clear()
    chunks2, reply2 = _exhaust(b._chat_stream([{"role": "user", "content": "two"}]))
    assert chunks2 == ["Local"]
    assert reply2 == {"role": "assistant", "content": "Local"}
    assert seen_urls == [f"{b.LOCAL_URL}/api/chat"]

    # Simulate cooldown expiration once OmniRoute comes back online:
    # the next request uses OmniRoute and clears _OMNIROUTE_DOWN_UNTIL.
    seen_urls.clear()
    omniroute_healthy = True
    monkeypatch.setattr(b, "_OMNIROUTE_DOWN_UNTIL", time.monotonic() - 1.0)
    chunks3, reply3 = _exhaust(b._chat_stream([{"role": "user", "content": "three"}]))
    assert seen_urls == [f"{b.OMNIROUTE}/v1/chat/completions"]
    assert chunks3 == ["Cloud"]
    assert reply3["content"] == "Cloud"
    assert b._OMNIROUTE_DOWN_UNTIL == 0.0

    # Non-default model failure must not arm the cooldown before CLOUD_MODEL.
    monkeypatch.setattr(b, "_OMNIROUTE_DOWN_UNTIL", 0.0)

    @contextlib.contextmanager
    def fake_stream_fallback(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen_urls.append(json["model"])
        if json["model"] == "some/other-model":
            raise httpx.ConnectError("refused")
        if url == f"{b.LOCAL_URL}/api/chat":
            yield _FakeLocalStreamResp()
            return
        yield _FakeCloudStreamResp()

    seen_urls.clear()
    monkeypatch.setattr(b.httpx, "stream", fake_stream_fallback)
    chunks4, reply4 = _exhaust(
        b._chat_stream([{"role": "user", "content": "four"}], model="some/other-model")
    )
    assert seen_urls == ["some/other-model", b.CLOUD_MODEL]
    assert chunks4 == ["Cloud"]
    assert reply4["content"] == "Cloud"
    assert b._OMNIROUTE_DOWN_UNTIL == 0.0


def test_chat_fallback_respects_omniroute_cooldown_and_resets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_urls: list[str] = []
    omniroute_healthy = False
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda model: (f"{b.OMNIROUTE}/v1/chat/completions", {}, model),
    )

    class _FakeLocalPostResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"message": {"role": "assistant", "content": "Local non-stream"}}

    class _FakeCloudPostResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "model": b.CLOUD_MODEL,
                "choices": [
                    {"message": {"role": "assistant", "content": "Cloud non-stream"}}
                ],
            }

    def fake_post(url: str, *, json: dict[str, Any], timeout: Any, **_: Any):
        seen_urls.append(url)
        if url == f"{b.LOCAL_URL}/api/chat":
            return _FakeLocalPostResp()
        if not omniroute_healthy:
            raise httpx.ConnectError("connection refused")
        return _FakeCloudPostResp()

    monkeypatch.setattr(b.httpx, "post", fake_post)

    assert b._chat([{"role": "user", "content": "one"}], False) == {
        "role": "assistant",
        "content": "Local non-stream",
    }
    assert seen_urls == [
        f"{b.OMNIROUTE}/v1/chat/completions",
        f"{b.LOCAL_URL}/api/chat",
    ]
    assert b._OMNIROUTE_DOWN_UNTIL > 0.0

    seen_urls.clear()
    assert b._chat([{"role": "user", "content": "two"}], False) == {
        "role": "assistant",
        "content": "Local non-stream",
    }
    assert seen_urls == [f"{b.LOCAL_URL}/api/chat"]

    seen_urls.clear()
    omniroute_healthy = True
    monkeypatch.setattr(b, "_OMNIROUTE_DOWN_UNTIL", time.monotonic() - 1.0)
    assert b._chat([{"role": "user", "content": "three"}], False) == {
        "role": "assistant",
        "content": "Cloud non-stream",
    }
    assert seen_urls == [f"{b.OMNIROUTE}/v1/chat/completions"]
    assert b._OMNIROUTE_DOWN_UNTIL == 0.0


def test_local_model_gets_fetched_facts_with_the_question_and_no_tool_orders():
    from ultron.server import ultron_brain as brain

    out = brain._local_payload(
        [
            {
                "role": "system",
                "content": brain._guard_prompt() + " Current local time: X.",
            },
            {"role": "user", "content": "weather in Spain?"},
            {"role": "system", "content": f"{brain._LIVE_DATA} for the user: 15 C"},
            {"role": "system", "content": f"{brain._REQUEST_NOW} use your tools now"},
        ],
        stream=False,
    )["messages"]
    assert [m["role"] for m in out] == ["system", "user"]
    assert "get_weather" not in out[0]["content"]
    assert "Current local time: X." in out[0]["content"]
    assert "15 C" in out[1]["content"] and "weather in Spain?" in out[1]["content"]


@pytest.mark.parametrize(
    ("said", "bare"),
    [
        ("check the weather", True),
        ("Ultron, what's the weather today?", True),
        ("will it rain tomorrow", True),
        ("what's the weather in Spain?", False),
        ("how does a weather radar work", False),
        ("open the weather app", False),
    ],
)
def test_weather_without_a_place(said: str, bare: bool) -> None:
    assert b._weather_bare(said) is bare


def _turns(*texts: str) -> list[dict[str, Any]]:
    roles = ("user", "assistant")
    return [{"role": roles[i % 2], "content": t} for i, t in enumerate(texts)]


@pytest.mark.parametrize(
    ("turns", "full"),
    [
        (("check the weather", "x", "in spain"), "What's the weather in spain?"),
        (
            ("check the weather", "Which city?", "Madrid"),
            "What's the weather in Madrid?",
        ),
        (
            ("weather in Seville", "x", "in spain", "x", "and in Madrid?"),
            "What's the weather in Madrid?",
        ),
        (("check the weather", "x", "for tomorrow"), None),
        (("check the weather", "x", "tell me a joke"), None),
        (("tell me a joke", "x", "in spain"), None),
        (("in spain",), None),
    ],
)
def test_a_place_alone_completes_the_weather_question(turns, full, monkeypatch) -> None:
    monkeypatch.setattr(b, "_is_place", lambda name, clear: True)
    assert b._weather_follow_up(_turns(*turns)) == full


def test_weather_without_a_saved_city_asks_which(monkeypatch) -> None:
    monkeypatch.delenv("ULTRON_HOME_CITY", raising=False)
    out = list(b.reply_events("t-weather", _turns("check the weather")))
    assert out == ["Which city?"]


def test_local_model_gets_tools_but_not_the_risky_ones(monkeypatch) -> None:
    monkeypatch.delenv("ULTRON_LOCAL_TOOLS", raising=False)
    names = {
        t["function"]["name"] for t in b._local_tools(_turns("open Calculator"), False)
    }
    assert {"open_app", "web_search"} <= names
    assert not any(n == "self_dev" or n.startswith("bugbounty_") for n in names)
    looked_up = [{"role": "system", "content": f"{b._LIVE_DATA} for the user: 15 C"}]
    assert b._local_tools(looked_up, False) == []
    monkeypatch.setenv("ULTRON_LOCAL_TOOLS", "0")
    assert b._local_tools(_turns("open Calculator"), False) == []


def test_local_stream_returns_ollama_tool_calls(monkeypatch) -> None:
    sent: dict[str, Any] = {}
    call = {"function": {"name": "open_app", "arguments": {"name": "Calculator"}}}
    lines = [
        json.dumps({"message": {"content": "", "tool_calls": [call]}}),
        json.dumps({"message": {"content": ""}, "done": True}),
    ]

    @contextlib.contextmanager
    def stream(method, url, **kw):
        sent.update(kw["json"])
        yield httpx.Response(
            200, text="\n".join(lines), request=httpx.Request(method, url)
        )

    monkeypatch.delenv("ULTRON_LOCAL_TOOLS", raising=False)
    monkeypatch.setattr(b.httpx, "stream", stream)
    old = {"id": "c1", "function": {"name": "system_status", "arguments": '{"a": 1}'}}
    _, msg = _exhaust(
        b._local_stream(
            [
                {"role": "user", "content": "open calculator"},
                {"role": "assistant", "content": "", "tool_calls": [old]},
                {"role": "tool", "tool_call_id": "c1", "content": "ok"},
            ],
            False,
        )
    )
    fn = msg["tool_calls"][0]["function"]
    assert (fn["name"], json.loads(fn["arguments"])) == (
        "open_app",
        {"name": "Calculator"},
    )
    assert sent["tools"]
    assert sent["messages"][-1]["tool_name"] == "system_status"
    assert sent["messages"][-2]["tool_calls"][0]["function"]["arguments"] == {"a": 1}
    sent.clear()
    _exhaust(b._local_stream([{"role": "user", "content": "open calculator"}]))
    assert "tools" not in sent  # Pilot's call: it has its own commands


def test_local_tools_fit_the_request() -> None:
    def names(said: str) -> list[str]:
        return [t["function"]["name"] for t in b._local_tools(_turns(said), False)]

    assert names("tell me a joke") == []
    assert names("close Notepad") == ["close_app"]
    tab = names("close this tab")  # the clicking tools exist on Windows only
    assert len(tab) > 1 and ("desktop_click" in tab) is b.desktop_control_enabled()
    assert "open_app" in names("open Calculator")


@pytest.mark.parametrize(
    ("expression", "answer"),
    [
        ("900000 + 800000", "1,700,000"),
        ("0.1+0.2", "0.3"),
        ("2+3*4", "14"),
        ("(1+2)*-3", "-9"),
        ("5-5", "0"),
        ("1,000*2", "2,000"),
        ("1/3", "0.333333"),
        ("2/3*3", "2"),
        ("1/30000", "0.0000333"),
        ("1e-400", "0"),
        ("999999999999999", "999,999,999,999,999"),
    ],
)
def test_sum(expression: str, answer: str) -> None:
    assert b._spoken(b._sum(expression)) == answer


@pytest.mark.parametrize(
    "big",
    ["9e999999*10", "1e200000", "-1e200000", "1e15", "9" * 199, "1e9999999999999"],
)
def test_a_huge_sum_is_refused_in_a_few_words(big: str) -> None:
    out = b._calculate("t-big", big, False, "")
    assert out.startswith("Not calculated") and len(out) < 120


def test_a_rounded_answer_says_about() -> None:
    assert b._calculate("t-sum", "1/3", False, "") == "1/3 is about 0.333333."
    assert b._calculate("t-sum", "1/4", False, "") == "1/4 = 0.25."
    b._FINAL.pop("t-sum", None)


@pytest.mark.parametrize("bad", ["1/0", "x+y", "__import__('os')", "9**9**9", "2+", ""])
def test_sum_refuses_anything_else(bad: str) -> None:
    with pytest.raises(ValueError):
        b._sum(bad)


def test_guessing_item_numbers_stops_early(monkeypatch) -> None:
    tried: list[str] = []

    def guess(convo, *a, **k):
        call = {"name": "desktop_type", "arguments": json.dumps({"id": len(tried)})}
        yield from ()
        return {"content": "", "tool_calls": [{"id": "c", "function": call}]}

    def miss(conv, name, args, said=""):
        tried.append(name)
        return "There is no item #9. Call desktop_elements to see the numbered list."

    monkeypatch.setattr(b, "_chat_stream", guess)
    monkeypatch.setattr(b, "_run_tool", miss)
    monkeypatch.setattr(b, "_prefetch", lambda *a: None)
    out = "".join(
        e
        for e in b.reply_events("t-miss", _turns("fill in the form"))
        if isinstance(e, str)
    )
    assert len(tried) == 3
    assert "couldn't finish" in out


@pytest.mark.parametrize(
    ("turns", "full"),
    [
        (
            (
                "what is the temperature right now?",
                "Which city?",
                "toledo",
                "x",
                "Can you tell me Madrid right now?",
            ),
            "What's the weather in Madrid right now?",
        ),
        (
            ("check the weather", "x", "what about Seville"),
            "What's the weather in Seville?",
        ),
        (("check the weather", "x", "tell me the news today"), None),
        (("check the weather", "Which city?", "tell me a joke"), None),
    ],
)
def test_more_ways_to_name_the_place(turns, full, monkeypatch) -> None:
    monkeypatch.setattr(b, "_is_place", lambda name, clear: True)
    assert b._weather_follow_up(_turns(*turns)) == full


def test_little_known_place_means_the_one_at_home(monkeypatch) -> None:
    def row(name, country, code, importance):
        address = {"country": country, "country_code": code}
        return {
            "name": name,
            "lat": "1",
            "lon": "2",
            "address": address,
            "importance": importance,
        }

    world = {
        "Toledo": [row("Toledo", "United States", "us", 0.3)],
        "Paris": [row("Paris", "France", "fr", 0.9)],
    }
    monkeypatch.setattr(b, "_home_country", lambda: "es")
    monkeypatch.setattr(
        b, "_nominatim", lambda q, c="": [row(q, "Spain", "es", 0.1)] if c else world[q]
    )
    assert b._geocode("Toledo")["country"] == "Spain"
    assert b._geocode("Paris")["country"] == "France"


def test_an_app_that_was_not_found_is_never_called_open(monkeypatch) -> None:
    def model(convo, *a, **k):
        yield from ()
        call = {"name": "open_app", "arguments": '{"name": "Nope"}'}
        return {"content": "", "tool_calls": [{"id": "c", "function": call}]}

    monkeypatch.setattr(b, "_chat_stream", model)
    monkeypatch.setattr(b, "_prefetch", lambda *a: None)
    monkeypatch.setattr(
        b, "_run_tool", lambda *a: "I couldn't find an app called Nope on this PC."
    )
    out = "".join(
        e
        for e in b.reply_events("t-app", _turns("start Nope for me"))
        if isinstance(e, str)
    )
    assert "couldn't find" in out and "haven't opened" in out


def test_a_search_is_not_called_opening_the_app(monkeypatch) -> None:
    def model(convo, *a, **k):
        yield from ()
        call = {"name": "open_website", "arguments": '{"url_or_search": "Nope"}'}
        return {"content": "", "tool_calls": [{"id": "c", "function": call}]}

    monkeypatch.setattr(b, "_chat_stream", model)
    monkeypatch.setattr(b, "_prefetch", lambda *a: None)
    monkeypatch.setattr(b, "_instant", lambda *a: None)
    monkeypatch.setattr(b, "_run_tool", lambda *a: "Searching Google for Nope.")
    out = "".join(
        e for e in b.reply_events("t-goo", _turns("open Nope")) if isinstance(e, str)
    )
    assert "searched Google" in out and "Nope" in out
    assert b._OPEN_ONLY.fullmatch("open Nope and press F5") is None


def _row(name: str, kind: str, importance: float, code: str = "us") -> dict[str, Any]:
    return {
        "name": name,
        "lat": "1",
        "lon": "2",
        "addresstype": kind,
        "importance": importance,
        "address": {"country": code.upper(), "country_code": code},
    }


# What OpenStreetMap's search really answers first for these words (30 December
# 2026), except Ronda, whose first answer is made weak here.
_MAP = {
    "lunch": [_row("Lunch (bike)", "road", 0.04)],
    "pizza": [_row("Pizza", "village", 0.15)],
    "bitcoin": [_row("Bitcoin", "amenity", 0.0)],
    "tomorrow": [_row("Tomorrow", "residential", 0.08)],
    "nothing": [_row("Nothing", "isolated_dwelling", 0.33)],
    "sure": [_row("Solaro", "village", 0.54)],
    "ok": [_row("Oklahoma", "state", 0.75)],
    "madrid": [_row("Madrid", "city", 0.82, "es")],
    "nice": [_row("Nice", "city", 0.72, "fr")],
    "ronda": [_row("Ronda", "hamlet", 0.3)],
}


@pytest.mark.parametrize(
    ("turns", "place"),
    [
        *(
            (("what's the weather in Madrid", "x", f"what about {word}"), None)
            for word in ("lunch", "pizza", "bitcoin")
        ),
        *(
            (("check the weather", "Which city?", word), None)
            for word in ("yes", "thanks", "I don't know", "sure", "ok", "no", "nothing")
        ),
        (("check the weather", "Which city?", "Nice"), "Nice"),
        (("weather in Nice", "x", "what about Madrid?"), "Madrid"),
        # A small town counts at home, if clearly named.
        (("check the weather", "Which city?", "Ronda"), "Ronda"),
        (("weather in Nice", "x", "what about Ronda"), None),
    ],
)
def test_only_a_real_place_continues_the_weather(turns, place, monkeypatch) -> None:
    home = {"ronda": [_row("Ronda", "town", 0.54, "es")]}
    monkeypatch.setattr(b, "_FOUND", {})
    monkeypatch.setattr(b, "_home_country", lambda: "es")
    monkeypatch.setattr(
        b, "_nominatim", lambda q, c="": (home if c else _MAP).get(q.lower(), [])
    )
    full = f"What's the weather in {place}?" if place else None
    assert b._weather_follow_up(_turns(*turns)) == full


def test_a_place_that_cannot_be_checked_is_left_to_the_ai(monkeypatch) -> None:
    def down(*a):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(b, "_nominatim", down)
    assert b._weather_follow_up(_turns("weather in Nice", "x", "and Madrid")) is None
    assert not b._is_place("Madrid", clear=True)


def test_a_checked_place_is_not_looked_up_twice(monkeypatch) -> None:
    asked: list[str] = []

    def search(q, c=""):
        asked.append(q)
        return _MAP[q.lower()]

    monkeypatch.setattr(b, "_FOUND", {})
    monkeypatch.setattr(b, "_home_country", lambda: "")
    monkeypatch.setattr(b, "_nominatim", search)
    assert b._is_place("Madrid", clear=True)
    assert b._geocode("Madrid")["name"] == "Madrid"
    assert asked == ["Madrid"]
