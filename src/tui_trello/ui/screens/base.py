"""Behaviour shared by the screens.

- :class:`CardActionsScreen`: verbs on "the current card" (move, comment, description, labels, checklist,
  attachments, members, join or leave, watch, dates, rename, reorder, reply or react to a comment, edit or delete
  your comment, archive or delete the card, copy a link, open in browser). A new card feature (assign, ...) is added
  here once, as a binding plus an action, and works in every view. Subclasses only say which card is current.
- :class:`ListScreen`: a card list with an `f` filter bar using the query language in `tui_trello.query`, and `n`
  to make a new card: subclasses say which list it goes on and put the cursor on it once made.
- :class:`BoardScreen`: a list screen drawing the open board, redrawn whenever the store says it changed.

Textual calls `on_mount` on every class in the MRO (subclass first), so subclasses don't call `super().on_mount()`.

Motions (j, k, gg, G, ctrl+d, ctrl+u) are app-wide, in `tui_trello.ui.app`; screens only bind h and l, whose
meaning ("back out", "go in") depends on the layout.
"""

from __future__ import annotations

import math
import re
import webbrowser
from datetime import UTC, datetime
from pathlib import Path

from rich.cells import cell_len
from rich.text import Text
from textual import on, work
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Input

from tui_trello import quote, when
from tui_trello.backend import BackendError
from tui_trello.emoji import with_emoji
from tui_trello.models import (
    LABEL_COLOURS,
    REACTIONS,
    Board,
    BoardSnapshot,
    Card,
    CardList,
    Comment,
    CustomField,
    FieldValue,
    format_number,
)
from tui_trello.query import CardQuery
from tui_trello.store import LABEL_COLOURS as LABEL_COLOUR_NAMES
from tui_trello.store import NewCardDraft, position_after
from tui_trello.ui import clipboard, keymap, markdown, render
from tui_trello.ui.bidi import cut
from tui_trello.ui.screens.picker import (
    ArchivedCardsScreen,
    AttachmentPickerScreen,
    ChecklistPickerScreen,
    Choice,
    ConfirmScreen,
    HistoryScreen,
    LabelPickerScreen,
    LinkPickerScreen,
    MemberPickerScreen,
    PickerScreen,
    StickerPickerScreen,
    TextPromptScreen,
)


class TopBar(Horizontal):
    """The one-line bar at the top of every screen: a `Static` the screen writes its status in, a `Bell` (the unread
    notification count), a `NewsBadge`, then a `Spinner`, which is the app's only loading indicator."""

    DEFAULT_CSS = """
    TopBar { height: 1; background: $panel; }
    TopBar > Static { width: 1fr; padding: 0 1; }
    TopBar > Spinner, TopBar > Bell, TopBar > NewsBadge { width: auto; }
    """


# The last row of the move and copy pickers, which goes on to ask for another board and its list.
ANOTHER_BOARD = CardList("", "Another board…", "")

COMMENT_LABEL = 60  # terminal cells of a comment, or of a part of one, shown (and matched) in a picker
FILTER_HELP = "words  #label  @member  list:name  !overdue  !due    enter: apply   {list.clear_filter}: clear"


class CardActionsScreen(Screen):
    BINDINGS = [
        Binding("m", "move_card", "Move", id="card.move"),
        Binding("c", "comment", "Comment", id="card.comment"),
        Binding("e", "edit_description", "Description", id="card.description"),
        Binding("t", "labels", "Labels", id="card.labels"),
        Binding("x", "checklist", "Checklist", id="card.checklist"),
        Binding("M", "members", "Members", show=False, id="card.members"),
        Binding("J", "join", "Join/leave", show=False, id="card.join"),
        Binding("w", "watch", "Watch", show=False, id="card.watch"),
        Binding("T", "rename", "Rename", show=False, id="card.rename"),
        Binding("P", "copy_card", "Copy", show=False, id="card.copy"),
        Binding("S", "dates", "Dates", show=False, id="card.dates"),
        Binding(keymap.unbound("card.due_complete"), "toggle_due_complete", "Due complete", show=False,
                id="card.due_complete", key_display=":card.due_complete"),
        Binding("left_square_bracket", "reorder('up')", "Up the list", show=False, id="card.move_up"),
        Binding("right_square_bracket", "reorder('down')", "Down the list", show=False, id="card.move_down"),
        Binding("left_curly_bracket", "reorder('top')", "Top of the list", show=False, id="card.move_top"),
        Binding("right_curly_bracket", "reorder('bottom')", "Bottom of the list", show=False, id="card.move_bottom"),
        Binding("a", "attachments", "Attachments", show=False, id="card.attachments"),
        Binding("F", "fields", "Fields", show=False, id="card.fields"),
        Binding("i", "history", "History", show=False, id="card.history"),
        Binding("O", "cover", "Cover", show=False, id="card.cover"),
        Binding("V", "vote", "Vote", show=False, id="card.vote"),
        Binding("K", "stickers", "Stickers", show=False, id="card.stickers"),
        Binding("C", "reply", "Reply", show=False, id="card.reply"),
        Binding("R", "react", "React", show=False, id="card.react"),
        Binding("y", "copy_link", "Copy link", show=False, id="card.copy_link"),
        Binding("Y", "copy_comment_link", "Copy comment link", show=False, id="card.copy_comment_link"),
        Binding("o", "open_in_browser", "Open in browser", show=False, id="card.open"),
        Binding("L", "follow_link", "Follow link", show=False, id="card.follow_link"),
        Binding("A", "archive_card", "Archive", show=False, id="card.archive"),
        Binding("D", "delete_card", "Delete", show=False, id="card.delete"),
        Binding("E", "edit_comment", "Edit comment", show=False, id="card.edit_comment"),
        Binding("d", "delete_comment", "Delete comment", show=False, id="card.delete_comment"),
    ]

    FOCUS_WIDGETS: tuple[type, ...] = ()  # the widgets that hold the focus, whose own keys can't be changed

    def current_card(self) -> Card | None:
        raise NotImplementedError

    def visible(self, cards: list[Card]) -> list[Card]:
        """The `cards` this view shows: all of them, unless it has a filter."""
        return cards

    def open_card(self) -> None:
        from tui_trello.ui.screens.card import CardScreen

        if card := self.current_card():
            self.app.push_screen(CardScreen(card.id))

    @work
    async def action_move_card(self) -> None:
        card = self.current_card()
        context = self.app.store.context_for(card.id) if card else None
        if not (card and context):
            return
        lists = context.lists_for(card)
        choices = [Choice(with_emoji(lst.name), lst, "current" if lst.id == card.list_id else "", search=lst.name)
                   for lst in lists]
        choices.append(Choice(ANOTHER_BOARD.name, ANOTHER_BOARD, search="another board"))
        title = f"Move “{with_emoji(card.name)}” to…"
        card_list = await self.app.push_screen_wait(PickerScreen(title, choices))
        if card_list is None or card_list.id == card.list_id:
            return
        if card_list is ANOTHER_BOARD:
            if not (picked := await self.pick_board_list(card, title)):
                return
            board, card_list = picked
            where = f"{with_emoji(board.name)} › {with_emoji(card_list.name)}"
            moving = self.app.store.move_card_to_board(card, board.id, card_list.id, board, card_list)
        else:
            where = with_emoji(card_list.name)
            moving = self.app.store.move_card(card, card_list.id)
        try:
            await moving
        except BackendError as exc:
            self.notify(str(exc), severity="error")
        else:
            self.notify(f"Moved to {where}", markup=False)
            if not self.app.store.find_card(card.id):
                self.card_gone(card)

    async def pick_board_list(self, card: Card, title: str) -> tuple[Board, CardList] | None:
        """Ask for another board than the card's, then one of its lists; None if cancelled, or there is no choice
        (said so)."""
        store = self.app.store
        try:
            boards = [b for b in await store.boards() if b.id != card.board_id]
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            return None
        if not boards:
            self.notify("There is no other board")
            return None
        board = await self.app.push_screen_wait(PickerScreen(title, [
            Choice(with_emoji(b.name), b, "★" if b.starred else "", search=b.name) for b in boards]))
        if board is None:
            return None
        try:
            lists = await store.lists(board.id)
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            return None
        if not lists:
            self.notify(f"“{with_emoji(board.name)}” has no lists", markup=False)
            return None
        card_list = await self.app.push_screen_wait(PickerScreen(
            f"{with_emoji(board.name)}: which list?", [Choice(with_emoji(lst.name), lst, search=lst.name)
                                                       for lst in lists]))
        return (board, card_list) if card_list else None

    @work
    async def action_copy_card(self) -> None:
        card = self.current_card()
        context = self.app.store.context_for(card.id) if card else None
        if not (card and context):
            return
        store = self.app.store
        lists = sorted(context.lists_for(card), key=lambda lst: lst.id != card.list_id)  # its own list first
        choices = [Choice(with_emoji(lst.name), lst, "this list" if lst.id == card.list_id else "", search=lst.name)
                   for lst in lists]
        choices.append(Choice(ANOTHER_BOARD.name, ANOTHER_BOARD, search="another board"))
        title = f"Copy “{with_emoji(card.name)}” to…"
        card_list = await self.app.push_screen_wait(PickerScreen(title, choices))
        if card_list is None:
            return
        where = with_emoji(card_list.name)
        if card_list is ANOTHER_BOARD:
            if not (picked := await self.pick_board_list(card, title)):
                return
            board, card_list = picked
            where = f"{with_emoji(board.name)} › {with_emoji(card_list.name)}"
        name = await self.app.push_screen_wait(TextPromptScreen(f"Name of the copy of “{with_emoji(card.name)}”",
                                                                text=card.name))
        name = " ".join((name or "").split())  # a card's name is one line
        if not name:
            return
        current = store.find_card(card.id) or card
        order = store.list_order(current) if card_list.id == current.list_id else None
        if order:
            pos = position_after(order, current.id)  # just below the original, on its own list
        elif card_list.id == current.list_id:
            pos = str(current.pos + 1)  # its board isn't open, so the list's order isn't known
        else:
            pos = "top"
        place = self.place() if isinstance(self, ListScreen) else None
        try:
            copy = await store.copy_card(current, card_list, name, pos)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return

        def show() -> None:
            if isinstance(self, ListScreen) and self.place() == place:
                self.select_card(copy.id)
            self.notify(self.copy_toast(current, copy, where), markup=False)

        self.call_next(show)

    def copy_toast(self, card: Card, copy: Card, where: str) -> str:
        return f"Copied “{with_emoji(card.name)}” to {where}"

    @work
    async def action_comment(self) -> None:
        if card := self.current_card():
            await write_comment(self, card.id, card.board_id, f"Comment on “{with_emoji(card.name)}”")

    @work
    async def action_edit_description(self) -> None:
        card = self.current_card()
        if not card:
            return
        store, board_id = self.app.store, card.board_id
        draft = store.draft("desc", card.id)
        base = draft.base if draft else card.desc  # the description the edit started from
        notice = ""
        if draft:
            notice = "Your unsaved edit"
            if draft.base != card.desc:
                notice += ". The description has changed on Trello since you started it; saving replaces that."

        def keep(text: str) -> None:
            store.save_draft("desc", card.id, "" if text == base else text, base=base)

        desc = await self.app.push_screen_wait(TextPromptScreen(
            f"Description of “{with_emoji(card.name)}”", mentions=lambda: store.members(board_id), multiline=True,
            text=draft.text if draft else card.desc, notice=notice, on_change=keep,
            attach=lambda path: attach_for_text(self, card.id, path)))
        current = store.find_card(card.id) or card
        if desc is None:
            return
        if desc == current.desc:
            store.save_draft("desc", card.id, "")
            return
        try:
            await store.set_description(current, desc)
        except BackendError as exc:
            self.notify(f"{exc} " + keymap.of(self.app).fill("The edit is kept as a draft: {card.description} to try "
                                                             "again."), severity="error")
        else:
            store.save_draft("desc", card.id, "")
            self.notify("Description saved")

    def action_attachments(self) -> None:
        if card := self.current_card():
            self.app.push_screen(AttachmentPickerScreen(card.id))

    def action_labels(self) -> None:
        if card := self.current_card():
            self.app.push_screen(LabelPickerScreen(card.id))

    @work
    async def action_fields(self) -> None:
        """Pick one of the board's custom fields and set the card's value for it."""
        card = self.current_card()
        if not card:
            return
        store = self.app.store
        try:
            fields = await store.custom_fields(card.board_id)
            extras = await store.card_extras(card.id)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        if not fields:
            self.notify("This board has no custom fields")
            return
        now = datetime.now(UTC)
        choices = [Choice(field.name, field, render.field_text(field, extras.value(field.id), now).plain)
                   for field in fields]
        field = await self.app.push_screen_wait(PickerScreen(f"Fields of “{with_emoji(card.name)}”", choices))
        if field is None:
            return
        try:
            await self.set_field(card, field, (await store.card_extras(card.id)).value(field.id))
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)

    async def set_field(self, card: Card, field: CustomField, current: FieldValue | None) -> None:
        """Ask for the field's new value as its type needs, and send it; a value to clear is offered first."""
        store = self.app.store
        title = f"{field.name} of “{with_emoji(card.name)}”"
        if field.type == "checkbox":  # ticks or unticks at once
            ticked = not (current and current.checked)
            await store.set_custom_field(card.id, field, FieldValue(field.id, checked=ticked))
            return
        if field.type == "list":
            choices = [Choice("Clear", "clear")] if current else []
            choices += [Choice(o.text, o.id, "current" if current and current.option_id == o.id else "",
                               Text("█ ", style=o.rich_colour or "grey50")) for o in field.options]
            picked = await self.app.push_screen_wait(PickerScreen(title, choices))
            if picked is None:
                return
            value = None if picked == "clear" else FieldValue(field.id, option_id=picked)
            await store.set_custom_field(card.id, field, value)
            return
        if current:
            what = await self.app.push_screen_wait(PickerScreen(title, [Choice("Change…", "change"),
                                                                        Choice("Clear", "clear")]))
            if what is None:
                return
            if what == "clear":
                await store.set_custom_field(card.id, field, None)
                return
        start = ""
        if current:
            start = {"text": current.text, "number": format_number(current.number) if current.number is not None
                     else "", "date": when.editable(current.date) if current.date else ""}[field.type]
        text = await self.app.push_screen_wait(TextPromptScreen(
            title, text=start, hint="today, tomorrow, fri, +3, 3 dec, 2026-12-03; add 17:00 for a time"
            if field.type == "date" else ""))
        if text is None:
            return
        if not text.strip():  # nothing left: clearing the field, as Clear does (and nothing to send if it has no value)
            if current:
                await store.set_custom_field(card.id, field, None)
            return
        if field.type == "number":
            try:
                number = float(text.replace(",", "."))
                if not math.isfinite(number):
                    raise ValueError(text)
            except ValueError:
                self.notify(f"“{text}” isn't a number", severity="warning", markup=False)
                return
            value = FieldValue(field.id, number=number)
        elif field.type == "date":
            try:
                value = FieldValue(field.id, date=when.parse_when(text, datetime.now().astimezone()))
            except ValueError:
                self.notify(f"Couldn't read “{text}” as a date: try fri, 3 dec or 2026-12-03", severity="warning",
                            markup=False)
                return
        else:
            value = FieldValue(field.id, text=text)
        await store.set_custom_field(card.id, field, value)

    def action_stickers(self) -> None:
        if card := self.current_card():
            self.app.push_screen(StickerPickerScreen(card.id))

    @work(group="vote")  # not exclusive: quick presses queue in the store
    async def action_vote(self) -> None:
        card = self.current_card()
        if not card:
            return
        try:
            updated = await self.app.store.toggle_vote(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        name = with_emoji(card.name)
        self.notify(f"Voted for “{name}”" if updated.voted else f"Took your vote off “{name}”", markup=False)

    @work
    async def action_cover(self) -> None:
        """Pick a colour or one of the card's images as its cover, or take the cover off."""
        card = self.current_card()
        if not card:
            return
        store = self.app.store
        try:
            attachments = await store.attachments(card.id)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        choices = [Choice("Remove the cover", "remove")] if card.cover else []
        for name in LABEL_COLOUR_NAMES:
            current = card.cover and card.cover.color == name
            choices.append(Choice(name, ("color", name), "current" if current else "",
                                  Text("█ ", style=LABEL_COLOURS.get(name, "grey50"))))
        for attachment in attachments:
            if attachment.is_upload and attachment.mime_type.startswith("image/"):
                current = card.cover and card.cover.attachment_id == attachment.id
                choices.append(Choice(with_emoji(attachment.name), ("image", attachment.id),
                                      "current" if current else "", Text("🖼 "), search=attachment.name))
        picked = await self.app.push_screen_wait(PickerScreen(f"Cover of “{with_emoji(card.name)}”", choices))
        if picked is None:
            return
        current = store.find_card(card.id) or card
        try:
            if picked == "remove":
                updated = await store.remove_cover(current)
            elif picked[0] == "color":
                updated = await store.set_cover(current, color=picked[1])
            else:
                updated = await store.set_cover(current, attachment_id=picked[1])
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        if picked == "remove":
            self.notify("Trello kept the cover" if updated.cover else "Cover removed", markup=False,
                        severity="warning" if updated.cover else "information")
        else:
            self.notify("Cover set")

    def action_history(self) -> None:
        if card := self.current_card():
            self.app.push_screen(HistoryScreen(card.name, lambda: self.app.store.card_actions(card.id), on_card=True))

    def action_members(self) -> None:
        if card := self.current_card():
            def closed(_result) -> None:
                if not self.app.store.find_card(card.id):
                    self.card_gone(card)

            self.app.push_screen(MemberPickerScreen(card.id), closed)

    @work(group="members")
    async def action_join(self) -> None:
        card = self.current_card()
        if not card:
            return
        store = self.app.store
        try:
            updated = await store.join_or_leave(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        verb = "joined" if store.me_id in updated.member_ids else "left"
        self.notify(f"You {verb} “{with_emoji(card.name)}”", markup=False)
        if not store.find_card(card.id):
            self.card_gone(card)

    @work(group="watch")
    async def action_watch(self) -> None:
        card = self.current_card()
        if not card:
            return
        try:
            updated = await self.app.store.toggle_watching(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        name = with_emoji(card.name)
        self.notify(f"Watching “{name}”" if updated.subscribed else f"Stopped watching “{name}”", markup=False)

    @work
    async def action_rename(self) -> None:
        card = self.current_card()
        if not card:
            return
        name = await self.app.push_screen_wait(TextPromptScreen(f"Rename “{with_emoji(card.name)}”", text=card.name))
        if name is None:
            return
        name = " ".join(name.split())  # a card's name is one line
        store = self.app.store
        current = store.find_card(card.id) or card
        if not name or name == current.name:
            return
        try:
            await store.rename_card(current, name)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Renamed to “{with_emoji(name)}”", markup=False)

    @work
    async def action_dates(self) -> None:
        card = self.current_card()
        if not card:
            return
        choices = [Choice(f"Due: {when.format_when(card.due) if card.due else 'none'}", "due")]
        if card.due or card.due_complete:
            choices.append(Choice("Mark not complete" if card.due_complete else "Mark complete", "complete"))
        if card.due:
            choices.append(Choice("Clear the due date", "clear_due"))
        choices.append(Choice(f"Start: {when.format_when(card.start, False) if card.start else 'none'}", "start"))
        if card.start:
            choices.append(Choice("Clear the start date", "clear_start"))
        choice = await self.app.push_screen_wait(PickerScreen(f"Dates of “{with_emoji(card.name)}”", choices))
        if choice is None:
            return
        current = self.app.store.find_card(card.id) or card
        if choice == "complete":
            await self.toggle_complete(current)
        elif choice in ("due", "start"):
            await self.ask_date(current, choice)
        else:
            await self.save_date(current, choice.removeprefix("clear_"), None)

    async def ask_date(self, card: Card, which: str) -> None:
        """Ask for the card's due or start date, and set it."""
        value = card.due if which == "due" else card.start
        text = await self.app.push_screen_wait(TextPromptScreen(
            f"{'Due' if which == 'due' else 'Start'} date of “{with_emoji(card.name)}”",
            text=when.editable(value) if value else "",
            hint="today, tomorrow, fri, +3, +2w, 3 dec, 2026-12-03; add 17:00 or 5pm for a time"))
        if text is None:
            return
        try:
            moment = when.parse_when(text, datetime.now().astimezone())
        except ValueError:
            self.notify(f"Couldn't read “{text}” as a date: try fri, 3 dec or 2026-12-03", severity="warning",
                        markup=False)
            return
        await self.save_date(self.app.store.find_card(card.id) or card, which, moment)

    async def save_date(self, card: Card, which: str, moment: datetime | None) -> None:
        store = self.app.store
        try:
            if which == "due":
                await store.set_due(card, moment)
            else:
                await store.set_start(card, moment)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        label = "Due" if which == "due" else "Start"
        if moment is None:
            self.notify(f"{label} date cleared")
        else:
            self.notify(f"{label} {moment:%a %d %b %H:%M}")

    async def toggle_complete(self, card: Card) -> None:
        if card.due is None and not card.due_complete:  # nothing to complete, and a later due date mustn't show ticked
            self.notify(f"“{with_emoji(card.name)}” has no due date to mark complete", markup=False)
            return
        try:
            updated = await self.app.store.toggle_due_complete(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Marked “{with_emoji(card.name)}” {'complete' if updated.due_complete else 'not complete'}",
                    markup=False)

    @work(group="due_complete")
    async def action_toggle_due_complete(self) -> None:
        if card := self.current_card():
            await self.toggle_complete(card)

    @work(group="reorder")  # not exclusive: quick presses queue in the store
    async def action_reorder(self, where: str) -> None:
        card = self.current_card()
        if not card:
            return
        store = self.app.store
        name = with_emoji(card.name)
        if where in ("up", "down") and store.list_order(card) is None:
            board = store.work.board_named(card.board_id) if store.work else "its board"
            self.notify(keymap.of(self.app).fill(f"Open “{with_emoji(board)}” to move a card up or down "
                                                 "({app.boards} picks a board)"), markup=False)
            return
        context = store.context_for(card.id)
        list_name = with_emoji(context.list_named(card.list_id)) if context else "its list"
        try:
            updated = await store.reorder_card(card, where, self.visible)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        end = "top" if where in ("up", "top") else "bottom"
        if updated is None:
            self.notify(f"“{name}” is already at the {end} of {list_name}", markup=False)
        elif order := self.visible(store.list_order(updated) or []):
            place = next(n for n, c in enumerate(order, 1) if c.id == updated.id)
            self.notify(f"“{name}” is {place} of {len(order)} in {list_name}", markup=False)
        else:
            self.notify(f"“{name}” moved to the {end} of {list_name}", markup=False)

    def action_checklist(self) -> None:
        if card := self.current_card():
            self.app.push_screen(ChecklistPickerScreen(card.id))

    async def pick_comment(self, card: Card, title: str, mine: bool = False) -> Comment | None:
        """Choose one of the card's comments, newest first; with `mine`, one of the member's own."""
        store = self.app.store
        try:
            comments = await store.comments(card.id)
            me_id = (await store.me()).id
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            return None
        if mine:
            comments = [comment for comment in comments if comment.author_id == me_id]
        if not comments:
            self.notify("You have no comments on this card" if mine else "No comments on this card")
            return None
        choices = []
        now = datetime.now(UTC)
        for comment in comments:
            posted = when.stamp(comment.date, now) if comment.date else ""
            reactions = " ".join(f"{native}{n}" for _, native, n, _ in comment.reaction_counts(me_id))
            shown, search = label_and_search(comment.text)
            choices.append(Choice(f"{comment.author}: {shown}", comment,
                                  "  ".join(part for part in (posted, reactions) if part),
                                  search=f"{comment.author}: {search}"))
        return await self.app.push_screen_wait(PickerScreen(title, choices))

    @work
    async def action_archive_card(self) -> None:
        card = self.current_card()
        if not card:
            return
        name = with_emoji(card.name)
        message = keymap.of(self.app).fill("It leaves the board. {board.archived} in the browser or triage lists "
                                           "archived cards and restores them; {app.search} finds them too.")
        if not await self.app.push_screen_wait(ConfirmScreen(f"Archive “{name}”?", message, "archive")):
            return
        try:
            await self.app.store.archive_card(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Archived “{name}”", markup=False)
        self.card_gone(card)

    @work
    async def action_delete_card(self) -> None:
        card = self.current_card()
        if not card:
            return
        name = with_emoji(card.name)
        message = keymap.of(self.app).fill("This can't be undone, here or on trello.com. {card.archive} archives it "
                                           "instead.")
        if not await self.app.push_screen_wait(ConfirmScreen(f"Delete “{name}” for good?", message, "delete")):
            return
        try:
            await self.app.store.delete_card(card)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Deleted “{name}”", markup=False)
        self.card_gone(card)

    def card_gone(self, card: Card) -> None:
        """Called once the card has been archived or deleted, or has left every loaded snapshot (you left it and only
        my work held it). A screen showing only that card closes itself."""

    @work
    async def action_edit_comment(self) -> None:
        card = self.current_card()
        if not card or not (comment := await self.pick_comment(card, "Edit which comment?", mine=True)):
            return
        store = self.app.store
        text = await self.app.push_screen_wait(TextPromptScreen(
            f"Edit your comment on “{with_emoji(card.name)}”", mentions=lambda: store.members(card.board_id),
            text=comment.text, hint="{card.delete_comment} deletes a comment",
            attach=lambda path: attach_for_text(self, card.id, path)))
        if text is None or text == comment.text.strip():
            return
        try:
            await store.edit_comment(card.id, comment, text)
        except BackendError as exc:
            self.notify(f"{exc} Your edit was not saved.", severity="error", markup=False)
        else:
            self.notify("Comment saved")

    @work
    async def action_delete_comment(self) -> None:
        card = self.current_card()
        if not card or not (comment := await self.pick_comment(card, "Delete which comment?", mine=True)):
            return
        if not await self.app.push_screen_wait(ConfirmScreen("Delete your comment?", label_and_search(comment.text)[0],
                                                             "delete")):
            return
        try:
            await self.app.store.delete_comment(card.id, comment)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
        else:
            self.notify("Comment deleted")

    @work
    async def action_reply(self) -> None:
        card = self.current_card()
        if not card or not (comment := await self.pick_comment(card, "Reply to which comment?")):
            return
        await reply_to(self, card.id, card.name, card.board_id, comment.author, comment.author_username, comment.text)

    @work
    async def action_react(self) -> None:
        card = self.current_card()
        if not card or not (comment := await self.pick_comment(card, "React to which comment?")):
            return
        me_id = self.app.store.me_id
        counts = {name: (n, mine) for name, _, n, mine in comment.reaction_counts(me_id)}
        offered = [(name, native, words) for name, native, words in REACTIONS]
        # Someone else's emoji that isn't on the list can still be added to, or taken off.
        offered += [(name, native, name.replace("_", " ")) for name, native, _, _ in comment.reaction_counts(me_id)
                    if all(name != o[0] for o in REACTIONS)]
        choices = []
        for name, native, words in offered:
            n, mine = counts.get(name, (0, False))
            hint = ", ".join(part for part in (f"{n}" if n else "", "yours: enter takes it off" if mine else "")
                             if part)
            choices.append(Choice(words, (name, native), hint, Text(f"{native}  ")))
        chosen = await self.app.push_screen_wait(PickerScreen(f"React to {comment.author}'s comment", choices))
        if not chosen:
            return
        name, native = chosen
        try:
            await self.app.store.toggle_reaction(card.id, comment, name, native)
        except BackendError as exc:
            self.notify(str(exc), severity="error")

    def copy(self, url: str, what: str) -> None:
        clipboard.copy(url, self.app.copy_to_clipboard)
        self.notify(url, title=f"Copied the link to {what}")

    def action_copy_link(self) -> None:
        if (card := self.current_card()) and card.url:
            self.copy(card.url, "the card")

    @work
    async def action_copy_comment_link(self) -> None:
        card = self.current_card()
        if card and card.url and (comment := await self.pick_comment(card, "Copy the link to which comment?")):
            self.copy(card.comment_url(comment.id), f"{comment.author}'s comment")

    def action_open_in_browser(self) -> None:
        if (card := self.current_card()) and card.url:
            webbrowser.open(card.url)

    @work
    async def action_follow_link(self) -> None:
        """Pick one of the links in the card's text and follow it."""
        # Imported here: follow imports the card screen, which imports this module.
        from tui_trello.ui import follow

        if not (card := self.current_card()):
            return
        try:
            choices = await follow.link_choices(self.app, card)
        except BackendError as exc:
            self.notify(str(exc), severity="error")
            return
        if not choices:
            self.notify("No links on this card")
        elif url := await self.app.push_screen_wait(LinkPickerScreen(card, choices)):
            self.app.action_follow_link(url)  # a worker of the app's: this screen may be popped by the link


def label_and_search(source: str, full: bool = False) -> tuple[str, str]:
    """What a picker shows of some Markdown text, and what it matches: the text as rendered, on one line and cut to
    `COMMENT_LABEL` cells unless `full`; and the same text as stored when that is as short (so a shortcode's name
    finds its emoji), else the rendered text cut to `COMMENT_LABEL`. Fuzzy matching is exponential in the query's
    repeated letters, so it never sees more than that."""
    shown = " ".join(markdown.plain(source).split())
    cut_label = cut(shown, COMMENT_LABEL)
    stored = " ".join(source.split())
    return shown if full else cut_label, stored if cell_len(stored) <= COMMENT_LABEL else cut_label


async def write_comment(screen: Screen, card_id: str, board_id: str, title: str, start: str = "") -> None:
    """Open the comment editor on the card's draft, with `start` (a reply's quote) after it, and send it. The card
    needn't be on a loaded board (a reply from Notifications)."""
    store = screen.app.store
    draft = store.draft("comment", card_id)
    text = "\n\n".join(part for part in (draft.text.rstrip() if draft else "", start) if part)
    text = await screen.app.push_screen_wait(TextPromptScreen(
        title, mentions=lambda: store.members(board_id),
        text=text, notice="Your unsent comment" if draft else "",
        on_change=lambda text: store.save_draft("comment", card_id, text),
        attach=lambda path: attach_for_text(screen, card_id, path)))
    if not text:
        return
    try:
        await store.add_comment(card_id, text)
    except BackendError as exc:
        screen.notify(f"{exc} " + keymap.of(screen.app).fill("The comment is kept as a draft: {card.comment} to try "
                                                             "again."), severity="error")
    else:
        store.save_draft("comment", card_id, "")
        screen.notify("Comment added")


async def reply_to(screen: Screen, card_id: str, card_name: str, board_id: str, author: str, username: str,
                   text: str) -> None:
    """Write a comment quoting `author`'s comment `text` and mentioning them. A long one isn't quoted whole: the
    user picks its start, cut short, or one of its parts."""
    text = quote.own_text(text)
    quoted = text
    if not quote.fits(text):
        start = quote.shorten(text)
        label, search = label_and_search(start, full=True)
        choices = [Choice(label, start, "the start", search=search, search_only=True)]
        for part in quote.parts(text):
            if part != start:
                label, search = label_and_search(part, full=True)
                choices.append(Choice(label, part, search=search, search_only=True))
        quoted = await screen.app.push_screen_wait(PickerScreen(f"{author}'s comment is long: quote which part?",
                                                                choices))
        if quoted is None:
            return
    await write_comment(screen, card_id, board_id, f"Reply to {author} on “{with_emoji(card_name)}”",
                        quote.reply(quoted, username))


async def attach_for_text(screen: Screen, card_id: str, path: Path) -> str:
    """Upload the file to the card, as trello.com does for a file added to a comment, and return a Markdown link to
    it."""
    attachment = await screen.app.store.attach_file(card_id, path)
    screen.notify(f"Attached {attachment.name} to the card")
    name = attachment.name.replace("[", "(").replace("]", ")")
    return f"[{name}]({attachment.url})"


def split_card_text(text: str) -> tuple[str, str]:
    """A new card's box's text as the card's name (its first line, on one line) and description (the lines after it,
    without blank lines at either end)."""
    name, _, desc = text.partition("\n")
    return " ".join(name.split()), re.sub(r"\A\s*\n|\n\s*\Z", "", desc) if desc.strip() else ""


def index_of(cards: list[Card], card_id: str) -> int | None:
    """Where the card is in the list of cards a view shows, if it is."""
    return next((i for i, card in enumerate(cards) if card.id == card_id), None)


class ListScreen(CardActionsScreen):
    """A screen listing cards. Compose a `TopBar`, an `Input(id="filter")` and the list; implement `redraw()`,
    `focus_list()`, `new_card_list()` and `select_card()`."""

    DEFAULT_CSS = """
    ListScreen #filter { display: none; border: none; height: 1; padding: 0 1; background: $boost; }
    ListScreen #filter.visible { display: block; }
    ListScreen #filter:focus { border: none; }
    """

    BINDINGS = [
        Binding("f", "filter", "Filter", id="list.filter"),
        Binding("escape", "clear_filter", "Clear filter", show=False, id="list.clear_filter"),
        Binding("n", "new_card", "New card", id="list.new_card"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.query_text = ""

    @property
    def card_query(self) -> CardQuery:
        return CardQuery.parse(self.query_text)

    def visible(self, cards: list[Card]) -> list[Card]:
        snapshot, query = self.snapshot, self.card_query
        return [card for card in cards if snapshot is None or query.matches(card, snapshot)]

    def redraw(self) -> None:
        raise NotImplementedError

    def focus_list(self) -> None:
        raise NotImplementedError

    async def new_card_list(self) -> CardList | None:
        """The list `n` makes a card on, asking if need be; None (having said why, if it isn't obvious) for none."""
        raise NotImplementedError

    def select_card(self, card_id: str) -> None:
        """Put the cursor on the card, if the view shows it."""
        raise NotImplementedError

    def place(self) -> tuple[object, ...]:
        """Where the user is: a new card is selected once made only if they haven't moved on meanwhile."""
        card = self.current_card()
        return self.app.screen, self.focused, card.id if card else None

    def list_label(self, card_list: CardList) -> str:
        return with_emoji(card_list.name)

    def new_card_toast(self, card: Card, card_list: CardList) -> str:
        return f"Added “{with_emoji(card.name)}” to {self.list_label(card_list)}"

    async def pick_list(self, title: str, choices: list[Choice[CardList]]) -> CardList | None:
        return await self.app.push_screen_wait(PickerScreen(title, choices))

    def new_card_notice(self, card_list: CardList, box: NewCardDraft) -> str:
        """Why a new card's box starts with text, if it does."""
        if not (draft := box.draft):
            return ""
        of = f" (1 of {box.free})" if box.free > 1 else ""
        if not draft.sent:
            return f"Your unsent card{of}"
        # Sent before, with no answer: Trello may have made it, and a resend would make a second.
        name, _ = split_card_text(draft.text)
        snapshot = self.app.store.snapshot
        if name and snapshot and any(card.name == name for card in snapshot.cards_in(card_list.id)):
            return (f"This card may already have been made on Trello: “{with_emoji(name)}” is on "
                    f"{with_emoji(card_list.name)} already; check before sending{of}")
        return f"This card may already have been made on Trello: check before sending{of}"

    @work
    async def action_new_card(self) -> None:
        """Ask for the card's name, and its description on the lines after it, and make it at the bottom of the
        list. The box's text is a draft of its own until Trello has made the card (see `Store.new_card_box`)."""
        place = self.place()
        if not (card_list := await self.new_card_list()):
            return
        store = self.app.store
        with store.new_card_box(card_list.id) as box:
            text = await self.app.push_screen_wait(TextPromptScreen(
                f"New card in “{with_emoji(card_list.name)}”", text=box.draft.text if box.draft else "",
                notice=self.new_card_notice(card_list, box), hint="the lines after the first are the description",
                on_change=lambda text: store.save_draft("card", box.id, text), strip=False))
        if not text:
            return
        name, desc = split_card_text(text)
        if not name:
            self.notify("A card needs a name on the first line", severity="warning")
            return
        try:
            card = await store.create_card(card_list, name, desc, draft=box.id)
        except BackendError as exc:
            if exc.unsure:
                self.notify(f"{exc} " + keymap.of(self.app).fill(
                    "The card may have been made on Trello anyway: check before sending it again ({list.new_card})."),
                    severity="error")
            else:
                self.notify(f"{exc} " + keymap.of(self.app).fill("The card is kept as a draft: {list.new_card} to try "
                                                                 "again."), severity="error")
            return
        here = self.place() == place
        # The screens subscribe to the store's signals without `immediate`, so publishing queued this screen's
        # redraw with `call_next`; queueing the selection the same way runs it after the redraw.
        def show() -> None:
            if here:
                self.select_card(card.id)
            self.notify(self.new_card_toast(card, card_list))

        self.call_next(show)

    def action_filter(self) -> None:
        box = self.query_one("#filter", Input)
        box.add_class("visible")
        box.focus()

    @on(Input.Changed, "#filter")
    def on_filter_changed(self, event: Input.Changed) -> None:
        self.query_text = event.value
        self.redraw()

    @on(Input.Submitted, "#filter")
    def on_filter_submitted(self) -> None:
        if not self.query_text:
            self.query_one("#filter", Input).remove_class("visible")
        self.focus_list()

    def action_clear_filter(self) -> None:
        """Esc clears the filter, from the filter bar or from the list."""
        box = self.query_one("#filter", Input)
        if box.value or box.has_focus:
            box.value = ""
            box.remove_class("visible")
            self.focus_list()


class BoardScreen(ListScreen):
    """A list screen showing the open board."""

    BINDINGS = [
        Binding("B", "copy_board_link", "Copy board link", show=False, id="board.copy_link"),
        Binding("U", "archived_cards", "Archived", show=False, id="board.archived"),
        Binding("I", "board_history", "Board history", show=False, id="board.history"),
        Binding("W", "watch_menu", "Watch", show=False, id="board.watch"),
        Binding("H", "list_actions", "List actions", show=False, id="board.list_actions"),
        Binding("less_than_sign", "move_list('up')", "List towards the start", show=False, id="board.list_up"),
        Binding("greater_than_sign", "move_list('down')", "List towards the end", show=False, id="board.list_down"),
        Binding(keymap.unbound("board.new_list"), "new_list", "New list", show=False, id="board.new_list",
                key_display=":board.new_list"),
        Binding(keymap.unbound("board.rename_list"), "rename_list", "Rename list", show=False,
                id="board.rename_list", key_display=":board.rename_list"),
        Binding(keymap.unbound("board.archive_list"), "archive_list", "Archive list", show=False,
                id="board.archive_list", key_display=":board.archive_list"),
        Binding(keymap.unbound("board.list_first"), "move_list('first')", "List to the start", show=False,
                id="board.list_first", key_display=":board.list_first"),
        Binding(keymap.unbound("board.list_last"), "move_list('last')", "List to the end", show=False,
                id="board.list_last", key_display=":board.list_last"),
    ]

    def on_mount(self) -> None:
        self.app.store.board_changed.subscribe(self, lambda _: self.redraw())
        self.app.store.loading_changed.subscribe(self, lambda _: self.redraw())
        self.app.store.notifications_changed.subscribe(self, lambda _: self.redraw())
        self.redraw()  # with no board open, it says so

    @property
    def snapshot(self) -> BoardSnapshot | None:
        return self.app.store.snapshot

    def new_card_toast(self, card: Card, card_list: CardList) -> str:
        return super().new_card_toast(card, card_list) + self.filter_hint(card)

    def filter_hint(self, card: Card) -> str:
        """What a toast adds if the filter hides the card (only a card on the board on screen)."""
        snapshot = self.snapshot
        if snapshot and snapshot.board.id == card.board_id and not self.card_query.matches(card, snapshot):
            return keymap.of(self.app).fill(" (hidden by the filter; {list.clear_filter} clears it)")
        return ""

    def no_board_text(self) -> str:
        """What to say with no board open: nothing while one is loading."""
        if self.app.store.board_loading:
            return ""
        return keymap.of(self.app).fill("No board open ({app.boards} picks one)")

    def say_open_a_board(self) -> None:
        self.notify(keymap.of(self.app).fill("Open a board first ({app.boards})"))

    def board_lists(self) -> list[CardList]:
        """The open board's lists, for a new card; none, having said why, if no board is open or it has none."""
        if not self.snapshot:
            self.say_open_a_board()
            return []
        if not self.snapshot.lists:
            self.notify("This board has no lists")
        return self.snapshot.lists

    def copy_toast(self, card: Card, copy: Card, where: str) -> str:
        return super().copy_toast(card, copy, where) + self.filter_hint(copy)

    # -- lists ----------------------------------------------------------------------------------------------------

    def current_list(self) -> CardList | None:
        """The list the list actions act on: the highlighted one in the browser, the highlighted card's in triage."""
        raise NotImplementedError

    def select_list(self, list_id: str) -> None:
        """Put the cursor on the list, if the view shows lists."""

    def list_here(self) -> CardList | None:
        """The current list, for an action that needs one; None, having said why, if there is none."""
        if not self.snapshot:
            self.say_open_a_board()
            return None
        if not (card_list := self.current_list()):
            self.notify("This board has no lists" if not self.snapshot.lists else "No list is highlighted")
        return card_list

    @work
    async def action_list_actions(self) -> None:
        if not self.snapshot:
            self.say_open_a_board()
            return
        card_list = self.current_list()
        if card_list:
            title = f"List “{with_emoji(card_list.name)}”"
            choices = [Choice("New list after this one", "new"), Choice("Rename", "rename"),
                       Choice("Archive (asks first)", "archive"), Choice("Move to the start", "first"),
                       Choice("Move to the end", "last")]
        else:
            title = f"Board “{with_emoji(self.snapshot.board.name)}”"
            choices = [Choice("New list", "new")]
        choice = await self.app.push_screen_wait(PickerScreen(title, choices))
        if choice == "new":
            await self.make_list()
        elif choice == "rename":
            await self.rename_current_list()
        elif choice == "archive":
            await self.archive_current_list()
        elif choice:
            await self.move_current_list(choice)

    @work
    async def action_new_list(self) -> None:
        await self.make_list()

    @work
    async def action_rename_list(self) -> None:
        await self.rename_current_list()

    @work
    async def action_archive_list(self) -> None:
        await self.archive_current_list()

    @work(group="move_list")  # not exclusive: quick presses queue in the store
    async def action_move_list(self, where: str) -> None:
        await self.move_current_list(where)

    async def make_list(self) -> None:
        """Ask for a name, and make the list just after the current one, at the end if there is none."""
        if not self.snapshot:
            self.say_open_a_board()
            return
        after = self.current_list()
        board_id = self.snapshot.board.id
        name = await self.app.push_screen_wait(TextPromptScreen("New list"))
        name = " ".join((name or "").split())  # a list's name is one line
        if not name:
            return
        try:
            card_list = await self.app.store.create_list(board_id, name, after)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return

        def show() -> None:  # after the redraw the store's signal queued
            self.select_list(card_list.id)
            self.notify(f"Added list “{with_emoji(name)}”", markup=False)

        self.call_next(show)

    async def rename_current_list(self) -> None:
        if not (card_list := self.list_here()):
            return
        name = await self.app.push_screen_wait(TextPromptScreen(f"Rename list “{with_emoji(card_list.name)}”",
                                                                text=card_list.name))
        name = " ".join((name or "").split())
        current = self.app.store.list_in_order(card_list)
        if not name or name == current.name:
            return
        try:
            await self.app.store.rename_list(current, name)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Renamed list to “{with_emoji(name)}”", markup=False)

    async def archive_current_list(self) -> None:
        if not (card_list := self.list_here()):
            return
        name = with_emoji(card_list.name)
        message = ("Its cards leave the board with it. tui-trello can't restore a list yet; trello.com can (the "
                   "board's menu, Archived items).")
        if not await self.app.push_screen_wait(ConfirmScreen(f"Archive list “{name}”?", message, "archive")):
            return
        try:
            await self.app.store.archive_list(card_list)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Archived list “{name}”", markup=False)

    async def move_current_list(self, where: str) -> None:
        """Move the current list one place `up` or `down` the board, or to the `first` or `last` place."""
        if not (card_list := self.list_here()):
            return
        store = self.app.store
        try:
            updated = await store.reorder_list(card_list, where)
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        name = with_emoji(card_list.name)
        if updated is None:
            self.notify(f"“{name}” is already {'first' if where in ('up', 'first') else 'last'}", markup=False)
            return
        lists = store.snapshot.lists if store.snapshot else []
        place = next((n for n, lst in enumerate(lists, 1) if lst.id == updated.id), 0)
        self.call_next(lambda: self.select_list(updated.id))
        self.notify(f"“{name}” is {place} of {len(lists)} lists", markup=False)

    def action_copy_board_link(self) -> None:
        if self.snapshot and self.snapshot.board.url:
            self.copy(self.snapshot.board.url, "the board")

    @work
    async def action_watch_menu(self) -> None:
        """Watch the open board, or the highlighted list, or stop watching it."""
        if not self.snapshot:
            self.say_open_a_board()
            return
        board, card_list = self.snapshot.board, self.current_list()
        choices = [Choice(f"{'Stop watching' if board.subscribed else 'Watch'} the board “{with_emoji(board.name)}”",
                          "board")]
        if card_list:
            choices.append(Choice(f"{'Stop watching' if card_list.subscribed else 'Watch'} the list "
                                  f"“{with_emoji(card_list.name)}”", "list"))
        choice = await self.app.push_screen_wait(PickerScreen("Watching", choices))
        if choice is None:
            return
        store = self.app.store
        try:
            if choice == "board":
                updated = await store.toggle_board_watching(board)
                name = f"the board “{with_emoji(board.name)}”"
            else:
                updated = await store.toggle_list_watching(card_list)
                name = f"the list “{with_emoji(card_list.name)}”"
        except BackendError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.notify(f"Watching {name}" if updated.subscribed else f"Stopped watching {name}", markup=False)

    def action_board_history(self) -> None:
        if not self.snapshot:
            self.say_open_a_board()
            return
        board = self.snapshot.board
        self.app.push_screen(HistoryScreen(board.name, lambda: self.app.store.board_actions(board.id), on_card=False))

    def action_archived_cards(self) -> None:
        if self.board_lists() and (snapshot := self.snapshot):
            self.app.push_screen(ArchivedCardsScreen(snapshot.board.id, snapshot.board.name))
