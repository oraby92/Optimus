"""Learning by watching: the user does a job once, Ultron can repeat it from then on.

watch_steps notes what is pressed and typed, by name and not by place. The job is then
done the same way: a button that moved is no obstacle, and screen_task takes over where
the screen looks different. What a job on the screen may never press stays forbidden.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from ultron.server import screen_safety as safety

_showing: dict[str, str] = {}  # what is being shown now: {"name": ...}

_VALUES = """The user of a PC once showed a job called “{name}” by hand:
{way}

These texts were typed then:
{texts}

Now the user wants the job again, but this is different: “{now}”

Which of the typed texts has to be another one, and what exactly? Answer with one line \
for each, nothing else, the new text copied from the user's own words:
letter | new text
If the difference is not in one of these texts: OTHER"""


def _tools() -> list[dict[str, Any]]:
    known = "; ".join(_jobs()) or "none yet"
    return [
        {
            "type": "function",
            "function": {
                "name": "learned_job",
                "description": "Jobs the user once showed by hand on this PC. Learned: "
                f"{known}. When the user asks for one of these, call action 'do' "
                "instead of any other tool. When the user wants to show you a new one "
                "('watch me', 'learn this'), call 'watch' at once, and 'finish' as "
                "soon as they say they are done ('cancel' to drop it). 'list' tells "
                "what is learned, 'forget' drops one.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": [
                                "watch",
                                "finish",
                                "cancel",
                                "do",
                                "list",
                                "forget",
                            ],
                        },
                        "name": {"type": "string", "description": "The job's name"},
                        "now": {
                            "type": "string",
                            "description": "For 'do': what must be different this time "
                            "(another text, name or date), else empty",
                        },
                    },
                    "required": ["action"],
                },
            },
        }
    ]


def __getattr__(name: str) -> Any:
    if name == "TOOLS":  # asked for each message: a job learned just now is in it
        return _tools()
    raise AttributeError(name)


NAMES = {"learned_job"}


# -- what is learned -----------------------------------------------------------------


def _file() -> Path:
    from ultron.core.paths import get_config_dir

    return get_config_dir() / "learned_jobs.json"


def _jobs() -> dict[str, list[dict[str, Any]]]:
    try:
        return dict(json.loads(_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def _save(jobs: dict[str, Any]) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    new = _file().with_suffix(".new")
    new.write_text(json.dumps(jobs, ensure_ascii=False, indent=1), encoding="utf-8")
    new.replace(_file())  # all or nothing: half a file would forget every job


# -- showing -------------------------------------------------------------------------


def _watch(name: str) -> str:
    from ultron.server import watch_steps

    if watch_steps.recording():
        return "I'm already watching. Say you are done when you are."
    watch_steps.start()
    _showing["name"] = name
    return (
        "I'm watching. Do it now and say done at the end. I leave out password boxes."
    )


def _finish(name: str) -> str:
    from ultron.server import watch_steps

    # Ultron's own page in a browser is where "done" was typed.
    steps = [s for s in watch_steps.stop() if not s["window"].startswith("Ultron")]
    name = _showing.pop("name", "") or name or f"job {len(_jobs()) + 1}"
    if not steps:
        return "I didn't see any step, so I learned nothing."
    if why := next((w for s in steps if (w := _cannot(s["step"]))), ""):
        return f"I watched, but I can't repeat this one: {why}. I kept nothing."
    jobs, wanted, n = _jobs(), name, 1
    while name.casefold() in (known.casefold() for known in jobs):
        n += 1
        name = f"{wanted} {n}"
    _save({**jobs, name: steps})
    kept = f" I already knew a “{wanted}” and kept that one too." if n > 1 else ""
    return f"Learned “{name}”: {len(steps)} steps. Ask for it by its name.{kept}"


# The sentences of watch_steps, back to what is to be done.
_DONE = (
    (re.compile(r"clicked “(.+)” \[\w+\]$"), "click"),
    (re.compile(r"double-clicked “(.+)” \[\w+\]$"), "double"),
    (re.compile(r"right-clicked “(.+)” \[\w+\]$"), "right"),
    (re.compile(r"typed “(.*)” into “(.+)”$"), "type"),
    (re.compile(r"pressed (\S+)$"), "key"),
)
# On top of screen_safety.KEYS. No Ctrl+A: what comes next would replace all text.
_SHORTCUTS = re.compile(r"ctrl\+[cfnostvz]$")


def _parsed(step: str) -> tuple[str, str, str]:
    """(what, on which item, text to type); what is "" if it can't be redone."""
    for shape, what in _DONE:
        if hit := shape.match(step):
            if what == "type":
                return what, hit[2], hit[1]
            return what, hit[1], ""
    return "", step, ""


def _cannot(step: str) -> str:
    """Why this step may not or can't be repeated, else ""."""
    from ultron.server.watch_steps import _NONAME

    what, target, _text = _parsed(step)
    if not what:
        return f"you {step}"
    if what == "key":
        known = safety.KEYS.match(target) or _SHORTCUTS.match(target)
        return "" if known else f"I may not press {target}"
    if target == _NONAME:
        return "something you used has no name I could find again"
    why = safety.refuse(target) if what != "type" else ""
    return f"“{target}” is a button I may not press, {why}" if why else ""


# -- doing ---------------------------------------------------------------------------


def _window(step: dict[str, Any]) -> int:
    """The window this step was done in: by its title first, then the app's."""
    import uiautomation as auto

    from ultron.server import desktop_control as d

    # One program holds all Store apps, so there only the title tells.
    shared = step["app"] == "applicationframehost"
    with auto.UIAutomationInitializerInThread():
        for want in (step["window"], "" if shared else step["app"]):
            win = d._window(want) if want else None
            if win is not None and not safety.closed(win):
                return int(win.NativeWindowHandle)
    return 0


def _opened(step: dict[str, Any]) -> int:
    from ultron.server import desktop_control as d
    from ultron.server import pc_control

    if not _window(step):
        shared = step["app"] == "applicationframehost"
        name = step["window"] if shared else step["app"]
        pc_control.run("open_app", {"name": name}, "")
        end = time.monotonic() + 12
        while time.monotonic() < end and not _window(step) and not d.HALT():
            time.sleep(0.4)
        time.sleep(0.8)  # it fills in a moment after its window is there
    return _window(step)


def _changed(
    name: str, steps: list[dict[str, Any]], now: str, said: str
) -> list[dict[str, Any]] | None:
    """The steps with the new texts in them; None when the difference is another one."""
    from ultron.server import screen_task

    typed = [i for i, s in enumerate(steps) if _parsed(s["step"])[0] == "type"][:26]
    reply = screen_task.ask(
        _VALUES.format(
            name=name,
            way="; ".join(s["step"] for s in steps)[:3000],
            texts="\n".join(
                f"{chr(65 + n)}: {_parsed(steps[i]['step'])[2]}"
                for n, i in enumerate(typed)
            ),
            now=now,
        )
    )
    out, hits = list(steps), 0
    for letter, text in re.findall(r"^\W*([A-Z])\s*\|\s*(.+?)\s*$", reply, re.M):
        text, n = text.strip(' “”"*`'), ord(letter) - 65
        # An AI also makes values up: only what the user really said is typed.
        if n < len(typed) and text and text.casefold() in f"{now} {said}".casefold():
            box = _parsed(steps[typed[n]]["step"])[1]
            step = f"typed “{text}” into “{box}”"
            out[typed[n]] = {**steps[typed[n]], "step": step}
            hits += 1
    return out if hits else None


def _step(hwnd: int, step: str) -> str:
    """Repeat one step; "" when done, else why not. Every press, key and text passes the
    same checks as in screen_task."""
    from ultron.server import desktop_control as d
    from ultron.server import screen_task

    if why := _cannot(step):
        return why
    what, target, text = _parsed(step)
    if what == "key":
        if safety.KEYS.match(target):
            did = screen_task._key(hwnd, target)
            return did if screen_task._failed(did) else ""
        if not d.focus(hwnd):
            return "the window would not come to the front"
        if target == "ctrl+v" and not screen_task._box(hwnd):
            return "the keyboard is in no text box to paste into"
        d.press(target)
        return ""
    end = time.monotonic() + 4  # what the step before opened may still be coming
    while True:
        found = [
            e
            for e in screen_task._look(hwnd, 0)
            if " ".join(e.name.split())[:70].strip() == target
            and (what != "type" or e.type in d._TEXT_BOXES)
        ]
        if found or time.monotonic() > end or d.HALT():
            break
        time.sleep(0.25)
    if len(found) != 1:
        return f"“{target}” is there {len(found)} times"
    if what == "type":
        did = screen_task._type(hwnd, found[0], text, enter=False)
        return did if screen_task._failed(did) else ""
    how = {what: True} if what in ("double", "right") else {}
    return screen_task.press_item(hwnd, found[0], **how)


def _repeat(name: str, steps: list[dict[str, Any]], now: str, said: str) -> str:
    from ultron.server import desktop_control as d
    from ultron.server import screen_task

    def rest(at: int, why: str) -> str:
        """Go on by looking at the screen."""
        done = "; ".join(s["step"] for s in steps[:at]) or "nothing"
        left = "; ".join(s["step"] for s in steps[at:])
        goal = (
            f"“{name}”, a job the user once showed. Done so far: {done}. Still to do, "
            f"in this order: {left}. {why} What the user says now: {said[:150]} {now}"
        )
        return screen_task.work(lambda: _opened(steps[at]), goal[:3000])[1]

    if now:
        changed = _changed(name, steps, now, said)
        if changed is None:
            return rest(0, "This time something is different.")
        steps = changed
    hwnd, touch = 0, screen_task._last_touch()
    for at, step in enumerate(steps):
        if screen_task._user_busy(touch) is None:
            return "You are using the PC, so I left it to you."
        hwnd = _opened(step)
        if d.HALT():
            return "Stopped."
        why = _step(hwnd, step["step"]) if hwnd else "its window did not open"
        if why:
            return rest(at, f"The first of these did not work ({why}): find the way.")
        touch = screen_task._last_touch()
        time.sleep(0.15)
    time.sleep(0.5)
    shows = " | ".join(screen_task._written(hwnd)[:3])
    return f"Did all {len(steps)} steps of “{name}”." + (
        f" It shows: {shows}" if shows else ""
    )


def run(name: str, args: dict[str, Any], said: str) -> Any:
    from ultron.server import screen_jobs, watch_steps

    action = str(args.get("action") or "")
    job = " ".join(str(args.get("name") or "").split())[:60]
    now = " ".join(str(args.get("now") or "").split())[:300]
    if action == "watch":
        return {"final": _watch(job)}
    if action == "finish":
        if "name" not in _showing:
            return "I wasn't watching anything."
        return {"final": _finish(job)}
    if action == "cancel":
        watch_steps.stop()
        _showing.clear()
        return "I stopped watching and kept nothing."
    jobs = _jobs()
    if action == "list":
        return f"Learned: {'; '.join(jobs) or 'nothing yet'}."
    job = next((n for n in jobs if n.casefold() == job.casefold()), "")
    if not job:
        return f"I haven't learned that. Learned: {'; '.join(jobs) or 'nothing yet'}."
    if action == "forget":
        _save({n: steps for n, steps in jobs.items() if n != job})
        return f"I forgot “{job}”."
    if watch_steps.recording():
        return "I'm still watching you. Say done first."
    return {"final": screen_jobs.run(lambda: _repeat(job, jobs[job], now, said))}
