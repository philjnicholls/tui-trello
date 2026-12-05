"""Reusable modals: a fuzzy picker (boards, lists, labels, checklist items, attachments, files, ...) and a text
prompt (comments, descriptions)."""

from __future__ import annotations

import asyncio
import re
import webbrowser
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Generic, TypeVar

from rich.style import Style
from rich.text import Span, Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.content import Content
from textual.fuzzy import Matcher
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import Input, Label, OptionList, TextArea
from textual.widgets.option_list import Option

from tui_trello import links, when
from tui_trello.backend import ACTIONS_LIMIT, BackendError, DownloadRefused
from tui_trello.emoji import with_emoji
from tui_trello.files import human_size
from tui_trello.mentions import candidates, typing_mention
from tui_trello.models import LABEL_COLOURS, STICKERS, Action, Attachment, Board, Card, Checklist, Member, sticker_emoji
from tui_trello.models import Label as TrelloLabel
from tui_trello.store import LABEL_COLOURS as LABEL_COLOUR_NAMES
from tui_trello.ui import clipboard, keymap, markdown, render
from tui_trello.ui.bidi import BidiText, has_rtl
from tui_trello.ui.commands import match_score
from tui_trello.ui.render import ago, unread_badge

T = TypeVar("T")


def to_content(text: Text) -> Content:
    """A Rich `Text` as Textual `Content`. Textual parses a style given as a string with its own colour names, which
    differ from Rich's (`dark_orange`, `dodger_blue1`), and drops the colour without a word if it can't; so a string
    style, the text's own or a span's, is parsed by Rich first."""
    text = text.copy()
    if isinstance(text.style, str) and text.style:
        text.style = Style.parse(text.style)
    text.spans = [Span(span.start, span.end, Style.parse(span.style) if isinstance(span.style, str) else span.style)
                  for span in text.spans]
    return Content.from_rich_text(text)


@dataclass(frozen=True)
class Choice(Generic[T]):
    label: str  # what typing matches against
    value: T
    hint: str = ""  # dim text after the label
    marker: Text | None = None  # shown before the label, e.g. a label's colour
    text: Text | None = None  # the label styled, e.g. from Markdown; its plain text must be the label
    search: str = ""  # the name as stored, if the label shows it differently (`:rocket:` as 🚀): typing matches it too
    search_only: bool = False  # match `search` alone: the label is long, and fuzzy matching all of it would be slow


class PickerScreen(ModalScreen[T | None]):
    """Type to filter, Enter to choose, Esc to cancel. Dismisses with the chosen value or None.

    `choices` may be a coroutine function: the picker opens at once and fills in when it returns, keeping whatever
    was typed meanwhile. Subclasses can override `choose()` to stay open (see `LabelPickerScreen`) and `extras()` to
    add entries that don't depend on matching, such as "create".
    """

    DEFAULT_CSS = """
    PickerScreen { align: center middle; }
    PickerScreen > Vertical {
        width: 60; max-width: 90%; height: auto; max-height: 70%;
        border: round $accent; background: $surface; padding: 0 1;
    }
    PickerScreen .title { text-style: bold; color: $accent; padding: 0 0 1 0; }
    PickerScreen .hint { color: $text-muted; margin-top: 1; width: 100%; }
    PickerScreen Input, PickerScreen Input:focus { border: none; height: 1; padding: 0; margin-bottom: 1; }
    PickerScreen OptionList { border: none; height: auto; max-height: 20; background: transparent; }
    """

    BINDINGS = [
        Binding("escape", "close", "Close", id="picker.close"),
        Binding("ctrl+j,down,ctrl+n", "cursor(1)", "Down", show=False, id="picker.down"),
        Binding("ctrl+k,up,ctrl+p", "cursor(-1)", "Up", show=False, id="picker.up"),
    ]

    FOCUS_WIDGETS = (Input, OptionList)  # the widgets whose own keys can't be changed
    HINT = ""  # with {id} placeholders for keys
    PLACEHOLDER = "Type to filter…"

    def __init__(self, title: str, choices: list[Choice[T]] | Callable[[], Awaitable[list[Choice[T]]]]) -> None:
        super().__init__()
        self.title_text = title
        self.loader = None if isinstance(choices, list) else choices
        self.choices: list[Choice[T]] = choices if isinstance(choices, list) else []
        self.loaded = self.loader is None
        self.shown: list[Choice[T]] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title_text, classes="title")
            yield Input(placeholder=self.PLACEHOLDER)
            yield OptionList()
            if self.HINT:
                yield Label(keymap.of(self.app).fill(self.HINT), classes="hint")

    def on_mount(self) -> None:
        if self.loader:
            self.query_one(OptionList).set_options([Option(Text("Loading…", style="dim"), disabled=True)])
            self.load()
        else:
            self.refilter()

    @work
    async def load(self) -> None:
        try:
            self.choices = await self.loader()
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            self.dismiss(None)
            return
        self.loaded = True
        self.refilter()

    @property
    def query_text(self) -> str:
        return self.query_one(Input).value

    @on(Input.Changed)
    def on_query(self) -> None:
        if self.loaded:
            self.refilter()

    def extras(self, query: str) -> list[Choice[T]]:
        return []

    def refilter(self) -> None:
        query = self.query_text
        options = self.query_one(OptionList)
        if query:
            matcher = Matcher(query)
            scored = [(self.score(matcher, c), c) for c in self.choices]
            matches = [c for score, c in sorted(scored, key=lambda sc: -sc[0]) if score > 0]
            prompts = [self.highlight(matcher, c) for c in matches]
        else:
            matches = self.choices
            prompts = [to_content(c.text) if c.text else c.label for c in matches]
        extras = self.extras(query)
        self.shown = matches + extras
        options.set_options([self.option(p, c) for p, c in zip(prompts, matches, strict=True)]
                            + [self.option(c.label, c) for c in extras])
        options.highlighted = 0 if self.shown else None

    @staticmethod
    def score(matcher: Matcher, choice: Choice) -> float:
        """How well the query matches the label or, if it has one, the stored name."""
        if choice.search_only:
            return matcher.match(choice.search)
        return match_score(matcher, choice.label, choice.search)

    @staticmethod
    def highlight(matcher: Matcher, choice: Choice) -> Content:
        """The label, styled if the choice has `text`, with the matched letters highlighted."""
        content = to_content(choice.text) if choice.text else Content(choice.label)
        if choice.search_only:
            return content
        _, offsets = matcher.fuzzy_search.match(matcher.query, choice.label)
        for offset in offsets:
            if not choice.label[offset].isspace():
                content = content.stylize(matcher.match_style, offset, offset + 1)
        return content

    @staticmethod
    def option(prompt: str | Content, choice: Choice) -> Option:
        """`prompt` is the label, or the label with the matched letters highlighted."""
        marker = choice.marker or Text("")
        hint = Text(f"  {choice.hint}", style="dim") if choice.hint else Text("")
        if has_rtl(choice.label):  # fuzzy highlighting is in logical order; show the reordered name instead
            return Option(BidiText(Text.assemble(marker, choice.text or choice.label, hint), align_rtl=False))
        return Option(Content.assemble(to_content(marker), prompt, to_content(hint)))

    def action_cursor(self, step: int) -> None:
        options = self.query_one(OptionList)
        if options.option_count:
            options.highlighted = ((options.highlighted or 0) + step) % options.option_count

    def action_close(self) -> None:
        self.dismiss(None)

    def choose(self, choice: Choice[T]) -> None:
        self.dismiss(choice.value)

    @on(Input.Submitted)
    def on_submit(self) -> None:
        highlighted = self.query_one(OptionList).highlighted
        if highlighted is not None and self.shown:
            self.choose(self.shown[highlighted])

    @on(OptionList.OptionSelected)
    def on_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_index < len(self.shown):
            self.choose(self.shown[event.option_index])


class ConfirmScreen(ModalScreen[bool]):
    """A question with a yes: only the yes key confirms (not Enter, which a habit could press). Dismisses with True
    for yes, False for anything else. `title` and `message` are drawn as they are: they may hold a card's name."""

    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical {
        width: 60; max-width: 90%; height: auto; border: round $accent; background: $surface; padding: 0 1;
    }
    ConfirmScreen Label { width: 100%; }
    ConfirmScreen .title { text-style: bold; color: $accent; }
    ConfirmScreen .hint { color: $text-muted; margin-top: 1; }
    """

    BINDINGS = [
        Binding("y", "confirm", "Yes", id="confirm.yes"),
        Binding("n,escape", "cancel", "Cancel", id="confirm.no"),
    ]

    def __init__(self, title: str, message: str, verb: str) -> None:
        super().__init__()
        self.title_text = title
        self.message = message
        self.verb = verb

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title_text, classes="title", markup=False)
            yield Label(self.message, markup=False)
            yield Label(keymap.of(self.app).fill("{confirm.yes}: ") + f"{self.verb} · "
                        + keymap.of(self.app).fill("{confirm.no}: cancel"), classes="hint", markup=False)

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class TextPromptScreen(ModalScreen[str | None]):
    """A text box. Enter saves, alt+enter (or ctrl+j) starts a new line, Esc cancels. Dismisses with the text
    (stripped, unless `strip` is False; None if blank), or None if cancelled.

    `multiline` makes it an editor for longer text: bigger, enter starts a new line, ctrl+s saves, and it dismisses
    with the text as typed, blank included (clearing a description is an edit), None only if cancelled.

    `text` is what the box starts with (a draft). `on_change` is called with the text a moment after typing stops,
    and when the box closes either way, so the caller can keep a draft. `hint` is added to the keys shown below.

    With `mentions` (a coroutine function returning members), typing "@" shows matching members below the box:
    tab or enter puts in the highlighted one's @username, up and down choose, Esc hides the list.

    With `attach` (a coroutine function that uploads a file and returns the text to put in for it), ctrl+o browses
    for a file and puts its link in at the cursor.
    """

    DEFAULT_CSS = """
    TextPromptScreen { align: center middle; }
    TextPromptScreen > Vertical {
        width: 70; max-width: 90%; height: auto; border: round $accent; background: $surface; padding: 0 1;
    }
    TextPromptScreen .title { text-style: bold; color: $accent; }
    TextPromptScreen .hint { color: $text-muted; }
    TextPromptScreen TextArea { height: 10; }
    TextPromptScreen.editor > Vertical { width: 100; }
    TextPromptScreen.editor TextArea { height: 70vh; }
    TextPromptScreen .notice { color: $warning; }
    TextPromptScreen #mentions { display: none; height: auto; max-height: 8; border: none; background: $boost; }
    TextPromptScreen #mentions.visible { display: block; }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", priority=True, id="editor.cancel"),
        Binding("enter", "enter", "Save", priority=True, id="editor.enter"),
        Binding("ctrl+s", "save", "Save", show=False, priority=True, id="editor.save"),
        Binding("tab", "accept_mention", "Mention", show=False, priority=True, id="editor.mention"),
        Binding("down", "mention_cursor(1)", "Next mention", show=False, priority=True, id="editor.mention_down"),
        Binding("up", "mention_cursor(-1)", "Previous mention", show=False, priority=True, id="editor.mention_up"),
        # alt+enter needs ui/keys_compat.py
        Binding("alt+enter,ctrl+j", "newline", "New line", priority=True, id="editor.newline"),
        Binding("ctrl+o", "attach", "Attach a file", show=False, priority=True, id="editor.attach"),
    ]

    FOCUS_WIDGETS = (TextArea,)

    DRAFT_DELAY = 0.4  # seconds after the last key before `on_change`

    def __init__(self, title: str, mentions: Callable[[], Awaitable[list[Member]]] | None = None, *,
                 text: str = "", multiline: bool = False, on_change: Callable[[str], None] | None = None,
                 notice: str = "", attach: Callable[[Path], Awaitable[str]] | None = None, hint: str = "",
                 strip: bool = True) -> None:
        super().__init__(classes="editor" if multiline else "")
        self.attach = attach
        self.title_text = title
        self.initial_text = text
        self.multiline = multiline
        self.on_change = on_change
        self.notice = notice
        self.hint = hint
        self.strip = strip
        self.change_timer: Timer | None = None
        self.mentions_loader = mentions
        self.members: list[Member] | None = None
        self.suggested: list[Member] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title_text, classes="title")
            if self.notice:
                yield Label(self.notice, classes="notice")
            yield TextArea(self.initial_text)
            yield OptionList(id="mentions")
            if self.multiline:
                hint = "{editor.save} save · {editor.enter} new line · {editor.cancel} close"
            else:
                hint = "{editor.enter} send · {editor.newline} new line · {editor.cancel} close"
            if self.on_change:
                hint += " (keeps a draft)"
            if self.mentions_loader:
                hint += " · @ mention"
            if self.attach:
                hint += " · {editor.attach} attach a file"
            if self.hint:
                hint += f" · {self.hint}"
            yield Label(keymap.of(self.app).fill(hint), classes="hint")

    def on_mount(self) -> None:
        area = self.query_one(TextArea)
        area.move_cursor(area.document.end)

    @property
    def suggesting(self) -> bool:
        return bool(self.suggested)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # While no suggestions are showing, tab and the arrows belong to the text box.
        if action in ("accept_mention", "mention_cursor"):
            return self.suggesting
        if action == "attach":
            return self.attach is not None
        return True

    @on(TextArea.Changed)
    @on(TextArea.SelectionChanged)
    def on_text(self) -> None:
        self.suggest()

    @on(TextArea.Changed)
    def on_edit(self) -> None:
        if self.on_change:
            if self.change_timer:
                self.change_timer.stop()
            self.change_timer = self.set_timer(self.DRAFT_DELAY, self.report_change)

    def report_change(self) -> None:
        if self.change_timer:
            self.change_timer.stop()
            self.change_timer = None
        if self.on_change:
            self.on_change(self.query_one(TextArea).text)

    @work(exclusive=True, group="mentions")
    async def suggest(self) -> None:
        query = self.typing()
        if query is None or not self.mentions_loader:
            self.show_suggestions([])
            return
        if self.members is None:
            try:
                self.members = await self.mentions_loader()
            except BackendError as exc:
                self.notify(str(exc), severity="error")
                self.members = []
        self.show_suggestions(candidates(self.members, query))

    def typing(self) -> str | None:
        area = self.query_one(TextArea)
        row, column = area.cursor_location
        return typing_mention(area.document.get_line(row)[:column])

    def show_suggestions(self, members: list[Member]) -> None:
        from tui_trello.ui.bidi import visual

        self.suggested = members
        options = self.query_one("#mentions", OptionList)
        options.set_class(bool(members), "visible")
        options.set_options(
            Option(Text.assemble((f"@{m.username}", "bold cyan"), "  ", visual(Text(m.full_name, style="dim"))))
            for m in members
        )
        options.highlighted = 0 if members else None
        self.refresh_bindings()

    def action_mention_cursor(self, step: int) -> None:
        options = self.query_one("#mentions", OptionList)
        options.highlighted = ((options.highlighted or 0) + step) % len(self.suggested)

    def action_accept_mention(self) -> None:
        query = self.typing()
        highlighted = self.query_one("#mentions", OptionList).highlighted
        if query is None or highlighted is None:
            return
        area = self.query_one(TextArea)
        row, column = area.cursor_location
        area.replace(f"@{self.suggested[highlighted].username} ", (row, column - len(query) - 1), (row, column))
        self.show_suggestions([])

    def action_cancel(self) -> None:
        if self.suggesting:
            self.show_suggestions([])
        else:
            self.report_change()
            self.dismiss(None)

    def action_enter(self) -> None:
        if self.suggesting:
            self.action_accept_mention()
        elif self.multiline:
            self.action_newline()
        else:
            self.action_save()

    def action_save(self) -> None:
        if self.suggesting:
            self.action_accept_mention()
            return
        self.report_change()  # the caller drops the draft once the text is safely on Trello
        text = self.query_one(TextArea).text
        if self.multiline:
            self.dismiss(text)
        else:
            self.dismiss((text.strip() if self.strip else text) if text.strip() else None)

    def action_newline(self) -> None:
        self.query_one(TextArea).insert("\n")

    @work(group="attach")
    async def action_attach(self) -> None:
        if not self.attach or not (path := await self.app.push_screen_wait(FilePickerScreen())):
            return
        try:
            text = await self.attach(path)
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            return
        area = self.query_one(TextArea)
        area.insert(text)
        area.focus()


class LabelPickerScreen(PickerScreen):
    """A card's labels: Enter puts the highlighted label on the card or takes it off, and the picker stays open
    so several can be changed; typing a name that doesn't exist offers to create it. ctrl+r opens a menu for the
    highlighted label: rename it, change its colour, or delete it from the board."""

    HINT = "enter: on/off · a new name creates it · {popup.edit}: edit the label · {picker.close}: done"

    BINDINGS = [Binding("ctrl+r", "row_menu", "Edit", show=False, id="popup.edit")]

    def __init__(self, card_id: str) -> None:
        self.card_id = card_id
        super().__init__("Labels", self.label_choices)

    @property
    def card(self):
        return self.app.store.find_card(self.card_id)

    async def label_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        card = self.card
        on = {label.id for label in card.labels}
        self.query_one(".title", Label).update(Text.assemble("Labels for “", visual(with_emoji(card.name)), "”"))
        return [
            Choice(with_emoji(label.name) or label.color or "?", label, "✓" if label.id in on else "",
                   Text("█ ", style=label.rich_colour), search=label.name)
            for label in await self.app.store.labels(card.board_id)
        ]

    def extras(self, query: str) -> list[Choice]:
        name = query.strip()
        if not name or any(name.lower() in (c.label.lower(), c.value.name.lower()) for c in self.choices):
            return []
        return [Choice(f"create “{name}”", ("create", name), marker=Text("+ ", style="bold green"))]

    def choose(self, choice: Choice) -> None:
        self.apply(choice.value)

    @work(exclusive=True, group="labels")
    async def apply(self, value) -> None:
        store, card = self.app.store, self.card
        try:
            if isinstance(value, tuple):  # ("create", name)
                await store.create_label(card, value[1])
                self.query_one(Input).value = ""
            else:
                await store.toggle_label(card, value)
        except BackendError as exc:
            self.notify(str(exc), severity="error")
        highlighted = self.query_one(OptionList).highlighted
        self.choices = await self.label_choices()
        self.refilter()
        if highlighted is not None and not isinstance(value, tuple):
            self.query_one(OptionList).highlighted = min(highlighted, len(self.shown) - 1)

    def highlighted_label(self) -> TrelloLabel | None:
        highlighted = self.query_one(OptionList).highlighted
        if highlighted is None or highlighted >= len(self.shown):
            return None
        value = self.shown[highlighted].value
        return None if isinstance(value, tuple) else value  # the "create" row isn't a label

    @work(group="row_menu")
    async def action_row_menu(self) -> None:
        if not (label := self.highlighted_label()):
            return
        shown = label.name or label.color or "?"
        verb = await self.app.push_screen_wait(PickerScreen(f"Label “{shown}”", [
            Choice("Rename…", "rename"), Choice("Colour…", "colour"),
            Choice("Delete from the board (asks first)", "delete")]))
        store, board_id = self.app.store, self.card.board_id
        try:
            if verb == "rename":
                name = await self.app.push_screen_wait(TextPromptScreen(f"Rename the label “{shown}”", text=label.name))
                name = " ".join((name or "").split())
                if name and name != label.name:
                    await store.edit_label(board_id, label, name=name)
            elif verb == "colour":
                colours = [Choice(name, name, "current" if name == label.color else "",
                                  Text("█ ", style=LABEL_COLOURS.get(name, "grey50"))) for name in LABEL_COLOUR_NAMES]
                colours.append(Choice("No colour", "none", "current" if not label.color else "",
                                      Text("█ ", style="grey50")))
                colour = await self.app.push_screen_wait(PickerScreen(f"Colour of “{shown}”", colours))
                if colour is not None and (colour if colour != "none" else None) != label.color:
                    await store.edit_label(board_id, label, color=None if colour == "none" else colour)
            elif verb == "delete":
                message = "It comes off every card on the board."
                if await self.app.push_screen_wait(ConfirmScreen(f"Delete the label “{shown}”?", message, "delete")):
                    await store.delete_label(board_id, label)
                    self.notify(f"Deleted the label “{shown}”", markup=False)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        self.choices = await self.label_choices()
        self.refilter()


class BoardPickerScreen(PickerScreen[str]):
    """The boards: Enter dismisses with the highlighted one's id, for the caller to open; typing a name no board has
    offers to make one (and dismisses with its id). The picker stays open for ctrl+s, which stars or unstars the
    highlighted board, and alt+c, which closes it after asking."""

    HINT = "enter: open · a new name makes a board · {boards.star}: star · {boards.close}: close"

    BINDINGS = [
        Binding("ctrl+s", "star", "Star", show=False, id="boards.star"),
        # priority, as alt+p is in `LinkPickerScreen`: the terminal's ESC then c would be typed into the filter box.
        Binding("alt+c", "close_board", "Close board", show=False, priority=True, id="boards.close"),
    ]

    def __init__(self) -> None:
        self.boards: dict[str, Board] = {}
        self.making = ""  # the name of the board being made: another Enter must not make a second
        self.starring = asyncio.Lock()  # star toggles go one at a time, each from the state the one before left
        super().__init__("Open board", self.board_choices)

    async def board_choices(self) -> list[Choice]:
        store = self.app.store
        unread = store.unread_by_board()
        boards = await store.boards()
        self.boards = {board.id: board for board in boards}
        return [Choice(with_emoji(board.name), board.id,
                       " ".join(mark for mark, on in (("★", board.starred), ("👀", board.subscribed)) if on),
                       Text.assemble(unread_badge(unread[board.id]), " ") if unread[board.id] else None,
                       search=board.name)
                for board in boards]

    def extras(self, query: str) -> list[Choice]:
        name = " ".join(query.split())
        if not name or any(name.lower() == board.name.lower() for board in self.boards.values()):
            return []
        return [Choice(f"new board “{name}”", ("new", name), marker=Text("+ ", style="bold green"))]

    def choose(self, choice: Choice) -> None:
        if isinstance(choice.value, tuple):  # ("new", name)
            if self.making:
                self.notify(f"Still making “{with_emoji(self.making)}”…", markup=False)
            else:
                self.making = choice.value[1]
                self.make_board(choice.value[1])
        else:
            self.dismiss(choice.value)

    def highlighted_board(self) -> Board | None:
        highlighted = self.query_one(OptionList).highlighted
        if highlighted is None or highlighted >= len(self.shown):
            return None
        return self.boards.get(self.shown[highlighted].value)  # None for the "new board" row

    @work(group="make_board")
    async def make_board(self, name: str) -> None:
        try:
            board = await self.app.store.create_board(name)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        finally:
            self.making = ""
        self.notify(f"Made board “{with_emoji(board.name)}”", markup=False)
        self.dismiss(board.id)

    async def reload(self, keep: str | None) -> None:
        """Redraw the rows after a change, with the highlight on board `keep` if it is still there."""
        highlighted = self.query_one(OptionList).highlighted or 0
        self.choices = await self.board_choices()
        self.refilter()
        options = self.query_one(OptionList)
        row = next((n for n, choice in enumerate(self.shown) if choice.value == keep), None)
        if row is None and self.shown:
            row = min(highlighted, len(self.shown) - 1)
        options.highlighted = row

    @work(group="boards")
    async def action_star(self) -> None:
        board = self.highlighted_board()
        if not board:
            return
        async with self.starring:
            board = self.boards.get(board.id, board)  # as the toggle before left it
            try:
                updated = await self.app.store.toggle_star(board)
            except BackendError as exc:
                self.notify(str(exc), severity="error", markup=False)
                return
            self.notify(f"Starred “{with_emoji(board.name)}”" if updated.starred
                        else f"Unstarred “{with_emoji(board.name)}”", markup=False)
            await self.reload(board.id)

    @work(group="boards")
    async def action_close_board(self) -> None:
        board = self.highlighted_board()
        if not board:
            return
        store = self.app.store
        message = "It leaves your boards and My work. It can be reopened on trello.com."
        default = getattr(getattr(self.app, "settings", None), "default_board", None)
        if default and default in (board.id, links.short_link(board.url, store.link_hosts)):
            message += " It is your default_board: the next start-up can't open it."
        name = with_emoji(board.name)
        if not await self.app.push_screen_wait(ConfirmScreen(f"Close board “{name}”?", message, "close")):
            return
        try:
            await store.close_board(board)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Closed “{name}”", markup=False)
        await self.reload(None)


class MemberPickerScreen(PickerScreen):
    """A card's members: Enter puts the highlighted board member on the card or takes them off, and the picker stays
    open so several can be changed. You come first."""

    HINT = "enter: on/off · {picker.close}: done"

    def __init__(self, card_id: str) -> None:
        self.card_id = card_id
        super().__init__("Members", self.member_choices)

    @property
    def card(self):
        return self.app.store.find_card(self.card_id)

    async def member_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        store, card = self.app.store, self.card
        me = await store.me()
        members = await store.members(card.board_id)
        self.query_one(".title", Label).update(Text.assemble("Members of “", visual(with_emoji(card.name)), "”"))
        ordered = sorted(members, key=lambda m: (m.id != me.id, (m.full_name or m.username).lower()))
        return [
            Choice(member.full_name or member.username, member,
                   " ".join(part for part in ("✓" if member.id in card.member_ids else "",
                                              "you" if member.id == me.id else "") if part),
                   visual(Text(f"{member.initials} ", style="cyan")), search=member.username)
            for member in ordered
        ]

    def choose(self, choice: Choice) -> None:
        self.apply(choice.value)

    @work(group="members")  # not exclusive: a second Enter queues behind the first in the store, never cancels it
    async def apply(self, member: Member) -> None:
        store, card = self.app.store, self.card
        if not card:  # an earlier press took the card away
            self.dismiss(None)
            return
        try:
            await store.toggle_member(card, member)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        else:
            if not self.card and member.id == store.me_id:  # you left a card that only my work held
                self.notify(f"You left “{with_emoji(card.name)}”", markup=False)
        if not self.card:  # the card is gone from the store
            self.dismiss(None)
            return
        highlighted = self.query_one(OptionList).highlighted
        self.choices = await self.member_choices()
        self.refilter()
        if highlighted is not None:
            self.query_one(OptionList).highlighted = min(highlighted, len(self.shown) - 1)


class StickerPickerScreen(PickerScreen):
    """A card's stickers and Trello's free ones: Enter on one the card has takes it off, on any other puts it on, and
    the picker stays open so several can be changed."""

    HINT = "enter: put on / take off · {picker.close}: done"

    def __init__(self, card_id: str) -> None:
        self.card_id = card_id
        super().__init__("Stickers", self.sticker_choices)

    async def sticker_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        store = self.app.store
        if card := store.find_card(self.card_id):
            title = Text.assemble("Stickers on “", visual(with_emoji(card.name)), "”")
            self.query_one(".title", Label).update(title)
        extras = await store.card_extras(self.card_id)
        on = [Choice(s.image, ("remove", s), "on the card", Text(f"{sticker_emoji(s.image)} "))
              for s in extras.stickers]
        return on + [Choice(name, ("add", name), "", Text(f"{emoji} ")) for name, emoji in STICKERS]

    def choose(self, choice: Choice) -> None:
        self.apply(choice.value)

    @work(group="stickers")  # not exclusive: a second Enter queues behind the first
    async def apply(self, value: tuple) -> None:
        store = self.app.store
        try:
            if value[0] == "remove":
                await store.remove_sticker(self.card_id, value[1])
            else:
                await store.add_sticker(self.card_id, value[1])
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        highlighted = self.query_one(OptionList).highlighted
        self.choices = await self.sticker_choices()
        self.refilter()
        if highlighted is not None and self.shown:
            self.query_one(OptionList).highlighted = min(highlighted, len(self.shown) - 1)


class HistoryScreen(PickerScreen):
    """A card's or a board's latest actions, newest first, each as a sentence with when it happened; typing filters.
    On a board's history, Enter on a row about a card that is loaded opens the card."""

    def __init__(self, name: str, load: Callable[[], Awaitable[list[Action]]], *, on_card: bool) -> None:
        self.subject = name
        self.fetch = load
        self.on_card = on_card
        self.HINT = "" if on_card else "enter: open the card · {picker.close}: close"
        super().__init__(f"History of “{with_emoji(name)}”", self.history_choices)

    async def history_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        actions = await self.fetch()
        self.query_one(".title", Label).update(Text.assemble(
            "History of “", visual(with_emoji(self.subject)), f"”: the last {ACTIONS_LIMIT}"))
        now = datetime.now(UTC)
        return [Choice(render.action_summary(a, self.on_card), a,
                       f"{when.stamp(a.date, now)} · {when.relative(a.date, now)}" if a.date else "")
                for a in actions]

    def choose(self, choice: Choice) -> None:
        if self.on_card:
            return
        if not choice.value.card_id:
            self.notify("That one isn't about a card")
            return
        if not self.app.store.find_card(choice.value.card_id):
            self.notify("That card isn't on a loaded board")
            return
        self.dismiss(None)
        self.app.open_card(choice.value.card_id)


class ArchivedCardsScreen(PickerScreen):
    """A board's archived cards, most recently active first: Enter restores the highlighted one, and the picker stays
    open so several can be restored. With none, it says so and closes."""

    HINT = "enter: restore · {picker.close}: done"

    def __init__(self, board_id: str, board_name: str) -> None:
        self.board_id = board_id
        self.board_name = board_name
        super().__init__("Archived cards", self.archived_choices)

    def list_name(self, card: Card) -> str:
        snapshot = self.app.store.snapshot
        if snapshot and snapshot.board.id == self.board_id and any(lst.id == card.list_id for lst in snapshot.lists):
            return snapshot.list_named(card.list_id)
        return ""

    async def archived_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        cards = await self.app.store.archived_cards(self.board_id)
        if not cards:
            self.notify(f"No archived cards on “{self.board_name}”", markup=False)
            self.dismiss(None)
            return []
        self.query_one(".title", Label).update(Text.assemble("Archived cards on “", visual(with_emoji(self.board_name)),
                                                             "”"))
        return [Choice(with_emoji(card.name), card,
                       " · ".join(part for part in (with_emoji(self.list_name(card)) or "list archived",
                                                    ago(card.last_activity)) if part))
                for card in cards]

    def choose(self, choice: Choice) -> None:
        self.restore(choice.value)

    @work(group="restore")  # not exclusive: a second Enter restores a second card
    async def restore(self, card: Card) -> None:
        store = self.app.store
        try:
            restored = await store.restore_card(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        name = with_emoji(card.name)
        if list_name := self.list_name(restored):
            self.notify(f"Restored “{name}” to {with_emoji(list_name)}", markup=False)
        else:
            self.notify(f"Restored “{name}”; its list is archived, so the board doesn't show it", markup=False)
        options = self.query_one(OptionList)
        highlighted = options.highlighted
        self.choices = [c for c in self.choices if c.value.id != card.id]
        self.refilter()
        if highlighted is not None and self.shown:
            options.highlighted = min(highlighted, len(self.shown) - 1)


class ChecklistPickerScreen(PickerScreen):
    """A card's checklist items: Enter ticks the highlighted one or unticks it, and the picker stays open so several
    can be done; typing text that matches no item offers to add it to a checklist, or to start a new checklist.
    ctrl+r opens a menu for the highlighted row: rename, due date, assignee, move or delete the item, and rename, move
    or delete its checklist. A checklist with no items has a row of its own, so that it can be renamed or deleted."""

    HINT = "enter: tick/untick · new text adds an item · {popup.edit}: edit the row · {picker.close}: done"

    BINDINGS = [Binding("ctrl+r", "row_menu", "Edit", show=False, id="popup.edit")]

    DUE_HINT = "today, tomorrow, fri, +3, +2w, 3 dec, 2026-12-03; add 17:00 or 5pm for a time"

    def __init__(self, card_id: str) -> None:
        self.card_id = card_id
        self.checklists: list[Checklist] = []
        self.members: dict[str, Member] = {}
        super().__init__("Checklist", self.item_choices)

    async def item_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        store = self.app.store
        if card := store.find_card(self.card_id):
            self.query_one(".title", Label).update(Text.assemble("Checklist for “", visual(with_emoji(card.name)), "”"))
            try:
                self.members = {m.id: m for m in await store.members(card.board_id)}
            except BackendError:
                self.members = {}  # the rows go without initials
        self.checklists = await store.checklists(self.card_id)
        several = len(self.checklists) > 1
        now = datetime.now(UTC)
        choices = []
        for checklist in self.checklists:
            if not checklist.items:
                choices.append(Choice(f"{checklist.name} (no items)", ("checklist", checklist), "",
                                      Text("▸ ", style="dim"), search=checklist.name))
            for item in checklist.items:
                text = markdown.inline(item.name)
                hint = " ".join(part for part in (with_emoji(checklist.name) if several else "",
                                                  self.item_hint(item, now)) if part)
                choices.append(Choice(text.plain, ("toggle", item), hint,
                                      Text("☑ ", style="green") if item.checked else Text("☐ ", style="dim"), text,
                                      search=item.name))
        return choices

    def item_hint(self, item, now: datetime) -> str:
        """Who an item is assigned to (initials) and when it is due, as the card's badges say."""
        member = self.members.get(item.member_id)
        due = render.due_badge(item.due, item.checked, now).plain
        return " ".join(part for part in (member.initials if member else "", due) if part)

    def extras(self, query: str) -> list[Choice]:
        name = query.strip()
        if not name or any(name.lower() in (c.label.lower(), c.value[1].name.lower()) for c in self.choices):
            return []
        plus = Text("+ ", style="bold green")
        return [Choice(f"add “{name}” to {with_emoji(checklist.name)}", ("add", checklist.id, name), marker=plus)
                for checklist in self.checklists] + [Choice(f"new checklist “{name}”", ("new", name), marker=plus)]

    def choose(self, choice: Choice) -> None:
        if choice.value[0] != "checklist":  # an empty checklist's row has nothing to tick
            self.apply(choice.value)

    @work(exclusive=True, group="checklist")
    async def apply(self, value: tuple) -> None:
        store = self.app.store
        try:
            if value[0] == "toggle":
                await store.toggle_check_item(self.card_id, value[1])
            elif value[0] == "add":
                await store.add_check_item(self.card_id, value[1], value[2])
                self.query_one(Input).value = ""
            else:
                await store.create_checklist(self.card_id, value[1])
                self.query_one(Input).value = ""
        except BackendError as exc:
            self.notify(str(exc), severity="error")
        highlighted = self.query_one(OptionList).highlighted
        self.choices = await self.item_choices()
        self.refilter()
        if highlighted is not None and value[0] == "toggle" and self.shown:
            self.query_one(OptionList).highlighted = min(highlighted, len(self.shown) - 1)

    # -- the row menu ---------------------------------------------------------------------------------------------

    def current_row(self) -> tuple | None:
        """("toggle", item) or ("checklist", checklist) for the highlighted row; None on one that is neither."""
        highlighted = self.query_one(OptionList).highlighted
        if highlighted is None or highlighted >= len(self.shown):
            return None
        value = self.shown[highlighted].value
        return value if value[0] in ("toggle", "checklist") else None

    def checklist_of(self, item_id: str) -> Checklist | None:
        return next((c for c in self.checklists if any(i.id == item_id for i in c.items)), None)

    @work(group="row_menu")
    async def action_row_menu(self) -> None:
        if not (row := self.current_row()):
            return
        if row[0] == "toggle":
            item = row[1]
            checklist = self.checklist_of(item.id)
            choices = [Choice("Rename…", "rename"), Choice("Due date…", "due")]
            if item.due:
                choices.append(Choice("Clear the due date", "clear_due"))
            choices += [Choice("Assign…", "assign"), Choice("Move up", "up"), Choice("Move down", "down"),
                        Choice("Move to the top", "top"), Choice("Move to the bottom", "bottom"),
                        Choice("Delete (asks first)", "delete")]
            title = f"Item “{item.name}”"
        else:
            item, checklist = None, row[1]
            choices, title = [], f"Checklist “{row[1].name}”"
        if checklist:
            choices += [Choice("Rename the checklist…", "list_rename")]
            if len(self.checklists) > 1:
                choices += [Choice("Move the checklist up", "list_up"), Choice("Move the checklist down", "list_down")]
            choices.append(Choice("Delete the checklist (asks first)", "list_delete"))
        verb = await self.app.push_screen_wait(PickerScreen(title, choices))
        if verb is None or not checklist:
            return
        try:
            await self.run_verb(verb, item, checklist)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        await self.reload(item.id if item and verb != "delete" else None)

    async def reload(self, keep_item: str | None) -> None:
        options = self.query_one(OptionList)
        highlighted = options.highlighted or 0
        self.choices = await self.item_choices()
        self.refilter()
        row = next((n for n, c in enumerate(self.shown) if c.value[0] == "toggle" and c.value[1].id == keep_item), None)
        if row is None and self.shown:
            row = min(highlighted, len(self.shown) - 1)
        options.highlighted = row

    async def ask_name(self, title: str, current: str) -> str | None:
        name = await self.app.push_screen_wait(TextPromptScreen(title, text=current))
        name = " ".join((name or "").split())  # these names are one line
        return name if name and name != current else None

    async def run_verb(self, verb: str, item, checklist: Checklist) -> None:
        store, card_id = self.app.store, self.card_id
        if item is not None:
            item = next((i for i in checklist.items if i.id == item.id), item)  # as it is now
        if verb == "rename":
            if name := await self.ask_name(f"Rename the item “{item.name}”", item.name):
                await store.rename_check_item(card_id, item, name)
        elif verb == "due":
            await self.ask_due(item)
        elif verb == "clear_due":
            await store.set_check_item_due(card_id, item, None)
            self.notify("Due date cleared")
        elif verb == "assign":
            await self.ask_member(item)
        elif verb in ("up", "down", "top", "bottom"):
            if await store.move_check_item(card_id, item, verb) is None:
                self.notify(f"Already at the {'top' if verb in ('up', 'top') else 'bottom'}")
        elif verb == "delete":
            message = "It can't be brought back."
            if await self.app.push_screen_wait(ConfirmScreen(f"Delete the item “{item.name}”?", message, "delete")):
                await store.delete_check_item(card_id, item)
        elif verb == "list_rename":
            if name := await self.ask_name(f"Rename the checklist “{checklist.name}”", checklist.name):
                await store.rename_checklist(card_id, checklist, name)
        elif verb in ("list_up", "list_down"):
            if await store.move_checklist(card_id, checklist, verb.removeprefix("list_")) is None:
                self.notify(f"Already the {'first' if verb == 'list_up' else 'last'} checklist")
        elif verb == "list_delete":
            count = len(checklist.items)
            message = f"Its {count} item{'s' if count != 1 else ''} go with it." if count else "It has no items."
            if await self.app.push_screen_wait(ConfirmScreen(f"Delete the checklist “{checklist.name}”?", message,
                                                             "delete")):
                await store.delete_checklist(card_id, checklist)

    async def ask_due(self, item) -> None:
        text = await self.app.push_screen_wait(TextPromptScreen(
            f"Due date of “{item.name}”", text=when.editable(item.due) if item.due else "", hint=self.DUE_HINT))
        if text is None:
            return
        try:
            moment = when.parse_when(text, datetime.now().astimezone())
        except ValueError:
            self.notify(f"Couldn't read “{text}” as a date: try fri, 3 dec or 2026-12-03", severity="warning",
                        markup=False)
            return
        await self.app.store.set_check_item_due(self.card_id, item, moment)
        self.notify(f"Due {moment:%a %d %b %H:%M}")

    async def ask_member(self, item) -> None:
        members = sorted(self.members.values(), key=lambda m: (m.full_name or m.username).lower())
        choices = [Choice(m.full_name or m.username, m.id, "✓" if m.id == item.member_id else "",
                          Text(f"{m.initials} ", style="cyan"), search=m.username) for m in members]
        if item.member_id:
            choices.append(Choice("Nobody", ""))
        member_id = await self.app.push_screen_wait(PickerScreen(f"Assign “{item.name}” to…", choices))
        if member_id is None or member_id == item.member_id:
            return
        await self.app.store.set_check_item_member(self.card_id, item, member_id or None)


class AttachmentPickerScreen(PickerScreen):
    """A card's attachments. Enter opens the highlighted one in the web browser: a link, or an upload, which
    trello.com serves to the logged-in browser. ctrl+s saves an upload to a file (asking where, and before replacing
    one); if Trello refuses the app's login the file, it says to open it in the browser instead, and goes on saying
    so for the session without asking again. ctrl+r opens a menu for the highlighted one: rename, delete, save.
    ctrl+y copies the link. "attach a file" browses for one to upload; typing or pasting a URL offers to attach it as
    a link."""

    HINT = ("enter: open in the browser · {attachments.save}: save the file · {popup.edit}: edit · "
            "{popup.copy_link}: copy link · paste a URL to attach it")
    SAVE_IN_BROWSER = ("Trello doesn't let apps save uploaded files with the OAuth login (tui-trello login). "
                       "Press enter to open it in your web browser and save it from there.")

    BINDINGS = [
        Binding("ctrl+s", "save", "Save", show=False, id="attachments.save"),
        Binding("ctrl+r", "row_menu", "Edit", show=False, id="popup.edit"),
        Binding("ctrl+y", "copy_link", "Copy link", show=False, id="popup.copy_link"),
    ]

    last_dir: Path | None = None  # the folder of the last save this session

    def __init__(self, card_id: str, target: str = "") -> None:
        """`target` is the id of the attachment to start on."""
        self.card_id = card_id
        self.target_id = target
        super().__init__("Attachments", self.attachment_choices)

    def refilter(self) -> None:
        super().refilter()
        if self.target_id and self.loaded:  # the first fill only; typed text has the highlight, not the target
            index = next((i for i, c in enumerate(self.shown)
                          if isinstance(c.value, Attachment) and c.value.id == self.target_id), None)
            if index is not None and not self.query_text:
                self.query_one(OptionList).highlighted = index
            self.target_id = ""

    async def attachment_choices(self) -> list[Choice]:
        from tui_trello.ui.bidi import visual

        store = self.app.store
        if card := store.find_card(self.card_id):
            title = Text.assemble("Attachments on “", visual(with_emoji(card.name)), "”")
            self.query_one(".title", Label).update(title)
        return [Choice(with_emoji(a.name), a, attachment_hint(a), attachment_marker(a), search=a.name)
                for a in await store.attachments(self.card_id)]

    def extras(self, query: str) -> list[Choice]:
        plus = Text("+ ", style="bold green")
        url = query.strip()
        link = [Choice(f"attach the link {url}", ("link", url), marker=plus)] if re.match(r"https?://\S+$", url) else []
        return link + [Choice("attach a file…", ("file",), marker=plus)]

    def highlighted(self) -> Attachment | None:
        highlighted = self.query_one(OptionList).highlighted
        if highlighted is None or highlighted >= len(self.shown):
            return None
        value = self.shown[highlighted].value
        return value if isinstance(value, Attachment) else None

    def choose(self, choice: Choice) -> None:
        if isinstance(choice.value, Attachment):
            webbrowser.open(choice.value.url)
            self.dismiss(None)
        else:
            self.add(choice.value)

    @work(group="attachments")
    async def add(self, value: tuple[str, ...]) -> None:
        store = self.app.store
        try:
            if value[0] == "link":
                attachment = await store.attach_link(self.card_id, value[1])
            elif path := await self.app.push_screen_wait(FilePickerScreen()):
                attachment = await store.attach_file(self.card_id, path)
            else:
                return
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"Attached {attachment.name}")
        self.query_one(Input).value = ""
        self.choices = await self.attachment_choices()
        self.refilter()

    @work(group="save_file")
    async def action_save(self) -> None:
        if attachment := self.highlighted():
            await self.save_file(attachment)

    def say_save_in_browser(self, attachment: Attachment) -> None:
        self.notify(self.SAVE_IN_BROWSER, title=f"Can't save {attachment.name}", severity="warning", timeout=10)

    async def save_file(self, attachment: Attachment) -> None:
        """Ask where to save the upload, and save it there."""
        store = self.app.store
        if not attachment.is_upload:
            self.notify("That's a link, not a file: enter opens it")
            return
        if store.downloads_refused:  # Trello said no earlier this session: don't ask again
            self.say_save_in_browser(attachment)
            return
        file_name = attachment.file_name or attachment.name
        text = await self.app.push_screen_wait(TextPromptScreen(
            f"Save {attachment.name} as", text=shown_path(default_download_path(file_name))))
        if text is None:
            return
        dest = Path(text).expanduser()
        dest = dest if dest.is_absolute() else Path.cwd() / dest
        if dest.is_dir():  # a folder: the file goes in it, under its own name
            dest = dest / Path(file_name).name
        if not dest.parent.is_dir():
            self.notify(f"No folder {shown_path(dest.parent)}", severity="error", markup=False)
            return
        if dest.exists() and not await self.app.push_screen_wait(
                ConfirmScreen(f"Replace {dest.name}?", f"{shown_path(dest)} exists already.", "replace")):
            return
        try:
            await store.download_attachment(self.card_id, attachment, dest)
        except DownloadRefused:
            self.say_save_in_browser(attachment)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        else:
            AttachmentPickerScreen.last_dir = dest.parent
            self.notify(f"Saved to {shown_path(dest)}", markup=False)

    @work(group="row_menu")
    async def action_row_menu(self) -> None:
        if not (attachment := self.highlighted()):
            return
        choices = [Choice("Rename…", "rename"), Choice("Delete (asks first)", "delete")]
        if attachment.is_upload:
            choices.append(Choice("Save to a file…", "save"))
        verb = await self.app.push_screen_wait(PickerScreen(f"Attachment “{attachment.name}”", choices))
        store = self.app.store
        try:
            if verb == "rename":
                name = await self.app.push_screen_wait(TextPromptScreen(f"Rename “{attachment.name}”",
                                                                        text=attachment.name))
                name = " ".join((name or "").split())
                if name and name != attachment.name:
                    await store.rename_attachment(self.card_id, attachment, name)
            elif verb == "delete":
                if await self.app.push_screen_wait(ConfirmScreen(
                        f"Delete “{attachment.name}”?", "It is removed from the card on Trello.", "delete")):
                    await store.delete_attachment(self.card_id, attachment)
                    self.notify(f"Deleted {attachment.name}", markup=False)
            elif verb == "save":
                await self.save_file(attachment)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        self.choices = await self.attachment_choices()
        self.refilter()

    def action_copy_link(self) -> None:
        if attachment := self.highlighted():
            clipboard.copy(attachment.url, self.app.copy_to_clipboard)
            self.notify(attachment.url, title="Copied the link")


class LinkPickerScreen(PickerScreen[str]):
    """The links in a card's text. Enter dismisses with the highlighted link's URL, for the caller to follow;
    ctrl+o opens it in the web browser whatever it is, ctrl+y copies it, alt+p previews a card, comment or
    attachment link in a popup (any other link is followed, as on enter)."""

    HINT = ("enter: follow · {popup.preview}: preview · {popup.open_in_browser}: open in the browser · "
            "{popup.copy_link}: copy link")

    BINDINGS = [
        # priority: a terminal sends alt+p as ESC then p, which reaches the filter box as a printable `p` that it
        # would type instead of letting the screen's binding see it.
        Binding("alt+p", "preview", "Preview", show=False, priority=True, id="popup.preview"),
        Binding("ctrl+o", "open_in_browser", "Open in the browser", show=False, id="popup.open_in_browser"),
        Binding("ctrl+y", "copy_link", "Copy link", show=False, id="popup.copy_link"),
    ]

    def __init__(self, card: Card, choices: list[Choice[str]]) -> None:
        self.card = card
        super().__init__(f"Links on “{with_emoji(card.name)}”", choices)

    def on_mount(self) -> None:
        from tui_trello.ui.bidi import visual

        self.query_one(".title", Label).update(Text.assemble("Links on “", visual(with_emoji(self.card.name)), "”"))

    def highlighted(self) -> str | None:
        highlighted = self.query_one(OptionList).highlighted
        return self.shown[highlighted].value if highlighted is not None and highlighted < len(self.shown) else None

    @work
    async def action_preview(self) -> None:
        """Preview the highlighted link on top of this list. Esc there comes back here as it was; enter follows the
        link, ctrl+o opens it in the browser (this list closes either way). A link with no preview is followed."""
        # Imported here: preview imports follow, which imports this module.
        from tui_trello.ui.screens.preview import previewable

        highlighted = self.query_one(OptionList).highlighted
        if highlighted is None or highlighted >= len(self.shown):
            return
        choice = self.shown[highlighted]
        if not previewable(choice.value, self.app.store.link_hosts):
            self.dismiss(choice.value)
        elif (result := await self.app.preview_link(choice.value, choice.hint)) is not None:
            self.dismiss(result or None)  # "" if it went to the web browser

    def action_open_in_browser(self) -> None:
        from tui_trello.ui import follow

        if url := self.highlighted():
            follow.open_in_browser(self.app, url)
            self.dismiss(None)

    def action_copy_link(self) -> None:
        if url := self.highlighted():
            clipboard.copy(url, self.app.copy_to_clipboard)
            self.notify(url, title="Copied the link", markup=False)


def shown_path(path: Path) -> str:
    """The path as the user would write it: `~` for their home folder."""
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text == home or text.startswith(home + "/") else text


def default_download_path(file_name: str) -> Path:
    """Where to offer to save a file: in the folder of the last save this session, else `~/Downloads` if there is
    one, else the working directory."""
    downloads = Path.home() / "Downloads"
    folder = AttachmentPickerScreen.last_dir or (downloads if downloads.is_dir() else Path.cwd())
    return folder / (Path(file_name).name or "download")


def attachment_marker(attachment: Attachment) -> Text:
    return Text("📎 " if attachment.is_upload else "🔗 ")


def attachment_hint(attachment: Attachment) -> str:
    """An upload's size and date; a link's site."""
    if not attachment.is_upload:
        return re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", attachment.url)
    added = when.stamp(attachment.date, datetime.now(UTC)) if attachment.date else ""
    return " · ".join(part for part in (human_size(attachment.size) if attachment.size else "", added) if part)


class FilePickerScreen(PickerScreen):
    """Browse for a file to attach. Enter goes into a folder or picks a file; typing filters the folder, and typing a
    path (~ works) offers to pick that file or go to that folder. Hidden files are left out unless typed. Starts
    where the last file was picked, this session, else in the working directory."""

    HINT = "enter: open folder / pick file · type a path to go there · {picker.close}: cancel"

    last_dir: Path | None = None

    def __init__(self, title: str = "Attach which file?", start: Path | None = None) -> None:
        self.base_title = title
        self.cwd = (start or FilePickerScreen.last_dir or Path.cwd()).resolve()
        super().__init__(self.heading(), self.listing())

    def heading(self) -> str:
        home = str(Path.home())
        where = str(self.cwd)
        return f"{self.base_title}  {'~' + where[len(home):] if where.startswith(home) else where}"

    def listing(self) -> list[Choice[Path]]:
        folder = Text("▸ ", style="bold blue")
        choices = [Choice("../", self.cwd.parent, marker=folder)] if self.cwd.parent != self.cwd else []
        try:
            entries = sorted(self.cwd.iterdir(), key=lambda p: p.name.lower())
        except OSError as exc:
            return [*choices, Choice(f"can't read this folder: {exc.strerror}", self.cwd.parent, marker=folder)]
        files = []
        for path in entries:
            if path.name.startswith("."):
                continue
            try:
                if path.is_dir():
                    choices.append(Choice(f"{path.name}/", path, marker=folder))
                else:
                    files.append(Choice(path.name, path, human_size(path.stat().st_size), Text("  ")))
            except OSError:
                continue  # a broken link, or no permission to look
        return choices + files

    def extras(self, query: str) -> list[Choice]:
        typed = query.strip()
        if not typed or not ("/" in typed or typed.startswith("~")):
            return []
        path = Path(typed).expanduser()
        path = path if path.is_absolute() else self.cwd / path
        if path.is_file():
            return [Choice(f"pick {path}", path, marker=Text("+ ", style="bold green"))]
        if path.is_dir():
            return [Choice(f"go to {path}/", path, marker=Text("▸ ", style="bold blue"))]
        return []

    def choose(self, choice: Choice) -> None:
        path: Path = choice.value
        if path.is_dir():
            self.cwd = path.resolve()
            self.query_one(".title", Label).update(self.heading())
            self.choices = self.listing()
            self.query_one(Input).value = ""
            self.refilter()
        else:
            FilePickerScreen.last_dir = path.parent
            self.dismiss(path)
