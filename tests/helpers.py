"""Helpers shared by the end-to-end tests that drive the app with key presses."""

from __future__ import annotations


def screen_lines(app) -> list[str]:
    return ["".join(segment.text for segment in strip).rstrip()
            for strip in app.screen._compositor.render_update(full=True).strips]


def toasts(app) -> list[str]:
    return [toast.message for toast in app._notifications]


async def settle(pilot, times: int = 4) -> None:
    for _ in range(times):
        await pilot.pause()


async def choose_row(pilot, text: str) -> None:
    """In a picker, type enough of a row to put it first, and press enter."""
    await pilot.press(*text, "enter")
    await settle(pilot)


async def pick(pilot, label: str) -> None:
    """In a picker, highlight the row with exactly this label and press enter."""
    from textual.widgets import OptionList

    screen = pilot.app.screen
    row = next(n for n, choice in enumerate(screen.shown) if choice.label == label)
    screen.query_one(OptionList).highlighted = row
    await pilot.press("enter")
    await settle(pilot)


def labels(screen) -> list[str]:
    """The labels of the rows a picker shows."""
    return [choice.label for choice in screen.shown]
