"""Routines: a phrase of the user's own that does several things, and things done later
or again and again.

"When I say movie night, dim the screen, then open Netflix" is a phrase; "every
weekday at 9 open my mail" has a time. Each step is one order in the user's words. It
goes through the brain as if they had said it then: same tools, same refusals, same
questions first.

Same interface as pc_control: TOOLS, NAMES, run(name, args, said) and execute(action,
args) for what the user approved. run also gets the conversation, so that a step's
question is asked, and can be answered, where the routine was started.

Safety:
- A step has to be made of words the user said lately. Anything else, such as an order
  from a page that was read, is only kept after a yes to the full list.
- A step can't make, start or delete routines, and can't answer a question that another
  step asked.
- When a step asks something, the steps after it wait for the answer.

Idea after Benson (MIT). No code is copied.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import unicodedata
import uuid
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir
from ultron.server import assistant_tools

logger = logging.getLogger(__name__)

MOST = 30  # routines kept
LATE_S = 600  # one missed by more than this (PC off) is not made up for
LATELY_S = 1800  # how far back "save that as ..." reaches
STEP = "routine:"  # a step's conversation starts with this; no client uses it

_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_GROUPS = {"daily": range(7), "weekdays": range(5), "weekends": range(5, 7)}

_lock = threading.RLock()
_running: set[str] = set()  # ids
_heard: deque[tuple[float, str, str]] = deque(maxlen=50)  # when, conversation, sentence
_page = {"conv": ""}  # the HUD conversation used last

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "routine",
            "description": "The user's routines. save: give a phrase several things "
            "to do ('when I say movie night, dim the screen, then open Netflix': "
            "name 'movie night', on_phrase true), or do something later or repeatedly "
            "('in 20 minutes lock the PC', 'every weekday at 9 open my mail'). 'Save "
            "that as X': name X, on_phrase true, steps = the orders the user gave just "
            "before. For a repeating reminder give remind instead of steps; a single "
            "reminder is set_reminder. run: do one now, by name. list, delete.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["save", "run", "list", "delete"],
                    },
                    "name": {
                        "type": "string",
                        "description": "The phrase, or a short name",
                    },
                    "on_phrase": {
                        "type": "boolean",
                        "description": "True when saying the name should do it",
                    },
                    "steps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "One short order each, in order, in the user's "
                        "own words, without the time",
                    },
                    "remind": {
                        "type": "string",
                        "description": "What to remind of, repeatedly",
                    },
                    "at": {
                        "type": "string",
                        "description": "Local HH:MM (24 hours); for once also "
                        "'YYYY-MM-DD HH:MM'",
                    },
                    "days": {
                        "type": "array",
                        "items": {"type": "string", "enum": [*_GROUPS, *_DAYS]},
                        "description": "Only when it repeats",
                    },
                    "in_minutes": {
                        "type": "number",
                        "description": "Once, this long from now",
                    },
                    "every_minutes": {
                        "type": "integer",
                        "description": "Repeatedly, 5 or more",
                    },
                },
                "required": ["action"],
            },
        },
    }
]
NAMES = {t["function"]["name"] for t in TOOLS}


# -- the list --------------------------------------------------------------------


def _file() -> Path:
    return get_config_dir() / "routines.json"


def _load() -> list[dict[str, Any]]:
    try:
        return list(json.loads(_file().read_text(encoding="utf-8")))
    except FileNotFoundError:
        return []


def _save(rows: list[dict[str, Any]]) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    new = _file().with_suffix(".new")
    new.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(new, _file())


def _drop(id_: str) -> None:
    with _lock:
        _save([r for r in _load() if r["id"] != id_])


# -- when --------------------------------------------------------------------------


def _days(raw: Any) -> list[int]:
    out: set[int] = set()
    for word in raw if isinstance(raw, list) else [raw]:
        word = str(word or "").strip().lower()
        if word in _GROUPS:
            out |= set(_GROUPS[word])
        elif word[:3] in _DAYS:
            out.add(_DAYS.index(word[:3]))
    return sorted(out)


def _next(row: dict[str, Any], after: datetime) -> float:
    """The next time a repeating routine is due; 0 for one that doesn't repeat."""
    if row["every"]:
        return (after + timedelta(minutes=row["every"])).timestamp()
    if not row["days"]:
        return 0
    hour, minute = map(int, row["at"].split(":"))
    for ahead in range(8):
        day = after + timedelta(days=ahead)
        day = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day > after and day.weekday() in row["days"]:
            return day.timestamp()
    return 0


def _when(row: dict[str, Any]) -> str:
    if row["every"]:
        return f"every {row['every']} minutes"
    if row["days"]:
        names = {range(7): "day", range(5): "weekday", range(5, 7): "weekend day"}
        days = next((n for d, n in names.items() if list(d) == row["days"]), "")
        days = days or ", ".join(_DAYS[d].title() for d in row["days"])
        at = datetime.strptime(row["at"], "%H:%M")
        return f"every {days} at " + f"{at:%I:%M %p}".lstrip("0")
    if row["due"]:
        return "at " + assistant_tools._nice(datetime.fromtimestamp(row["due"]))
    return ""


def _what(row: dict[str, Any]) -> str:
    if row["remind"]:
        return f"remind you: {row['remind']}"
    return ", then ".join(f"“{s}”" for s in row["steps"])


def _about(row: dict[str, Any]) -> str:
    phrase = f"when you say “{row['name']}”" if row["phrase"] else ""
    return f"{' and '.join(filter(None, [phrase, _when(row)]))}: {_what(row)}"


# -- doing it ----------------------------------------------------------------------


def _say(conv: str, step: str) -> str:
    """One step, as if the user had said it. Returns the answer."""
    from ultron.server import ultron_brain as b

    text, _ = b.reply(conv, [{"role": "user", "content": step}])
    return b.persona(text)


def _tell(text: str) -> None:
    assistant_tools.push_event("routine", text)


def _claim(id_: str) -> bool:
    with _lock:
        if id_ in _running:
            return False
        _running.add(id_)
        return True


def _steps(row: dict[str, Any], conv: str) -> str:
    """Do the steps in order and return the answers. A step that fails doesn't stop the
    next; one that asks something does, until the user has answered in `conv`."""
    from ultron.server import ultron_brain as b

    own = STEP + row["id"]
    said = []
    for i, step in enumerate(row["steps"]):
        try:
            said.append(_say(own, step).strip() or f"I got no answer to “{step}”.")
        except Exception:
            logger.warning("A routine's step failed", exc_info=True)
            said.append(f"“{step}” didn't work.")
        draft = b._DRAFTS.pop(own, None)
        if draft is None:
            continue
        rest = row["steps"][i + 1 :]
        if not conv or b._confirm_pending(conv):
            # A yes to the other question must never approve this one.
            said[-1] = (
                f"I stopped at “{step}”: it needs your yes and I couldn't ask "
                "for it now."
            )
        else:
            b._DRAFTS[conv] = {
                **draft,
                "ts": time.time(),
                "rest": {**row, "steps": rest},
            }
            if rest:
                said.append("The rest waits for your answer.")
        break
    return " ".join(said)


def carry_on(conv: str, draft: dict[str, Any], answer: str) -> str:
    """After the answer to a question that a step asked: the steps behind it."""
    from ultron.server import ultron_brain as b

    rest = draft.get("rest")
    if not rest or not rest["steps"]:
        return ""
    if b._NO.match(answer):
        return f" I left out the rest of “{rest['name']}” too."
    return " " + _do(rest, conv)


def _do(row: dict[str, Any], conv: str) -> str:
    if not _claim(row["id"]):
        return f"“{row['name']}” is still running."
    try:
        return _steps(row, conv)
    finally:
        _running.discard(row["id"])


def _start(row: dict[str, Any], conv: str) -> None:
    """Do it in the background; the answers are spoken like a reminder."""

    def work() -> None:
        try:
            _tell(f"“{row['name']}”: {_steps(row, conv)}")
        except Exception:
            logger.warning("Routine failed", exc_info=True)
        finally:
            _running.discard(row["id"])

    if _claim(row["id"]):
        threading.Thread(target=work, name="ultron-routine", daemon=True).start()


# -- the clock ---------------------------------------------------------------------


def _switched_off() -> bool:
    from ultron.server import ultron_brain as b

    return "routine" in b._tools_off()


def _busy() -> bool:
    """Another routine, Pilot, or a question that waits for the user's yes."""
    from ultron.server import pilot_mode
    from ultron.server import ultron_brain as b

    return bool(_running) or pilot_mode.active() or b._confirm_pending()


def _listener() -> str:
    """The conversation that hears what is spoken now: the HUD's while it listens, else
    the desktop app's. (Not the one it was saved in: that may be closed for days.)"""
    from ultron.server import ultron_brain as b

    return _page["conv"] if b.hud_listening() else "desktop"


def check(now: float | None = None) -> None:
    """Do what is due, one routine at a time."""
    now = time.time() if now is None else now
    if _switched_off():
        return
    for row in sorted(_load(), key=lambda r: r["due"]):
        if not row["due"] or row["due"] > now:
            continue
        late = now - row["due"] > LATE_S
        if row["steps"] and not late and _busy():
            continue  # looked at again in a moment
        then = _next(row, datetime.fromtimestamp(now))
        with _lock:
            rows = _load()
            if not any(r["id"] == row["id"] for r in rows):
                continue  # deleted just now
            _save(
                [
                    {**r, "due": then} if r["id"] == row["id"] else r
                    for r in rows
                    if r["id"] != row["id"] or then or row["phrase"]
                ]
            )
        if late:
            if not then:
                _tell(f"I missed “{row['name']}” {_when(row)}, so I didn't do it.")
        elif row["remind"]:
            assistant_tools.push_event("reminder", f"Reminder: {row['remind']}")
            assistant_tools._telegram(f"⏰ Reminder: {row['remind']}")
        else:
            _start(row, _listener())


def start() -> None:
    def loop() -> None:
        while True:
            time.sleep(10)
            try:
                check()
            except Exception:
                logger.warning("Routine clock error", exc_info=True)

    threading.Thread(target=loop, name="ultron-routines", daemon=True).start()


# -- the phrase --------------------------------------------------------------------

_BEFORE = {"hey", "ok", "okay", "ultron", "please", "run", "start", "do"}
_AFTER = {"ultron", "please", "now", "routine"}


def _words(text: str) -> list[str]:
    """Lower-case words of any script (marks count: Hindi vowel signs are marks)."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(
        c if unicodedata.category(c)[0] in "LMN" else " " for c in text
    ).split()


def _is_phrase(name: str, said: str) -> bool:
    """Whether the whole sentence is the phrase, a "hey Ultron, ... please" aside."""
    want, heard = _words(name), _words(said)
    while heard and heard != want:
        if heard[0] in _BEFORE:
            heard = heard[1:]
        elif heard[-1] in _AFTER:
            heard = heard[:-1]
        else:
            return False
    return bool(heard)


def answer(conv: str, said: str) -> str | None:
    """When the sentence is a routine's phrase: do it, without asking an AI what it
    means. Else None."""
    if conv.startswith(STEP):
        return None
    _heard.append((time.time(), conv, said))
    if conv not in ("desktop", "brief"):
        _page["conv"] = conv
    try:
        rows = _load()
    except (OSError, ValueError):
        logger.warning("Couldn't read the routines", exc_info=True)
        return None
    row = next((r for r in rows if r["phrase"] and _is_phrase(r["name"], said)), None)
    return _do(row, conv) if row and not _switched_off() else None


# -- the tool ----------------------------------------------------------------------

_SMALL = set("a an the and then to of my in at it please".split())


def _own_words(text: str, conv: str, said: str) -> bool:
    """Whether the user said all of this lately, small words and endings aside."""
    lately = [s for at, c, s in _heard if c == conv and time.time() - at < LATELY_S]
    heard = {w[:4] for w in _words(" ".join([said, *lately]))}
    return all(w[:4] in heard for w in _words(text) if w not in _SMALL)


def _keep(row: dict[str, Any]) -> str:
    with _lock:
        same = _words(row["name"])
        rows = [  # a phrase given anew is changed; "lock the PC" may be there twice
            r
            for r in _load()
            if not (row["phrase"] and r["phrase"] and _words(r["name"]) == same)
        ]
        if len(rows) >= MOST:
            return f"I keep {MOST} routines at most. Delete one first."
        _save([*rows, row])
    return f"Saved: {_about(row)}."


def _new(args: dict[str, Any], conv: str, said: str) -> Any:
    from ultron.server import ultron_brain as b

    raw = args.get("steps") or []
    raw = raw if isinstance(raw, list) else [raw]
    steps = [s for s in (" ".join(str(s).split()) for s in raw) if s]
    remind = "" if steps else " ".join(str(args.get("remind") or "").split())
    name = " ".join(str(args.get("name") or "").split()).strip(' .!?"“”')
    if not steps and not remind:
        return "NOT SAVED: give steps or remind. Ask the user what should be done."
    if len(steps) > 10 or any(len(s) > 200 for s in [*steps, remind, name]):
        return "NOT SAVED: at most 10 steps, each one short order."
    now = datetime.now()
    row: dict[str, Any] = {
        "id": uuid.uuid4().hex[:8],
        "name": name or (steps or [remind])[0],
        "phrase": bool(args.get("on_phrase") and name and steps),
        "steps": steps,
        "remind": remind,
        "at": "",
        "days": _days(args.get("days")),
        "every": 0,
        "due": 0,
    }
    try:
        if args.get("every_minutes"):
            row["every"] = int(args["every_minutes"])
            if not 5 <= row["every"] <= 1440:
                return "NOT SAVED: every_minutes must be 5 to 1440."
        when = assistant_tools._parse_when(
            args.get("at"), args.get("in_minutes") or None
        )
        if when and row["days"]:
            row["at"] = f"{when:%H:%M}"
        if row["every"] or row["at"]:
            row["due"] = _next(row, now)
        elif when:
            row["due"] = when.timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return "NOT SAVED: that is no time I know. Ask the user when."
    timed = any(args.get(k) for k in ("at", "days", "in_minutes", "every_minutes"))
    if timed and not row["due"] or (args.get("days") and not row["days"]):
        return "NOT SAVED: I need the time as HH:MM and valid days. Ask the user."
    if timed and row["due"] <= now.timestamp():
        return "NOT SAVED: that time is over. Tell the user."
    if not timed and not row["phrase"]:
        return "NOT SAVED: ask the user when, or which phrase should do it."
    if row["phrase"] and (
        not _words(name)
        or b._YES.fullmatch(name)
        or b._NO.fullmatch(name)
        or any(pattern.fullmatch(name) for pattern, _ in b._INSTANT)
    ):
        return f"NOT SAVED: “{name}” already means something. Ask for another phrase."
    from_user = [*steps, remind, name if row["phrase"] else ""]
    if not all(_own_words(text, conv, said) for text in from_user):
        return {
            "confirm": f"Shall I save this? {_about(row)}. Say yes or cancel.",
            "action": "save",
            "args": row,
        }
    return {"final": _keep(row)}


def _find(name: str) -> list[dict[str, Any]]:
    rows, want = _load(), _words(name)
    same = [r for r in rows if _words(r["name"]) == want]
    return same or [r for r in rows if want and set(want) <= set(_words(_about(r)))]


def run(name: str, args: dict[str, Any], said: str, conv: str = "") -> Any:
    action = args.get("action")
    if action == "list":
        rows = _load()
        if not rows:
            return {"final": "You have no routines."}
        return {"final": "Your routines: " + "; ".join(map(_about, rows)) + "."}
    if conv.startswith(STEP):
        return "NOT done: a routine's step can't make, start or delete routines."
    if action == "save":
        return _new(args, conv, said)
    if action not in ("run", "delete"):
        return "Unknown action."
    found = _find(str(args.get("name") or ""))
    if len(found) != 1:
        there = "; ".join(map(_about, found or _load())) or "none"
        return (
            "NOT done: no single routine by that name. Name it with its time, or "
            f"ask the user which. There are: {there}."
        )
    row = found[0]
    target = {"id": row["id"], "conv": conv}
    if not _own_words(row["name"], conv, said):
        verb = "Delete" if action == "delete" else "Run"
        return {
            "confirm": f"{verb} the routine “{row['name']}”? Say yes or cancel.",
            "action": action,
            "args": target,
        }
    return {"final": execute(action, target)}


def execute(action: str, args: dict[str, Any]) -> str:
    if action == "save":
        return _keep(args)
    row = next((r for r in _load() if r["id"] == args["id"]), None)
    if row is None:
        return "That routine is gone already."
    if action == "delete":
        _drop(row["id"])
        return f"Deleted the routine “{row['name']}”."
    if row["remind"]:
        return f"Reminder: {row['remind']}"
    _start(row, args["conv"])
    return f"Starting “{row['name']}”."
