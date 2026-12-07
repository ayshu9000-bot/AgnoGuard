"""Ask the owner for exactly what the app's current screen asks for, and type it in.

Nothing about the screen is assumed: the questions are the field labels the Android UI tree shows,
and the button pressed is the first one below the last field. The emulator stays on that screen while
the run waits, so a one-time code can be answered on the screen that asked for it.
"""

from __future__ import annotations

import re
import shlex
import time
from typing import Any

from ..mobile.crawler import AdbUiAutomatorDriver, UIElement, parse_uiautomator_xml

SETTLE_TIMEOUT_S = 120  # a slow emulator takes this long to draw a web view
# Android's own "… isn't responding" popup: its Wait button. It covers the app, so it is pressed away.
NOT_RESPONDING_WAIT = "android:id/aerr_wait"


class ScreenUnreadable(Exception):
    """The app's screen never appeared. That is not the same as a screen that asks for nothing."""
_NAME = re.compile(r"[^a-z0-9]+")


def _hints(xml: str) -> list[str]:
    """The `hint` of every node, in the same order parse_uiautomator_xml walks them."""
    import xml.etree.ElementTree as ET  # noqa: PLC0415

    try:
        return [n.attrib.get("hint", "").strip() for n in ET.fromstring(xml[xml.find("<") :]).iter("node")]
    except ET.ParseError:
        return []


def read_screen(xml: str, package: str) -> tuple[list[tuple[dict[str, Any], UIElement]], list[UIElement], list[str]]:
    """(questions with their input element, the app's elements, visible texts) for one UI tree."""
    elements = parse_uiautomator_xml(xml)
    hints = _hints(xml)
    visible = [(i, e) for i, e in enumerate(elements) if e.package == package and e.bounds[2] > e.bounds[0] and e.bounds[3] > e.bounds[1]]
    texts = [e for _, e in visible if (e.text or e.content_desc) and not e.editable]
    questions: list[tuple[dict[str, Any], UIElement]] = []
    names: set[str] = set()
    for number, (index, el) in enumerate(((i, e) for i, e in visible if e.editable and e.enabled), start=1):
        hint = hints[index] if index < len(hints) else ""
        above = [t for t in texts if t.bounds[3] <= el.bounds[1] and not t.clickable]
        nearest = max(above, key=lambda t: t.bounds[3], default=None)
        label = (hint or el.content_desc or (nearest and (nearest.text or nearest.content_desc)) or el.text or f"Field {number} on the screen")[:80]
        name = _NAME.sub("_", label.lower()).strip("_")[:32] or f"field_{number}"
        if name in names:
            name = f"{name[:28]}_{number}"
        names.add(name)
        questions.append(({"name": name, "label": label, "secret": el.password}, el))
    return questions, [e for _, e in visible], [t.text or t.content_desc for t in texts]


def wait_for_screen(driver: AdbUiAutomatorDriver, package: str, should_cancel) -> tuple[list, list[UIElement], list[str]]:
    """The screen once it has stopped changing (a splash screen or a slow web view has nothing to read at first)."""
    deadline = time.monotonic() + SETTLE_TIMEOUT_S
    previous = None
    screen: tuple[list, list[UIElement], list[str]] = ([], [], [])
    covered = False
    while time.monotonic() < deadline and not should_cancel():
        driver._run(["shell", "rm", "-f", "/sdcard/agnoguard_ui.xml"])  # a failed dump must not return the last screen
        xml = driver.dump_hierarchy_xml()
        popup = next((e for e in parse_uiautomator_xml(xml) if e.resource_id == NOT_RESPONDING_WAIT), None)
        if popup is not None:
            covered, previous = True, None
            driver.tap(*_centre(popup))
            time.sleep(5)
            continue
        screen = read_screen(xml, package)
        seen = ([q["name"] for q, _ in screen[0]], screen[2])
        if (screen[0] or screen[2]) and seen == previous:
            break
        previous = seen
        time.sleep(2)
    if not (screen[0] or screen[2]) and not should_cancel():
        why = "Android kept reporting that it isn't responding: this computer is too short of memory for the emulator." if covered else "Nothing on the app's screen could be read."
        raise ScreenUnreadable(f"The app's screen never appeared. {why}")
    return screen


def _centre(el: UIElement) -> tuple[int, int]:
    return (el.bounds[0] + el.bounds[2]) // 2, (el.bounds[1] + el.bounds[3]) // 2


def fill_and_submit(driver: AdbUiAutomatorDriver, package: str, values: dict[str, str], should_cancel) -> str | None:
    """Type the owner's answers into the fields still on screen and press the button under them.
    Returns why it couldn't, or None."""
    questions, _, _ = wait_for_screen(driver, package, should_cancel)
    wanted = [(q, el) for q, el in questions if q["name"] in values]
    if not wanted:
        return "The screen changed while waiting, so the answers no longer fit it."
    for question, el in wanted:
        driver.tap(*_centre(el))
        driver._run(["shell", "input", "keyevent", "KEYCODE_MOVE_END", *["KEYCODE_DEL"] * 60])
        # `input text` goes through the device's shell: quoted so a value can never run as a command.
        driver._run(["shell", "input", "text", shlex.quote(values[question["name"]].replace(" ", "%s"))])
    driver._run(["shell", "input", "keyevent", "KEYCODE_ESCAPE"])  # close the keyboard
    time.sleep(1)
    after, elements, _ = wait_for_screen(driver, package, should_cancel)
    bottom = max((el.bounds[3] for _, el in after), default=0)
    buttons = [e for e in elements if e.clickable and e.enabled and not e.editable and e.bounds[1] >= bottom]
    if buttons:
        driver.tap(*_centre(min(buttons, key=lambda e: (e.bounds[1], e.bounds[0]))))
    else:
        driver._run(["shell", "input", "keyevent", "KEYCODE_ENTER"])
    time.sleep(3)
    return None
