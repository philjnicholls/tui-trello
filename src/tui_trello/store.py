"""App-wide state: the backend, the open board, the user's cross-board work, and signals fired when they change.

Screens read from the store and subscribe to its signals; mutations go through the store so every screen (including
ones further down the stack, or in another mode) redraws from the same data.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import count
from pathlib import Path
from typing import Protocol

from textual.dom import DOMNode
from textual.signal import Signal

from tui_trello import links
from tui_trello.backend import UNSET, Backend, BackendError, DownloadRefused
from tui_trello.drafts import Draft, Drafts, Kind, new_card_id
from tui_trello.models import (
    Action,
    Attachment,
    Board,
    BoardSnapshot,
    Card,
    CardContext,
    CardExtras,
    CardList,
    CardPreview,
    CheckItem,
    Checklist,
    Comment,
    CustomField,
    FieldValue,
    Label,
    Member,
    Notification,
    Sticker,
    WorkSnapshot,
    checklist_badge,
    sort_boards,
)

# Trello's label colours, in the order new labels take them.
LABEL_COLOURS = ("green", "yellow", "orange", "red", "purple", "blue", "sky", "lime", "pink", "black")


@dataclass(frozen=True)
class NewCardDraft:
    """A new card's box's draft: its id, what it holds so far, and how many of the list's drafts were free for the
    box (this one included, if it is one of them)."""

    id: str
    draft: Draft | None
    free: int


class Placed(Protocol):
    """Anything Trello orders by `pos`: a card in its list, a list on its board."""

    id: str
    pos: float


def position_after(items: Sequence[Placed], item_id: str | None) -> str:
    """The `pos` that puts a new list (or a copy of a card) just after the one with id `item_id`: the midpoint
    between it and the next one, or "bottom" if it is the last, or there is none. `items` is in Trello's order."""
    index = next((n for n, item in enumerate(items) if item.id == item_id), None)
    if index is None or index == len(items) - 1:
        return "bottom"
    return str((items[index].pos + items[index + 1].pos) / 2)


def new_position(cards: Sequence[Placed], card_id: str, where: str, visible: set[str] | None = None) -> str | None:
    """The `pos` that moves the card one place `up` or `down` its list, or to the `top` or `bottom`; `cards` is the
    list in Trello's order (lists move the same way on their board). None if it is there already. Up and down move
    past exactly one card of `visible` (the ids a filter shows; default all) and none hidden: the pos is "top" or
    "bottom" only when the card becomes first or last of the whole list, else the midpoint of the two real cards it
    lands between. Top and bottom are those of the whole list."""
    index = next((n for n, card in enumerate(cards) if card.id == card_id), None)
    if index is None:
        return where if where in ("top", "bottom") and not cards else None
    last = len(cards) - 1
    if where == "top":
        return None if index == 0 else "top"
    if where == "bottom":
        return None if index == last else "bottom"
    shown = [n for n, card in enumerate(cards) if visible is None or card.id in visible]
    if where == "up":
        target = next((n for n in reversed(shown) if n < index), None)
        if target is None:
            return None
        return "top" if target == 0 else str((cards[target - 1].pos + cards[target].pos) / 2)
    if where == "down":
        target = next((n for n in shown if n > index), None)
        if target is None:
            return None
        return "bottom" if target == last else str((cards[target].pos + cards[target + 1].pos) / 2)
    raise ValueError(where)


@dataclass
class _CardTurn:
    """One card's queue of membership and watch changes: the lock that lets one run at a time, how many changes hold
    or wait for it, and the card as the last of them left it."""

    lock: asyncio.Lock
    users: int = 0
    last: Card | None = None


class Store:
    EXTRAS_TRIES = 3  # fetches of a card's extras before giving up on one that no save or drop overtakes

    def __init__(self, owner: DOMNode, backend: Backend, drafts: Drafts | None = None) -> None:
        self.backend = backend
        self.drafts = drafts or Drafts()
        self.drafts_changed: Signal[str] = Signal(owner, "drafts_changed")  # with the card's (or new card draft's) id
        self.comments_changed: Signal[str] = Signal(owner, "comments_changed")  # likewise; for reactions
        self.extras_changed: Signal[str] = Signal(owner, "extras_changed")  # likewise; for stickers, custom fields
        self._me: Member | None = None
        # Per card with membership or watch changes under way or queued; gone once its queue is idle.
        self._card_turns: dict[str, _CardTurn] = {}
        self.snapshot: BoardSnapshot | None = None
        self.work: WorkSnapshot | None = None
        self.board_changed: Signal[BoardSnapshot | None] = Signal(owner, "board_changed")
        self.loading_changed: Signal[bool] = Signal(owner, "loading_changed")  # a board starts loading, nothing open
        self.work_changed: Signal[WorkSnapshot] = Signal(owner, "work_changed")
        self.notifications: list[Notification] | None = None  # newest first
        self.notifications_changed: Signal[list[Notification]] = Signal(owner, "notifications_changed")
        # What is being fetched or saved right now ("board", "work", "boards", "comments", "checklists",
        # "notifications", "save"), for spinners.
        self.busy: dict[str, int] = {}
        self.busy_changed: Signal[Store] = Signal(owner, "busy_changed")
        self._boards: list[Board] | None = None
        self._comments: dict[str, list[Comment]] = {}
        self._checklists: dict[str, list[Checklist]] = {}
        self._attachments: dict[str, list[Attachment]] = {}
        self._extras: dict[str, CardExtras] = {}  # stickers and custom field values, by card
        # Each card's extras generation, a tick of `_extras_tick`: it changes on every save to the card's extras and
        # every drop of them, so a fetch that began before one knows its reply may predate it. A card not in
        # `_extras_gen` is at `_extras_dropped`, the tick of the last drop of all of them.
        self._extras_tick = 0
        self._extras_gen: dict[str, int] = {}
        self._extras_dropped = 0
        self._custom_fields: dict[str, list[CustomField]] = {}  # the definitions, by board
        self.downloads_refused = False  # Trello refused a download this session: the app's login can't fetch uploads
        self._labels: dict[str, list[Label]] = {}  # by board, for boards other than the open one
        self._members: dict[str, list[Member]] = {}  # likewise
        self._card_drafts_in_use: Counter[str] = Counter()  # new-card drafts open in a box or being sent, by id
        # Board fetches under way, and the cards made while one was, by id, each with a tick from `_ticks` for when
        # it started or was made: a fetch can have missed only the cards made after it started.
        self._ticks = count()
        self._board_fetches: set[int] = set()
        self.board_loading = 0  # `open_board` calls under way: with none open, the screens don't say "no board open"
        self.closed_boards: set[str] = set()  # boards closed in this session, for card screens to go back from
        self._made: dict[str, tuple[int, Card]] = {}
        self._removed: dict[str, int] = {}  # likewise, the cards archived or deleted while one was, with the tick
        self._failed_card_drafts: dict[str, str] = {}  # the new-card draft that failed last, by list

    def is_busy(self, *what: str) -> bool:
        return any(self.busy.get(name) for name in what) if what else bool(self.busy)

    @asynccontextmanager
    async def _busy(self, what: str) -> AsyncIterator[None]:
        self.busy[what] = self.busy.get(what, 0) + 1
        self.busy_changed.publish(self)
        try:
            yield
        finally:
            self.busy[what] -= 1
            if not self.busy[what]:
                del self.busy[what]
            self.busy_changed.publish(self)

    async def boards(self, refresh: bool = False) -> list[Board]:
        if self._boards is None or refresh:
            async with self._busy("boards"):
                self._boards = await self.backend.boards()
        return self._boards

    async def lists(self, board_id: str) -> list[CardList]:
        """The board's open lists, for choosing where a card goes. Not cached."""
        if self.snapshot and self.snapshot.board.id == board_id:
            return self.snapshot.lists
        async with self._busy("lists"):
            return await self.backend.lists(board_id)

    async def open_board(self, board_id: str) -> BoardSnapshot:
        started = next(self._ticks)
        self._board_fetches.add(started)
        self.board_loading += 1
        if self.snapshot is None and self.board_loading == 1:
            self.loading_changed.publish(True)  # the screens stop saying "no board open"
        opened = False
        try:
            async with self._busy("board"):
                snapshot = await self.backend.board_snapshot(board_id)
            # A card made after the fetch started may be missing from it: keep showing it.
            for made, card in self._made.values():
                if made > started and card.board_id == board_id and not snapshot.card(card.id):
                    snapshot.add_card(card)
            # ... and one removed after it started may still be in it: don't bring it back.
            for card_id in self._removed_since(started):
                if snapshot.card(card_id):
                    snapshot.remove_card(card_id)
            opened = True
        finally:
            self._fetch_done(started)
            self.board_loading -= 1
            if not opened and self.board_loading == 0 and self.snapshot is None:
                self.board_changed.publish(None)  # nothing is open or coming, however it ended: say so
        self.snapshot = snapshot
        self._drop_card_caches()
        self.board_changed.publish(self.snapshot)
        return self.snapshot

    def _drop_card_caches(self) -> None:
        """Forget everything cached per card and per board: the open board was reloaded or is gone."""
        self._comments.clear()
        self._checklists.clear()
        self._attachments.clear()
        self._drop_extras()
        self._custom_fields.clear()

    def _removed_since(self, started: int) -> list[str]:
        return [card_id for card_id, removed in self._removed.items() if removed > started]

    def _fetch_done(self, started: int) -> None:
        self._board_fetches.discard(started)
        # Only a fetch still under way can have missed a card or still hold a removed one.
        oldest = min(self._board_fetches, default=None)
        self._made = {card_id: (made, card) for card_id, (made, card) in self._made.items()
                      if oldest is not None and made > oldest}
        self._removed = {card_id: tick for card_id, tick in self._removed.items()
                         if oldest is not None and tick > oldest}

    async def load_work(self) -> WorkSnapshot:
        started = next(self._ticks)
        self._board_fetches.add(started)
        try:
            async with self._busy("work"):
                work = await self.backend.my_work()
            for card_id in self._removed_since(started):
                if work.card(card_id):
                    work.remove_card(card_id)
        finally:
            self._fetch_done(started)
        self.work = work
        self.work_changed.publish(self.work)
        return self.work

    @property
    def unread_count(self) -> int:
        return sum(n.unread for n in self.notifications or ())

    def unread_by_card(self) -> Counter[str]:
        """How many unread notifications each card has, by card id."""
        return Counter(n.card_id for n in self.notifications or () if n.unread and n.card_id)

    def unread_by_board(self) -> Counter[str]:
        return Counter(n.board_id for n in self.notifications or () if n.unread and n.board_id)

    async def load_notifications(self) -> list[Notification]:
        """Fetch the notifications; return the unread ones that arrived since the last fetch (none on the first)."""
        async with self._busy("notifications"):
            fetched = await self.backend.notifications()
        seen = None if self.notifications is None else {n.id for n in self.notifications}
        self.notifications = fetched
        self.notifications_changed.publish(fetched)
        return [n for n in fetched if n.unread and n.id not in seen] if seen is not None else []

    async def mark_read(self, notification: Notification) -> None:
        await self._mark_read([notification.id])

    async def mark_card_read(self, card_id: str) -> None:
        """Mark every unread notification about the card read, as opening the card on trello.com does."""
        await self._mark_read([n.id for n in self.notifications or () if n.unread and n.card_id == card_id])

    async def mark_all_read(self) -> None:
        async with self._busy("save"):
            await self.backend.mark_all_notifications_read()
        self._patch_read(lambda n: True)

    async def _mark_read(self, ids: list[str]) -> None:
        if not ids:
            return
        async with self._busy("save"):
            await self.backend.mark_notifications_read(ids)
        self._patch_read(lambda n: n.id in ids)

    def _patch_read(self, which: Callable[[Notification], bool]) -> None:
        self.notifications = [replace(n, unread=False) if which(n) else n for n in self.notifications or ()]
        self.notifications_changed.publish(self.notifications)

    def contexts(self) -> list[CardContext]:
        return [context for context in (self.snapshot, self.work) if context is not None]

    def context_for(self, card_id: str) -> CardContext | None:
        """The loaded snapshot that has this card, preferring the open board (it knows every member)."""
        return next((context for context in self.contexts() if context.card(card_id)), None)

    def find_card(self, card_id: str) -> Card | None:
        context = self.context_for(card_id)
        return context.card(card_id) if context else None

    @property
    def link_hosts(self) -> frozenset[str]:
        """The hosts whose URLs are Trello links: trello.com, and the backend's own, if it has any."""
        return getattr(self.backend, "link_hosts", links.TRELLO_HOSTS)

    def known_card(self, short_link: str) -> Card | None:
        """A loaded card whose URL has this short link (or whose id this is); no request is made."""
        hosts = self.link_hosts
        return next((card for context in self.contexts() for card in context.cards
                     if short_link in (card.id, links.short_link(card.url, hosts))), None)

    def known_board(self, short_link: str) -> Board | None:
        """The open board, or one of the cached or My work boards, with this short link (or id); no request is made."""
        boards = [self.snapshot.board] if self.snapshot else []
        boards += self._boards or []
        boards += list(self.work.boards.values()) if self.work else []
        hosts = self.link_hosts
        return next((b for b in boards if short_link in (b.id, links.short_link(b.url, hosts))), None)

    async def card_by_link(self, short_link: str) -> Card:
        """The card with this short link: a loaded one, else asked of the backend."""
        if card := self.known_card(short_link):
            return card
        async with self._busy("card"):
            return await self.backend.card(short_link)

    async def card_preview(self, short_link: str) -> CardPreview:
        """A card to show in a link's preview: from a loaded snapshot if one has it, else asked of the backend. What
        comes from the backend is not cached (asking again asks again), and no signal is fired, so no screen redraws.
        A loaded snapshot never holds archived cards, so an archived one always comes from the backend, marked."""
        if (card := self.known_card(short_link)) and (context := self.context_for(card.id)):
            return CardPreview(card, context.location(card), context.members)
        async with self._busy("preview"):
            return await self.backend.card_preview(short_link)

    async def board_by_link(self, short_link: str) -> Board:
        if board := self.known_board(short_link):
            return board
        async with self._busy("board"):
            return await self.backend.board(short_link)

    async def comments(self, card_id: str, refresh: bool = False) -> list[Comment]:
        if card_id not in self._comments or refresh:
            async with self._busy("comments"):
                self._comments[card_id] = await self.backend.comments(card_id)
        return self._comments[card_id]

    async def me(self) -> Member:
        """The logged-in member, to tell their reactions from other people's."""
        if self._me is None:
            self._me = self.work.me if self.work else await self.backend.me()
        return self._me

    @property
    def me_id(self) -> str:
        return self._me.id if self._me else ""

    async def toggle_reaction(self, card_id: str, comment: Comment, short_name: str, native: str) -> Comment:
        """React to the comment with the emoji, or take the member's reaction off if they've given it."""
        me = await self.me()
        async with self._busy("save"):
            if mine := comment.mine(short_name, me.id):
                await self.backend.remove_reaction(comment.id, mine.id)
                reactions = tuple(r for r in comment.reactions if r.id != mine.id)
            else:
                added = await self.backend.add_reaction(comment.id, short_name)
                # Fill in what the response may leave out, so the reaction counts as the member's.
                added = replace(added, member_id=added.member_id or me.id,
                                member_name=added.member_name or me.full_name,
                                short_name=added.short_name or short_name, native=added.native or native)
                reactions = (*comment.reactions, added)
        updated = replace(comment, reactions=reactions)
        if card_id in self._comments:
            self._comments[card_id] = [updated if c.id == comment.id else c for c in self._comments[card_id]]
        self.comments_changed.publish(card_id)
        return updated

    async def move_card(self, card: Card, list_id: str) -> Card:
        async with self._busy("save"):
            moved = await self.backend.move_card(card, list_id)
        self._replace(moved)
        return moved

    async def create_card(self, card_list: CardList, name: str, desc: str = "", draft: str = "") -> Card:
        """Make a card, with no members, at the bottom of the list, and show it if the list's board is open (unless
        a reload while it was being made has brought it already).

        `draft` is the id of the new-card draft it was written in: in use and marked sent meanwhile, dropped once the
        card is made, and kept if not (still marked sent if the outcome of this attempt, or an earlier one, is
        unknown), to be offered first by the list's next box."""
        if draft:
            self._card_drafts_in_use[draft] += 1
            was_sent = bool((before := self.drafts.get("card", draft)) and before.sent)
            self.drafts.mark_sent("card", draft, True)  # quitting before the answer keeps the mark
        try:
            async with self._busy("save"):
                card = await self.backend.create_card(card_list.id, name, desc)
        except BackendError as exc:
            if draft:
                self.drafts.mark_sent("card", draft, was_sent or exc.unsure)
                self._failed_card_drafts[card_list.id] = draft
            raise
        finally:
            if draft:
                self._release_card_draft(draft)
        if draft:
            self.save_draft("card", draft, "")
        if self._board_fetches:
            self._made[card.id] = (next(self._ticks), card)
        if self.snapshot and self.snapshot.board.id == card.board_id and not self.snapshot.card(card.id):
            self.snapshot.add_card(card)
            self.board_changed.publish(self.snapshot)
        return card

    async def add_comment(self, card_id: str, text: str) -> Comment:
        async with self._busy("save"):
            comment = await self.backend.add_comment(card_id, text)
        self._comments.setdefault(card_id, []).insert(0, comment)
        if card := self.find_card(card_id):
            self._replace(replace(card, comment_count=card.comment_count + 1))
        return comment

    async def archive_card(self, card: Card) -> Card:
        """Archive the card on Trello, and take it out of every loaded snapshot."""
        async with self._busy("save"):
            archived = await self.backend.archive_card(card)
        self._remove(card.id)
        return archived

    async def delete_card(self, card: Card) -> None:
        """Delete the card for good, and forget it: its cached details and its drafts, which could never be sent."""
        async with self._busy("save"):
            await self.backend.delete_card(card.id)
        self._remove(card.id)
        for cached in (self._comments, self._checklists, self._attachments):
            cached.pop(card.id, None)
        self._drop_extras(card.id)
        for kind in ("comment", "desc"):
            self.save_draft(kind, card.id, "")

    async def edit_comment(self, card_id: str, comment: Comment, text: str) -> Comment:
        """Change the text of one of the member's comments. The new text is what was sent: the reply's shape isn't
        in Trello's API reference."""
        async with self._busy("save"):
            await self.backend.edit_comment(card_id, comment.id, text)
        updated = replace(comment, text=text)
        if card_id in self._comments:
            self._comments[card_id] = [updated if c.id == comment.id else c for c in self._comments[card_id]]
        self.comments_changed.publish(card_id)
        return updated

    async def delete_comment(self, card_id: str, comment: Comment) -> None:
        async with self._busy("save"):
            await self.backend.delete_comment(card_id, comment.id)
        if card_id in self._comments:
            self._comments[card_id] = [c for c in self._comments[card_id] if c.id != comment.id]
        if card := self.find_card(card_id):
            self._replace(replace(card, comment_count=max(card.comment_count - 1, 0)))
        self.comments_changed.publish(card_id)

    async def card_actions(self, card_id: str) -> list[Action]:
        """The card's latest actions, newest first. Not cached."""
        async with self._busy("history"):
            return await self.backend.card_actions(card_id)

    async def board_actions(self, board_id: str) -> list[Action]:
        """The board's latest actions, newest first. Not cached."""
        async with self._busy("history"):
            return await self.backend.board_actions(board_id)

    async def search_cards(self, query: str) -> list[CardPreview]:
        """Cards on every board, archived ones too, matching what Trello's search makes of the query. Not cached."""
        async with self._busy("search"):
            return await self.backend.search_cards(query)

    async def set_description(self, card: Card, desc: str) -> Card:
        async with self._busy("save"):
            updated = await self.backend.set_description(card, desc)
        self._replace(updated)
        return updated

    def draft(self, kind: Kind, card_id: str) -> Draft | None:
        return self.drafts.get(kind, card_id)

    def save_draft(self, kind: Kind, card_id: str, text: str, base: str = "") -> None:
        """Keep unsent text (blank text drops the draft) and tell the views, which mark cards with a draft. The
        id is the card's, or for a new card its draft's (`<list id>/<token>`)."""
        if self.drafts.set(kind, card_id, text, base):
            self.drafts_changed.publish(card_id)

    # Each new card's box has a draft of its own, `<list id>/<token>`, from the moment it opens until Trello has made
    # the card. A draft is in use while a box has it open or its card is being sent, and is offered to the next box
    # on the list only when it isn't.

    @contextmanager
    def new_card_box(self, list_id: str) -> Iterator[NewCardDraft]:
        """The draft for a new card's box on the list, in use until the box is done: the list's draft that failed
        last, else its oldest, not in use, or a new one."""
        free = self.new_card_drafts(list_id)
        if (failed := self._failed_card_drafts.get(list_id)) in free:
            free.remove(failed)
            free.insert(0, failed)
        card_id = free[0] if free else new_card_id(list_id)
        self._card_drafts_in_use[card_id] += 1
        try:
            yield NewCardDraft(card_id, self.drafts.get("card", card_id), len(free))
        finally:
            self._release_card_draft(card_id)

    def new_card_drafts(self, list_id: str) -> list[str]:
        """The ids of the list's new-card drafts that no box has open and aren't being sent, oldest first."""
        return [card_id for card_id in self.drafts.ids("card", f"{list_id}/") if not self._card_drafts_in_use[card_id]]

    def lists_with_card_drafts(self) -> set[str]:
        return {card_id.partition("/")[0] for card_id in self.drafts.ids("card", "")}

    def _release_card_draft(self, card_id: str) -> None:
        self._card_drafts_in_use[card_id] -= 1
        if not self._card_drafts_in_use[card_id]:
            del self._card_drafts_in_use[card_id]

    def has_checklists(self, card_id: str) -> bool:
        """Whether the card's checklists are loaded and there is at least one (perhaps with no items yet)."""
        return bool(self._checklists.get(card_id))

    async def checklists(self, card_id: str, refresh: bool = False) -> list[Checklist]:
        if card_id not in self._checklists or refresh:
            async with self._busy("checklists"):
                self._checklists[card_id] = await self.backend.checklists(card_id)
        return self._checklists[card_id]

    async def toggle_check_item(self, card_id: str, item: CheckItem) -> CheckItem:
        """Tick the item, or untick it if it's ticked."""
        async with self._busy("save"):
            updated = await self.backend.set_check_item(card_id, item, not item.checked)
        self._patch_checklists(card_id, lambda checklists: [
            c.with_item(updated) if any(i.id == item.id for i in c.items) else c for c in checklists])
        return updated

    async def add_check_item(self, card_id: str, checklist_id: str, name: str) -> CheckItem:
        async with self._busy("save"):
            item = await self.backend.add_check_item(checklist_id, name)
        self._patch_checklists(card_id, lambda checklists: [
            c.with_item(item) if c.id == checklist_id else c for c in checklists])
        return item

    async def create_checklist(self, card_id: str, name: str) -> Checklist:
        async with self._busy("save"):
            checklist = await self.backend.create_checklist(card_id, name)
        self._patch_checklists(card_id, lambda checklists: [*checklists, checklist])
        return checklist

    def _find_item(self, card_id: str, item: CheckItem) -> tuple[Checklist, CheckItem]:
        """The checklist holding the item, and the item as it is now, from the cache; raises BackendError if it isn't
        there (the checklists were dropped meanwhile)."""
        for checklist in self._checklists.get(card_id, []):
            if found := next((i for i in checklist.items if i.id == item.id), None):
                return checklist, found
        raise BackendError("That checklist item is gone")

    def _item_replaced(self, card_id: str, updated: CheckItem) -> None:
        self._patch_checklists(card_id, lambda checklists: [
            c.with_item(updated).in_order() if any(i.id == updated.id for i in c.items) else c for c in checklists])

    async def _update_check_item(self, card_id: str, item: CheckItem, **changes) -> CheckItem:
        async with self._busy("save"):
            updated = await self.backend.update_check_item(card_id, item, **changes)
        self._item_replaced(card_id, updated)
        return updated

    async def rename_check_item(self, card_id: str, item: CheckItem, name: str) -> CheckItem:
        return await self._update_check_item(card_id, item, name=name)

    async def set_check_item_due(self, card_id: str, item: CheckItem, due: datetime | None) -> CheckItem:
        return await self._update_check_item(card_id, item, due=due)

    async def set_check_item_member(self, card_id: str, item: CheckItem, member_id: str | None) -> CheckItem:
        return await self._update_check_item(card_id, item, member_id=member_id)

    async def move_check_item(self, card_id: str, item: CheckItem, where: str) -> CheckItem | None:
        """Move the item one place `up` or `down` its checklist, or to the `top` or `bottom`; None if it is there
        already. Moves queue, and each acts on the order the one before left."""
        async with self._card_turn(item.id):
            checklist, item = self._find_item(card_id, item)
            pos = new_position(checklist.items, item.id, where)
            if pos is None:
                return None
            return await self._update_check_item(card_id, item, pos=pos)

    async def delete_check_item(self, card_id: str, item: CheckItem) -> None:
        async with self._busy("save"):
            await self.backend.delete_check_item(card_id, item.id)
        self._patch_checklists(card_id, lambda checklists: [c.without_item(item.id) for c in checklists])

    async def rename_checklist(self, card_id: str, checklist: Checklist, name: str) -> Checklist:
        return await self._update_checklist(card_id, checklist, name=name)

    async def move_checklist(self, card_id: str, checklist: Checklist, where: str) -> Checklist | None:
        """Move the checklist one place `up` or `down` the card, or to the `top` or `bottom`; None if it is there
        already."""
        async with self._card_turn(checklist.id):
            current = next((c for c in self._checklists.get(card_id, []) if c.id == checklist.id), None)
            if current is None:
                raise BackendError("That checklist is gone")
            pos = new_position(self._checklists[card_id], current.id, where)
            if pos is None:
                return None
            return await self._update_checklist(card_id, current, pos=pos)

    async def _update_checklist(self, card_id: str, checklist: Checklist, **changes) -> Checklist:
        async with self._busy("save"):
            updated = await self.backend.update_checklist(checklist, **changes)
        self._patch_checklists(card_id, lambda checklists: sorted(
            (updated if c.id == updated.id else c for c in checklists), key=lambda c: c.pos))
        return updated

    async def delete_checklist(self, card_id: str, checklist: Checklist) -> None:
        async with self._busy("save"):
            await self.backend.delete_checklist(checklist.id)
        self._patch_checklists(card_id, lambda checklists: [c for c in checklists if c.id != checklist.id])

    def _patch_checklists(self, card_id: str, change: Callable[[list[Checklist]], list[Checklist]]) -> None:
        """Apply `change` to the card's cached checklists, if they are loaded, and bring its ☑ badge in line."""
        if card_id not in self._checklists:
            return  # the next look fetches them whole
        self._checklists[card_id] = change(self._checklists[card_id])
        if card := self.find_card(card_id):
            self._replace(replace(card, checklist=checklist_badge(self._checklists[card_id])))

    def cached_attachments(self, card_id: str) -> list[Attachment]:
        """The card's attachments if they are loaded, else none; no request."""
        return self._attachments.get(card_id, [])

    def has_attachments(self, card_id: str) -> bool:
        return bool(self._attachments.get(card_id))

    async def attachments(self, card_id: str, refresh: bool = False) -> list[Attachment]:
        if card_id not in self._attachments or refresh:
            async with self._busy("attachments"):
                self._attachments[card_id] = await self.backend.attachments(card_id)
        return self._attachments[card_id]

    async def attach_file(self, card_id: str, path: Path) -> Attachment:
        async with self._busy("save"):
            attachment = await self.backend.attach_file(card_id, path)
        self._added_attachment(card_id, attachment)
        return attachment

    async def attach_link(self, card_id: str, url: str, name: str = "") -> Attachment:
        async with self._busy("save"):
            attachment = await self.backend.attach_link(card_id, url, name)
        self._added_attachment(card_id, attachment)
        return attachment

    def _added_attachment(self, card_id: str, attachment: Attachment) -> None:
        """Add it to the cached list, if loaded, and bring the card's 📎 badge in line."""
        if card_id in self._attachments:
            self._attachments[card_id] = [*self._attachments[card_id], attachment]
        if card := self.find_card(card_id):
            count = len(self._attachments[card_id]) if card_id in self._attachments else card.attachment_count + 1
            self._replace(replace(card, attachment_count=count))

    def cached_extras(self, card_id: str) -> CardExtras | None:
        """The card's stickers and field values if they are loaded; no request."""
        return self._extras.get(card_id)

    async def card_extras(self, card_id: str, refresh: bool = False) -> CardExtras:
        """The card's stickers and field values, from the cache or else from Trello. A reply to a fetch that a save
        or a drop overtook may predate it, so it isn't kept: the extras are fetched again (or taken from the cache,
        patched by the save), unless the card is no longer loaded (deleted, or its board closed), when the reply is
        returned as it is. Overtaken every time, it's the cache if there is one, else the last reply, not kept."""
        extras = None
        for _ in range(self.EXTRAS_TRIES):
            if card_id in self._extras and not refresh:
                return self._extras[card_id]
            generation = self._extras_generation(card_id)
            async with self._busy("extras"):
                extras = await self.backend.card_extras(card_id)
            if generation == self._extras_generation(card_id):
                self._extras[card_id] = extras
                return extras
            if self.find_card(card_id) is None:
                return extras  # nowhere to show them, and Trello may not have the card: don't ask again
        if card_id in self._extras:
            return self._extras[card_id]
        assert extras is not None
        return extras

    def _extras_generation(self, card_id: str) -> int:
        return self._extras_gen.get(card_id, self._extras_dropped)

    def _bump_extras(self, card_id: str) -> None:
        self._extras_tick += 1
        self._extras_gen[card_id] = self._extras_tick

    def _drop_extras(self, card_id: str | None = None) -> None:
        """Forget the card's cached extras, or every card's, and overtake the fetches under way for them."""
        if card_id is None:
            self._extras.clear()
            self._extras_gen.clear()
            self._extras_tick += 1
            self._extras_dropped = self._extras_tick
        else:
            self._extras.pop(card_id, None)
            self._bump_extras(card_id)

    async def custom_fields(self, board_id: str) -> list[CustomField]:
        """The board's custom field definitions, by position; asked of Trello once per board (until it is reloaded)."""
        if board_id not in self._custom_fields:
            async with self._busy("extras"):
                self._custom_fields[board_id] = await self.backend.custom_fields(board_id)
        return self._custom_fields[board_id]

    async def set_custom_field(self, card_id: str, field: CustomField, value: FieldValue | None) -> None:
        """Set the card's value for the field, or clear it (None)."""
        async with self._busy("save"):
            await self.backend.set_custom_field(card_id, field, value)

        def patch(extras: CardExtras) -> CardExtras:
            kept = tuple(v for v in extras.fields if v.field_id != field.id)
            return replace(extras, fields=(*kept, replace(value, field_id=field.id)) if value else kept)

        self._patch_extras(card_id, patch)

    async def add_sticker(self, card_id: str, image: str) -> Sticker:
        """Put a sticker on the card, spread along it so that stickers don't pile up on one another."""
        count = len((await self.card_extras(card_id)).stickers)
        async with self._busy("save"):
            sticker = await self.backend.add_sticker(card_id, image, left=-60 + (count * 40) % 161, z_index=count + 1)
        self._patch_extras(card_id, lambda extras: replace(
            extras, stickers=(*(s for s in extras.stickers if s.id != sticker.id), sticker)))  # once, if fetched too
        return sticker

    async def remove_sticker(self, card_id: str, sticker: Sticker) -> None:
        async with self._busy("save"):
            await self.backend.remove_sticker(card_id, sticker.id)
        self._patch_extras(card_id, lambda extras: replace(
            extras, stickers=tuple(s for s in extras.stickers if s.id != sticker.id)))

    def _patch_extras(self, card_id: str, change: Callable[[CardExtras], CardExtras]) -> None:
        """After a save: apply `change` to the card's cached extras as they are now, and overtake the fetches under
        way. If they aren't cached (never loaded, or dropped by a board reload meanwhile), leave it to the next look
        to fetch them whole; a pane showing the card is told either way, so it looks again."""
        self._bump_extras(card_id)
        if card_id in self._extras:
            self._extras[card_id] = change(self._extras[card_id])
        self.extras_changed.publish(card_id)

    async def delete_attachment(self, card_id: str, attachment: Attachment) -> None:
        async with self._busy("save"):
            await self.backend.delete_attachment(card_id, attachment.id)
        if card_id in self._attachments:
            self._attachments[card_id] = [a for a in self._attachments[card_id] if a.id != attachment.id]
        if card := self.find_card(card_id):
            count = len(self._attachments[card_id]) if card_id in self._attachments else card.attachment_count - 1
            self._replace(replace(card, attachment_count=max(count, 0)))

    async def rename_attachment(self, card_id: str, attachment: Attachment, name: str) -> Attachment:
        async with self._busy("save"):
            renamed = await self.backend.rename_attachment(card_id, attachment, name)
        if card_id in self._attachments:
            self._attachments[card_id] = [renamed if a.id == attachment.id else a for a in self._attachments[card_id]]
        if card := self.find_card(card_id):
            self._replace(card)  # the card pane lists its attachments: have it redraw
        return renamed

    async def download_attachment(self, card_id: str, attachment: Attachment, dest: Path) -> None:
        """Save an upload to `dest`. Once Trello has refused (`DownloadRefused`) it won't be asked again this
        session: `downloads_refused` is set, and the caller says how to save from the browser instead."""
        try:
            async with self._busy("download"):
                await self.backend.download_attachment(card_id, attachment, dest)
        except DownloadRefused:
            self.downloads_refused = True
            raise

    async def labels(self, board_id: str) -> list[Label]:
        """A board's labels, sorted by name."""
        if self.snapshot and self.snapshot.board.id == board_id:
            labels = self.snapshot.labels
        else:
            if board_id not in self._labels:
                async with self._busy("labels"):
                    self._labels[board_id] = await self.backend.labels(board_id)
            labels = self._labels[board_id]
        return sorted(labels, key=lambda label: (label.name or label.color or "").lower())

    async def members(self, board_id: str) -> list[Member]:
        """A board's members, for @mentions."""
        if self.snapshot and self.snapshot.board.id == board_id:
            return list(self.snapshot.members.values())
        if board_id not in self._members:
            async with self._busy("members"):
                self._members[board_id] = await self.backend.members(board_id)
        return self._members[board_id]

    async def toggle_label(self, card: Card, label: Label) -> Card:
        """Add the label to the card, or take it off if it's there."""
        async with self._busy("save"):
            if any(lb.id == label.id for lb in card.labels):
                updated = await self.backend.remove_label(card, label)
            else:
                updated = await self.backend.add_label(card, label)
        self._replace(updated)
        return updated

    @asynccontextmanager
    async def _card_turn(self, card_id: str) -> AsyncIterator[_CardTurn]:
        """Wait for this card's turn at a membership or watch change. The queue goes once nobody holds or waits for
        it, so a later change starts from the card it's given."""
        turn = self._card_turns.setdefault(card_id, _CardTurn(asyncio.Lock()))
        turn.users += 1
        try:
            async with turn.lock:
                yield turn
        finally:
            turn.users -= 1
            if turn.users <= 0 and self._card_turns.get(card_id) is turn:
                del self._card_turns[card_id]

    def _current(self, card: Card, turn: _CardTurn) -> Card:
        """The card as the last change left it: the stored one, else (it's in no snapshot: opened from a notification
        or a link, or a queued leave just dropped it from my work) the last queued change's result, else the
        caller's."""
        return self.find_card(card.id) or turn.last or card

    async def toggle_member(self, card: Card, member: Member) -> Card:
        """Put the member on the card, or take them off if they're on it. Changes queue, and each acts on the card as
        the one before left it."""
        me = await self.me()  # so my work can follow your own membership
        async with self._card_turn(card.id) as turn:
            card = self._current(card, turn)
            async with self._busy("save"):
                if member.id in card.member_ids:
                    updated = await self.backend.remove_member(card, member.id)
                else:
                    updated = await self.backend.add_member(card, member.id)
            turn.last = updated
            left = self._track_membership(updated, me)
            self._replace(updated)
            if left:
                self.work_changed.publish(self.work)
        return updated

    async def join_or_leave(self, card: Card) -> Card:
        """Put the logged-in member on the card, or take them off."""
        return await self.toggle_member(card, await self.me())

    async def toggle_watching(self, card: Card) -> Card:
        """Watch the card, or stop watching it (the logged-in member's watch)."""
        async with self._card_turn(card.id) as turn:
            card = self._current(card, turn)
            async with self._busy("save"):
                updated = await self.backend.set_watching(card, not card.subscribed)
            turn.last = updated
            self._replace(updated)
        return updated

    async def set_due(self, card: Card, due: datetime | None) -> Card:
        async with self._busy("save"):
            updated = await self.backend.set_due(card, due)
        self._replace(updated)
        return updated

    async def set_start(self, card: Card, start: datetime | None) -> Card:
        async with self._busy("save"):
            updated = await self.backend.set_start(card, start)
        self._replace(updated)
        return updated

    async def toggle_vote(self, card: Card) -> Card:
        """Vote for the card, or take your vote back. Changes queue, as watching does."""
        me = await self.me()
        async with self._card_turn(card.id) as turn:
            card = self._current(card, turn)
            async with self._busy("save"):
                if card.voted:
                    updated = await self.backend.remove_vote(card, me.id)
                else:
                    updated = await self.backend.add_vote(card, me.id)
            turn.last = updated
            self._replace(updated)
        return updated

    async def toggle_due_complete(self, card: Card) -> Card:
        """Tick the card's due date as complete, or untick it. Changes queue, as watching does."""
        async with self._card_turn(card.id) as turn:
            card = self._current(card, turn)
            async with self._busy("save"):
                updated = await self.backend.set_due_complete(card, not card.due_complete)
            turn.last = updated
            self._replace(updated)
        return updated

    async def set_cover(self, card: Card, *, color: str | None = None, attachment_id: str | None = None) -> Card:
        async with self._busy("save"):
            updated = await self.backend.set_cover(card, color=color, attachment_id=attachment_id)
        self._replace(updated)
        return updated

    async def remove_cover(self, card: Card) -> Card:
        """Take the cover off. The card is as Trello sends it back: if that still has a cover, so does the card."""
        async with self._busy("save"):
            updated = await self.backend.remove_cover(card)
        self._replace(updated)
        return updated

    async def rename_card(self, card: Card, name: str) -> Card:
        async with self._busy("save"):
            updated = await self.backend.rename_card(card, name)
        self._replace(updated)
        return updated

    def list_order(self, card: Card) -> list[Card] | None:
        """The card's list in Trello's order, if the open board is the card's board; else None."""
        if self.snapshot and self.snapshot.board.id == card.board_id:
            return self.snapshot.cards_in(card.list_id)
        return None

    async def reorder_card(self, card: Card, where: str,
                           visible: Callable[[list[Card]], list[Card]] | None = None) -> Card | None:
        """Move the card one place `up` or `down` its list, or to the `top` or `bottom`; None if it is there
        already. With `visible` (given the list, the cards the view shows), up and down pass one of those cards and
        none the user can't see; top and bottom are the list's own. Moves queue, and each acts on the order the one
        before left."""
        async with self._card_turn(card.id) as turn:
            card = self._current(card, turn)
            order = self.list_order(card) or []
            shown = None if visible is None else {c.id for c in visible(order)}
            pos = new_position(order, card.id, where, shown)
            if pos is None:
                return None
            async with self._busy("save"):
                updated = await self.backend.move_card(card, card.list_id, pos)
            turn.last = updated
            self._replace(updated)
        return updated

    async def move_card_to_board(self, card: Card, board_id: str, list_id: str, board: Board | None = None,
                                 card_list: CardList | None = None) -> Card:
        """Move the card to the top of a list on another board (or this one), and show it where it is now: it leaves
        the open board unless that is its new one, and my work has it in its new place if you are on it (`board` and
        `card_list`, if given, are added to my work when it doesn't know them yet)."""
        async with self._busy("save"):
            moved = await self.backend.move_card_to_board(card, board_id, list_id)
        self._made.pop(card.id, None)
        if self.snapshot and self.snapshot.board.id == moved.board_id:
            self._removed.pop(moved.id, None)
            if self._board_fetches:
                self._made[moved.id] = (next(self._ticks), moved)
            if self.snapshot.card(moved.id):
                self.snapshot.replace_card(moved)
            else:
                self.snapshot.add_card(moved)
            self.board_changed.publish(self.snapshot)
        elif self.snapshot and self.snapshot.card(card.id):
            if self._board_fetches:
                self._removed[card.id] = next(self._ticks)  # a reload under way may still have it on the old board
            self.snapshot.remove_card(card.id)
            self.board_changed.publish(self.snapshot)
        if self.work:
            here = self.work.me.id in moved.member_ids and (
                moved.list_id in self.work.lists or (card_list is not None and board is not None))
            if here and card_list and moved.list_id not in self.work.lists:
                self.work.lists[moved.list_id] = card_list
            if here and board and moved.board_id not in self.work.boards:
                self.work.boards[moved.board_id] = board
            if here and self.work.card(moved.id):
                self.work.replace_card(moved)
                self.work_changed.publish(self.work)
            elif here:
                self.work.add_card(moved)
                self.work_changed.publish(self.work)
            elif self.work.card(moved.id):
                self.work.remove_card(moved.id)
                self.work_changed.publish(self.work)
        return moved

    async def copy_card(self, card: Card, card_list: CardList, name: str, pos: str = "top") -> Card:
        """Copy the card, but for its comments, to `card_list` under `name`, and show the copy if its board is open
        (unless a reload while it was being made has brought it already), and in my work if you are on it."""
        async with self._busy("save"):
            copy = await self.backend.copy_card(card, card_list.id, name, pos)
        if self._board_fetches:
            self._made[copy.id] = (next(self._ticks), copy)
        if self.snapshot and self.snapshot.board.id == copy.board_id and not self.snapshot.card(copy.id):
            self.snapshot.add_card(copy)
            self.board_changed.publish(self.snapshot)
        if (self.work and self.work.me.id in copy.member_ids and copy.list_id in self.work.lists
                and not self.work.card(copy.id)):
            self.work.add_card(copy)
            self.work_changed.publish(self.work)
        return copy

    def list_in_order(self, card_list: CardList) -> CardList:
        """The list as the open board (else my work) has it now, else as given."""
        if self.snapshot and (found := next((lst for lst in self.snapshot.lists if lst.id == card_list.id), None)):
            return found
        return self.work.lists.get(card_list.id, card_list) if self.work else card_list

    async def create_list(self, board_id: str, name: str, after: CardList | None = None) -> CardList:
        """Make a list just after `after` (at the end if it is last, or there is none)."""
        pos = "bottom"
        if self.snapshot and self.snapshot.board.id == board_id:
            pos = position_after(self.snapshot.lists, after.id if after else None)
        async with self._busy("save"):
            card_list = await self.backend.create_list(board_id, name, pos)
        self._list_replaced(card_list)
        return card_list

    async def rename_list(self, card_list: CardList, name: str) -> CardList:
        async with self._card_turn(card_list.id):
            async with self._busy("save"):
                updated = await self.backend.rename_list(self.list_in_order(card_list), name)
            self._list_replaced(updated)
        return updated

    async def reorder_list(self, card_list: CardList, where: str) -> CardList | None:
        """Move the list one place `up` (towards the start) or `down`, or to the `first` or `last`; None if it is
        there already. Moves queue, and each acts on the order the one before left."""
        async with self._card_turn(card_list.id):
            card_list = self.list_in_order(card_list)
            order = self.snapshot.lists if self.snapshot and self.snapshot.board.id == card_list.board_id else []
            pos = new_position(order, card_list.id, {"first": "top", "last": "bottom"}.get(where, where))
            if pos is None:
                return None
            async with self._busy("save"):
                updated = await self.backend.move_list(card_list, pos)
            self._list_replaced(updated)
        return updated

    async def archive_list(self, card_list: CardList) -> CardList:
        """Archive the list, and take it and its cards out of every loaded snapshot."""
        async with self._busy("save"):
            archived = await self.backend.archive_list(card_list)
        if self.snapshot and any(lst.id == card_list.id for lst in self.snapshot.lists):
            self.snapshot.remove_list(card_list.id)
            self.board_changed.publish(self.snapshot)
        if self.work and card_list.id in self.work.lists:
            del self.work.lists[card_list.id]
            self.work.cards = [c for c in self.work.cards if c.list_id != card_list.id]
            self.work_changed.publish(self.work)
        return archived

    def _list_replaced(self, card_list: CardList) -> None:
        """Patch the list (new, renamed or moved) into the open board and my work, and tell their screens."""
        if self.snapshot and self.snapshot.board.id == card_list.board_id:
            if any(lst.id == card_list.id for lst in self.snapshot.lists):
                self.snapshot.replace_list(card_list)
            else:
                self.snapshot.add_list(card_list)
            self.board_changed.publish(self.snapshot)
        if self.work and (card_list.id in self.work.lists or card_list.board_id in self.work.boards):
            self.work.lists[card_list.id] = card_list
            self.work_changed.publish(self.work)

    async def create_board(self, name: str) -> Board:
        async with self._busy("save"):
            board = await self.backend.create_board(name)
        if self._boards is not None:
            self._boards = sort_boards([*self._boards, board])
        return board

    async def close_board(self, board: Board) -> None:
        """Close the board on Trello and drop it from the board list and my work. If it is the open board, nothing
        is open any more: `board_changed` is published with None."""
        async with self._busy("save"):
            await self.backend.close_board(board.id)
        if self._boards is not None:
            self._boards = [b for b in self._boards if b.id != board.id]
        self.closed_boards.add(board.id)
        self._labels.pop(board.id, None)
        self._members.pop(board.id, None)
        if self.work:
            self.work.remove_board(board.id)
            self.work_changed.publish(self.work)
        if self.snapshot and self.snapshot.board.id == board.id:
            self.snapshot = None
            self._drop_card_caches()
            self.board_changed.publish(None)

    async def toggle_star(self, board: Board) -> Board:
        """Star the board, or unstar it, for the logged-in member."""
        async with self._busy("save"):
            updated = await self.backend.set_starred(board, not board.starred)
        if self._boards is not None:
            self._boards = sort_boards(updated if b.id == updated.id else b for b in self._boards)
        if self.snapshot and self.snapshot.board.id == updated.id:
            self.snapshot.board = updated
            self.board_changed.publish(self.snapshot)
        if self.work and updated.id in self.work.boards:
            self.work.boards[updated.id] = updated
            self.work_changed.publish(self.work)
        return updated

    async def toggle_board_watching(self, board: Board) -> Board:
        """Watch the board, or stop watching it, for the logged-in member."""
        async with self._busy("save"):
            updated = await self.backend.set_board_watching(board, not board.subscribed)
        if self._boards is not None:
            self._boards = sort_boards(updated if b.id == updated.id else b for b in self._boards)
        if self.snapshot and self.snapshot.board.id == updated.id:
            self.snapshot.board = updated
            self.board_changed.publish(self.snapshot)
        if self.work and updated.id in self.work.boards:
            self.work.boards[updated.id] = updated
            self.work_changed.publish(self.work)
        return updated

    async def toggle_list_watching(self, card_list: CardList) -> CardList:
        """Watch the list, or stop watching it, for the logged-in member."""
        async with self._card_turn(card_list.id):
            current = self.list_in_order(card_list)
            async with self._busy("save"):
                updated = await self.backend.set_list_watching(current, not current.subscribed)
            self._list_replaced(updated)
        return updated

    async def archived_cards(self, board_id: str) -> list[Card]:
        """A board's archived cards, most recently active first. Not cached."""
        async with self._busy("archived"):
            return await self.backend.archived_cards(board_id)

    async def restore_card(self, card: Card) -> Card:
        """Take the card out of the archive and show it where it belongs (unless a reload while it was being restored
        has brought it already)."""
        async with self._busy("save"):
            restored = await self.backend.restore_card(card)
        self._removed.pop(restored.id, None)
        if self._board_fetches:
            self._made[restored.id] = (next(self._ticks), restored)
        if (self.snapshot and self.snapshot.board.id == restored.board_id and not self.snapshot.card(restored.id)
                and any(lst.id == restored.list_id for lst in self.snapshot.lists)):
            self.snapshot.add_card(restored)
            self.board_changed.publish(self.snapshot)
        if (self.work and self.work.me.id in restored.member_ids and not self.work.card(restored.id)
                and restored.list_id in self.work.lists):
            self.work.add_card(restored)
            self.work_changed.publish(self.work)
        return restored

    async def create_label(self, card: Card, name: str) -> Card:
        """Make a new label on the card's board and put it on the card."""
        existing = await self.labels(card.board_id)
        used = {label.color for label in existing}
        color = next((c for c in LABEL_COLOURS if c not in used), LABEL_COLOURS[len(existing) % len(LABEL_COLOURS)])
        async with self._busy("save"):
            label = await self.backend.create_label(card.board_id, name, color)
        if self.snapshot and self.snapshot.board.id == card.board_id:
            if label not in self.snapshot.labels:
                self.snapshot.labels.append(label)
        elif card.board_id in self._labels:
            self._labels[card.board_id].append(label)
        return await self.toggle_label(card, label)

    async def edit_label(self, board_id: str, label: Label, *, name: str | None = None,
                         color: str | None = UNSET) -> Label:
        """Rename the label, or change its colour (None for no colour), and show it so on every card that has it."""
        async with self._busy("save"):
            updated = await self.backend.update_label(label, name=name, color=color)
        self._labelled(board_id, label.id, updated)
        return updated

    async def delete_label(self, board_id: str, label: Label) -> None:
        """Delete the label from the board; it comes off every card there."""
        async with self._busy("save"):
            await self.backend.delete_label(label.id)
        self._labelled(board_id, label.id, None)

    def _labelled(self, board_id: str, label_id: str, new: Label | None) -> None:
        """Replace the label (by id) with `new`, or drop it, in the board's label lists and on every card of the open
        board and my work that has it; one signal for each."""
        def patch(labels):
            return type(labels)(new if new and lb.id == label_id else lb for lb in labels if new or lb.id != label_id)

        def patch_card(card: Card) -> Card:
            return replace(card, labels=patch(card.labels)) if any(lb.id == label_id for lb in card.labels) else card

        if self.snapshot and self.snapshot.board.id == board_id:
            self.snapshot.labels = patch(self.snapshot.labels)
            self.snapshot.cards = [patch_card(c) for c in self.snapshot.cards]
            self.board_changed.publish(self.snapshot)
        elif board_id in self._labels:
            self._labels[board_id] = patch(self._labels[board_id])
        if self.work and any(lb.id == label_id for c in self.work.cards for lb in c.labels):
            self.work.cards = [patch_card(c) for c in self.work.cards]
            self.work_changed.publish(self.work)
        for card_id, (made, card) in list(self._made.items()):
            self._made[card_id] = (made, patch_card(card))

    def _remove(self, card_id: str) -> None:
        """Take the card out of every loaded snapshot that has it, and tell their screens: the counterpart of
        `_replace`."""
        self._made.pop(card_id, None)  # a reload under way mustn't put it back
        if self._board_fetches:
            self._removed[card_id] = next(self._ticks)
        if self.snapshot and self.snapshot.card(card_id):
            self.snapshot.remove_card(card_id)
            self.board_changed.publish(self.snapshot)
        if self.work and self.work.card(card_id):
            self.work.remove_card(card_id)
            self.work_changed.publish(self.work)

    def _track_membership(self, card: Card, me: Member) -> bool:
        """Keep my work to the cards you're on: drop one you've left, add one you've joined (if my work knows its
        list). Unlike `_remove`, the card stays on the open board. Publishes nothing; returns whether a card was
        dropped, since `_replace` tells the screens about one that was added."""
        if not self.work:
            return False  # not loaded yet: its first load asks Trello
        if me.id not in card.member_ids and self.work.card(card.id):
            self.work.remove_card(card.id)
            return True
        if me.id in card.member_ids and not self.work.card(card.id) and card.list_id in self.work.lists:
            self.work.add_card(card)
        return False

    def _replace(self, card: Card) -> None:
        """Patch the card into every loaded snapshot that has it, and tell their screens."""
        if card.id in self._made:  # a reload that missed it shows it as it is now
            self._made[card.id] = (self._made[card.id][0], card)
        if self.snapshot and self.snapshot.card(card.id):
            self.snapshot.replace_card(card)
            self.board_changed.publish(self.snapshot)
        if self.work and self.work.card(card.id):
            self.work.replace_card(card)
            self.work_changed.publish(self.work)
