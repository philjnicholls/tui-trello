"""Miller-column browser: lists │ cards │ preview. `l` goes into a column, `h` backs out."""

from __future__ import annotations

import webbrowser

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Footer, Input, OptionList, Static
from textual.widgets.option_list import Option

from tui_trello.emoji import with_emoji
from tui_trello.models import Card, CardList
from tui_trello.ui import keymap, render
from tui_trello.ui.bidi import visual
from tui_trello.ui.screens.base import FILTER_HELP, BoardScreen, TopBar, index_of
from tui_trello.ui.widgets.bell import Bell
from tui_trello.ui.widgets.card_view import CardView
from tui_trello.ui.widgets.news_badge import NewsBadge
from tui_trello.ui.widgets.spinner import Spinner


class BrowserScreen(BoardScreen):
    HELP_PLACE = "browser"  # which keys `?` shows
    AUTO_FOCUS = "#lists"

    DEFAULT_CSS = """
    BrowserScreen OptionList, BrowserScreen OptionList:focus {
        height: 1fr; border: none; padding: 0 1; margin-right: 1; background: $surface;
    }
    BrowserScreen OptionList:focus { background: $boost; }
    BrowserScreen OptionList > .option-list--option-highlighted { background: $panel-lighten-1; }
    BrowserScreen OptionList:focus > .option-list--option-highlighted { background: $accent 40%; }
    BrowserScreen #lists { width: 24; }
    BrowserScreen #cards { width: 1fr; }
    BrowserScreen #preview { width: 1fr; background: $surface; scrollbar-size-vertical: 1; }
    """

    BINDINGS = [
        Binding("l,right", "drill", "In", show=False, id="browser.in"),
        Binding("h,left", "back_out", "Out", show=False, id="browser.out"),
    ]

    FOCUS_WIDGETS = (OptionList, CardView)

    def __init__(self) -> None:
        super().__init__()
        self.list_id: str | None = None
        self.cards: list[Card] = []
        self.drafted: set[str] = set()  # the lists marked as having unsent new cards

    def compose(self) -> ComposeResult:
        with TopBar():
            yield Static(id="crumbs")
            yield Bell()
            yield NewsBadge()
            yield Spinner()
        yield Input(id="filter", placeholder=keymap.of(self.app).fill(FILTER_HELP))
        with Horizontal(id="body"):
            yield OptionList(id="lists")
            yield OptionList(id="cards")
            yield CardView(id="preview")
        yield Footer()

    def on_mount(self) -> None:
        self.app.store.drafts_changed.subscribe(self, lambda _: self.on_drafts_changed())

    def on_drafts_changed(self) -> None:
        if self.app.store.lists_with_card_drafts() != self.drafted:
            self.redraw()

    # -- drawing --------------------------------------------------------------------------------------------------

    def redraw(self) -> None:
        if not (snapshot := self.snapshot):
            self.show_no_board()
            return
        lists = self.query_one("#lists", OptionList)
        unread = self.app.store.unread_by_card()
        self.drafted = self.app.store.lists_with_card_drafts()
        lists.set_options(
            Option(Text.assemble(visual(with_emoji(lst.name)), " 👀" if lst.subscribed else "",
                                 (f"  {self.count(lst.id)}", "dim"),
                                 (" ✐" if lst.id in self.drafted else "", "yellow"), "  ",  # an unsent new card
                                 render.unread_badge(sum(unread[c.id] for c in self.matching(lst.id)))), id=lst.id)
            for lst in snapshot.lists
        )
        ids = [lst.id for lst in snapshot.lists]
        if ids:
            lists.highlighted = ids.index(self.list_id) if self.list_id in ids else 0
        self.show_list()

    def show_no_board(self) -> None:
        """Nothing is open (the open board was closed): empty both columns and the preview, and say so."""
        self.query_one("#lists", OptionList).clear_options()
        self.query_one("#cards", OptionList).clear_options()
        self.cards = []
        self.list_id = None
        self.query_one("#crumbs", Static).update(self.no_board_text())
        self.query_one(CardView).show(None, None)

    def count(self, list_id: str) -> int:
        return len(self.matching(list_id))

    def matching(self, list_id: str) -> list[Card]:
        """The list's cards that the filter lets through."""
        snapshot, query = self.snapshot, self.card_query
        return [card for card in snapshot.cards_in(list_id) if query.matches(card, snapshot)] if snapshot else []

    def show_list(self) -> None:
        if not (snapshot := self.snapshot):
            return
        option = self.query_one("#lists", OptionList).highlighted_option
        # The cursor keeps its row only when a card leaves the list, not when the filter changes or the list does.
        same_list = bool(option) and option.id == self.list_id and self.query_text == self._shown_query
        self._shown_query = self.query_text
        self.list_id = option.id if option else None
        previous = self.current_card()
        cards = self.query_one("#cards", OptionList)
        row = cards.highlighted or 0
        self.cards = self.matching(self.list_id) if self.list_id else []
        unread = self.app.store.unread_by_card()
        cards.set_options(Option(render.card_block(card, snapshot, unread=unread[card.id]), id=card.id)
                          for card in self.cards)
        if self.cards:
            ids = [c.id for c in self.cards]
            if previous and previous.id in ids:
                cards.highlighted = ids.index(previous.id)
            else:  # in the same list, the card is gone (archived, moved): the cursor stays, on the card that followed
                cards.highlighted = min(row, len(ids) - 1) if previous and same_list else 0
        self.update_crumbs()
        self.query_one(CardView).show(self.current_card(), snapshot)

    def update_crumbs(self) -> None:
        if snapshot := self.snapshot:
            card = self.current_card()
            parts = [with_emoji(snapshot.board.name) + (" 👀" if snapshot.board.subscribed else ""),
                     with_emoji(snapshot.list_named(self.list_id)) if self.list_id else ""]
            if card and self.query_one("#cards", OptionList).has_focus:
                parts.append(with_emoji(card.name))
            crumbs = Text(" › ", style="bold").join(visual(Text(p, style="bold")) for p in parts if p)
            if self.query_text:
                crumbs.append(f"   filter: {self.query_text}", style="yellow")
            self.query_one("#crumbs", Static).update(crumbs)

    # -- events ---------------------------------------------------------------------------------------------------

    @on(OptionList.OptionHighlighted, "#lists")
    def on_list_highlighted(self) -> None:
        self.show_list()

    @on(OptionList.OptionHighlighted, "#cards")
    def on_card_highlighted(self) -> None:
        if self.snapshot:
            self.update_crumbs()
            self.query_one(CardView).show(self.current_card(), self.snapshot)

    @on(OptionList.OptionSelected, "#lists")
    @on(OptionList.OptionSelected, "#cards")
    def on_selected(self) -> None:
        self.action_drill()

    def on_descendant_focus(self) -> None:
        self.update_crumbs()

    # -- actions --------------------------------------------------------------------------------------------------

    def current_card(self) -> Card | None:
        highlighted = self.query_one("#cards", OptionList).highlighted
        return self.cards[highlighted] if highlighted is not None and highlighted < len(self.cards) else None

    def current_list(self) -> CardList | None:
        snapshot = self.snapshot
        return next((lst for lst in snapshot.lists if lst.id == self.list_id), None) if snapshot else None

    def select_list(self, list_id: str) -> None:
        if self.snapshot and (ids := [lst.id for lst in self.snapshot.lists]) and list_id in ids:
            self.list_id = list_id
            self.query_one("#lists", OptionList).highlighted = ids.index(list_id)

    def focus_list(self) -> None:
        self.query_one("#cards" if self.cards else "#lists", OptionList).focus()

    def action_drill(self) -> None:
        if self.query_one("#lists", OptionList).has_focus:
            if self.cards:
                self.query_one("#cards", OptionList).focus()
        elif self.query_one("#cards", OptionList).has_focus:
            self.open_card()

    # On the lists column, y and o mean the board: Trello gives a list no page of its own.
    def action_copy_link(self) -> None:
        if self.query_one("#lists", OptionList).has_focus:
            self.action_copy_board_link()
        else:
            super().action_copy_link()

    def action_open_in_browser(self) -> None:
        if not self.query_one("#lists", OptionList).has_focus:
            super().action_open_in_browser()
        elif self.snapshot and self.snapshot.board.url:
            webbrowser.open(self.snapshot.board.url)

    def action_back_out(self) -> None:
        self.query_one("#lists", OptionList).focus()

    async def new_card_list(self) -> CardList | None:
        return next((lst for lst in self.board_lists() if lst.id == self.list_id), None)

    def select_card(self, card_id: str) -> None:
        if (row := index_of(self.cards, card_id)) is not None:
            cards = self.query_one("#cards", OptionList)
            cards.highlighted = row
            cards.focus()

    def place(self) -> tuple[object, ...]:
        return *super().place(), self.list_id
