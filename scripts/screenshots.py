"""Regenerate docs/screenshots/*.svg from the demo backend: `python scripts/screenshots.py`.

Some shots carry numbered callouts, drawn over the SVG by `annotate` at terminal cells (column, row) and explained in
README's "Tour". Each shot's marks are listed next to its call in `main`, found from what is on screen (`find`), so
they stay on their text when the demo's data changes."""

import asyncio
import os
import re
import tempfile
from pathlib import Path

from tui_trello.backend.demo import DemoBackend
from tui_trello.config import Settings
from tui_trello.ui.app import TrelloApp


class SlowBackend(DemoBackend):
    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()

    async def board_snapshot(self, board_id: str):
        await self.release.wait()
        return await super().board_snapshot(board_id)


OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"

# The app has already put RTL text in display order, cell by cell, as a terminal shows it. Stop browsers viewing the
# SVG from applying bidi again, which would reverse it back.
NO_BIDI = "<style>text { unicode-bidi: bidi-override; direction: ltr; }</style>"


MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 9, 41, 9  # Textual's SVG: the terminal starts below a title bar
CALLOUT = ('<g class="callout"><circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#fea62b" stroke="#0c0c0c" '
           'stroke-width="2"/><text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" dominant-baseline="central" '
           'font-family="arial" font-weight="bold" font-size="{size:.0f}px" fill="#0c0c0c">{number}</text></g>')


def annotate(svg: str, size: tuple[int, int], marks: list[tuple[int, int, int]]) -> str:
    """The SVG with a numbered circle over each mark, a (number, column, row) in a terminal of `size` (columns, rows).
    Cells are placed from the SVG's own viewBox: it holds the terminal between fixed margins."""
    box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    assert box, "no viewBox in Textual's SVG"
    width, height = map(float, box.groups())
    columns, rows = size
    cell_w = (width - 2 * MARGIN_X) / columns
    cell_h = (height - MARGIN_TOP - MARGIN_BOTTOM) / rows
    callouts = []
    for number, column, row in marks:
        assert 0 <= column < columns and 0 <= row < rows, f"mark {number} at ({column}, {row}) is off the screen"
        callouts.append(CALLOUT.format(x=MARGIN_X + (column + 0.5) * cell_w, y=MARGIN_TOP + (row + 0.5) * cell_h,
                                       r=cell_h * 0.62, size=cell_h * 0.7, number=number))
    return svg.replace("</svg>", "".join(callouts) + "</svg>", 1)


def find(app: TrelloApp, text: str | re.Pattern[str], nth: int = 0) -> tuple[int, int]:
    """The (column, row) where `text` (or a match of the pattern) starts on the screen, for a mark; the `nth` place it
    is, from the top."""
    pattern = text if isinstance(text, re.Pattern) else re.compile(re.escape(text))
    lines = ["".join(segment.text for segment in strip)
             for strip in app.screen._compositor.render_update(full=True).strips]
    found = [(match.start(), row) for row, line in enumerate(lines) if (match := pattern.search(line))]
    assert len(found) > nth, f"{pattern.pattern!r} isn't on the screen"
    return found[nth]


def marks_at(app: TrelloApp, *texts: str | re.Pattern[str] | tuple[str, int]) -> list[tuple[int, int, int]]:
    """Numbered marks, 1, 2, ..., each just left of where its text starts on the screen."""
    marks = []
    for number, text in enumerate(texts, 1):
        column, row = find(app, *(text if isinstance(text, tuple) else (text,)))
        marks.append((number, max(column - 2, 0), row))
    return marks


def save(app: TrelloApp, name: str, marks: list[tuple[int, int, int]] | None = None) -> None:
    path = Path(app.save_screenshot(f"{name}.svg", path=str(OUT)))
    svg = path.read_text()
    if marks:
        svg = annotate(svg, (app.size.width, app.size.height), marks)
    path.write_text(svg.replace("</svg>", f"{NO_BIDI}</svg>", 1) if NO_BIDI not in svg else svg)


AGO = re.compile(r"\d+ (minutes?|hours?|days?|weeks?) ago")  # how long ago, whatever the time it is now


def open_card(app: TrelloApp, name: str) -> None:
    """The full-screen card of the open board's card of this name."""
    app.open_card(next(card.id for card in app.store.snapshot.cards if card.name == name))


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    app = TrelloApp(DemoBackend(), Settings(default_board="b-product"))
    async with app.run_test(size=(130, 30)) as pilot:

        async def shot(name: str, *keys: str) -> None:
            await pilot.press(*keys)
            await pilot.pause(0.3)
            save(app, name)

        await shot("browser", "j", "l", "j")
        await shot("move-picker", "m", "d", "o")
        await shot("triage", "escape", "2")
        await shot("triage-filter", "f", *"#feat @ada", "enter")
        await pilot.resize_terminal(130, 46)  # the card is taller than the other screens
        open_card(app, "Move cards between lists")
        await pilot.pause(0.8)
        # 1 the votes, 2 the stickers, 3 the dates, 4 the custom fields, 5 the check item's assignee and due date
        save(app, "card", marks_at(app, "👍", "Stickers", "Due ", "Priority:", "Ask for a review"))
        await pilot.resize_terminal(130, 30)
        await pilot.press("escape")
        await shot("palette", "colon", *"command")
        await shot("mywork", "escape", "escape", "3")
        await shot("mywork-nopreview", "p")
        await shot("help", "p", "question_mark")
        await shot("notifications", "escape", "4")
        await pilot.press("3")
        await shot("arabic-mywork", "escape")
        app.open_board("b-arabic")
        await shot("arabic-browser", "1", "h", "l", "j", "j")
        await shot("arabic-card", "enter")
        await shot("arabic-triage", "escape", "2")

    app = TrelloApp(DemoBackend(), Settings(default_board="b-product"))
    async with app.run_test(size=(130, 30)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("j", "j", "l", "j", "t")
        await pilot.pause(0.3)
        await pilot.press(*"ur")
        await pilot.pause(0.3)
        save(app, "labels")

    app = TrelloApp(DemoBackend(), Settings(default_board="b-product"))
    async with app.run_test(size=(130, 30)) as pilot:
        await pilot.pause(0.3)
        # The browser's cards column: 1 a colour cover, 2 an image cover, 3 votes
        await pilot.press("j", "j", "l")
        await pilot.pause(0.3)
        save(app, "cover", marks_at(app, "▀▀▀▀▀▀▀▀", ("🖼", 0), "👍"))
        # The card's history: 1 a comment, 2 a move, 3 when and how long ago
        await pilot.press("i")
        await pilot.pause(0.5)
        save(app, "history", marks_at(app, "Grace Hopper commented", "Grace Hopper moved",
                                           AGO))
        # A checklist item's menu: 1 the item's assignee and due date, 2 the menu
        await pilot.press("escape", "x")
        await pilot.pause(0.5)
        await pilot.press("down", "down", "down", "ctrl+r")
        await pilot.pause(0.5)
        save(app, "checklist-edit", marks_at(app, "Due date…", "Move to the top"))

    # A board that takes a while to load, for the loading animation.
    backend = SlowBackend()
    app = TrelloApp(backend, Settings(default_board="b-product"))
    async with app.run_test(size=(130, 30)) as pilot:
        await pilot.pause(0.5)
        save(app, "loading")
        backend.release.set()


if __name__ == "__main__":
    os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()  # keep any drafts away from the real ones
    asyncio.run(main())
