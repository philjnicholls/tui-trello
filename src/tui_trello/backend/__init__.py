"""Data backends.

A backend is anything that implements :class:`Backend`. Screens never talk to a backend directly; they go through
:class:`tui_trello.store.Store`, which caches board snapshots and broadcasts changes.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from tui_trello.models import (
    Action,
    Attachment,
    Board,
    BoardSnapshot,
    Card,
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
    Reaction,
    Sticker,
    WorkSnapshot,
)

# What a refused vote says: Trello answers a board without the Voting Power-Up with an error that doesn't say so.
VOTE_REFUSED = ("Trello refused the vote: voting may be off on this board (the Voting Power-Up). "
                "Trello said: {}")

ACTIONS_LIMIT = 50  # how many of a card's or board's latest actions the history shows


class _Unset:
    """The type of `UNSET`."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _Unset()  # "leave it as it is", where None means "clear it" (a due date, a colour)


class BackendError(Exception):
    """A backend call failed; the message is fit to show the user. `unsure` if the request may have reached the
    service and done its work all the same (a timeout or dropped connection after sending, a gateway error)."""

    def __init__(self, message: str, *, unsure: bool = False) -> None:
        super().__init__(message)
        self.unsure = unsure


class DownloadRefused(BackendError):
    """Trello answered a download with 401 or 403: it doesn't let the app's login fetch uploaded files."""


class Backend(Protocol):
    async def me(self) -> Member: ...

    async def boards(self) -> list[Board]: ...

    async def board_snapshot(self, board_id: str) -> BoardSnapshot: ...

    async def card(self, card_id: str) -> Card: ...  # an id or a short link

    async def board(self, board_id: str) -> Board: ...  # likewise

    async def card_preview(self, card_id: str) -> CardPreview: ...  # likewise; archived cards too

    async def my_work(self) -> WorkSnapshot: ...

    async def comments(self, card_id: str) -> list[Comment]: ...

    # `pos` is "top", "bottom" or a number written as text
    async def move_card(self, card: Card, list_id: str, pos: str = "top") -> Card: ...

    async def move_card_to_board(self, card: Card, board_id: str, list_id: str, pos: str = "top") -> Card: ...

    async def copy_card(self, card: Card, list_id: str, name: str, pos: str = "top") -> Card: ...  # not comments

    async def create_card(self, list_id: str, name: str, desc: str = "", *, pos: str = "bottom") -> Card: ...

    async def archive_card(self, card: Card) -> Card: ...  # the card as Trello now has it, `closed`

    async def delete_card(self, card_id: str) -> None: ...  # for good

    async def lists(self, board_id: str) -> list[CardList]: ...  # open lists, by pos

    async def create_list(self, board_id: str, name: str, pos: str = "bottom") -> CardList: ...

    async def rename_list(self, card_list: CardList, name: str) -> CardList: ...

    async def archive_list(self, card_list: CardList) -> CardList: ...  # its cards leave the board with it

    async def move_list(self, card_list: CardList, pos: str) -> CardList: ...

    async def create_board(self, name: str) -> Board: ...

    async def close_board(self, board_id: str) -> None: ...  # trello.com can reopen it

    async def set_starred(self, board: Board, starred: bool) -> Board: ...  # the logged-in member's star

    async def set_board_watching(self, board: Board, watching: bool) -> Board: ...  # the logged-in member's watch

    async def set_list_watching(self, card_list: CardList, watching: bool) -> CardList: ...  # likewise

    async def add_comment(self, card_id: str, text: str) -> Comment: ...

    async def edit_comment(self, card_id: str, comment_id: str, text: str) -> None: ...

    async def delete_comment(self, card_id: str, comment_id: str) -> None: ...

    async def search_cards(self, query: str) -> list[CardPreview]: ...  # open and archived cards, every board

    async def set_description(self, card: Card, desc: str) -> Card: ...

    async def add_reaction(self, comment_id: str, short_name: str) -> Reaction: ...

    async def remove_reaction(self, comment_id: str, reaction_id: str) -> None: ...

    async def labels(self, board_id: str) -> list[Label]: ...

    async def members(self, board_id: str) -> list[Member]: ...

    async def add_label(self, card: Card, label: Label) -> Card: ...

    async def remove_label(self, card: Card, label: Label) -> Card: ...

    async def create_label(self, board_id: str, name: str, color: str | None) -> Label: ...

    # `color` UNSET leaves the colour, None clears it (a label with no colour)
    async def update_label(self, label: Label, *, name: str | None = None, color: str | None = UNSET) -> Label: ...

    async def delete_label(self, label_id: str) -> None: ...  # it comes off every card on the board

    async def add_member(self, card: Card, member_id: str) -> Card: ...  # the card as Trello now has it

    async def remove_member(self, card: Card, member_id: str) -> Card: ...  # likewise

    async def set_watching(self, card: Card, watching: bool) -> Card: ...  # the logged-in member's watch

    async def add_vote(self, card: Card, member_id: str) -> Card: ...  # the card as Trello now has it

    async def remove_vote(self, card: Card, member_id: str) -> Card: ...  # likewise

    async def set_due(self, card: Card, due: datetime | None) -> Card: ...

    async def set_start(self, card: Card, start: datetime | None) -> Card: ...

    async def set_due_complete(self, card: Card, complete: bool) -> Card: ...

    async def rename_card(self, card: Card, name: str) -> Card: ...

    # Each returns the card as Trello now has it, so what shows is Trello's word (a removal may leave the cover on)
    async def set_cover(self, card: Card, *, color: str | None = None, attachment_id: str | None = None) -> Card: ...

    async def remove_cover(self, card: Card) -> Card: ...

    async def archived_cards(self, board_id: str) -> list[Card]: ...  # most recently active first

    async def restore_card(self, card: Card) -> Card: ...  # the card as Trello now has it, open

    async def checklists(self, card_id: str) -> list[Checklist]: ...

    async def set_check_item(self, card_id: str, item: CheckItem, checked: bool) -> CheckItem: ...

    async def add_check_item(self, checklist_id: str, name: str) -> CheckItem: ...

    async def create_checklist(self, card_id: str, name: str) -> Checklist: ...

    # `pos` is "top", "bottom" or a number written as text; `UNSET` leaves a field, None clears the due date or member
    async def update_check_item(self, card_id: str, item: CheckItem, *, name: str | None = None,
                                pos: str | None = None, due: datetime | None = UNSET,
                                member_id: str | None = UNSET) -> CheckItem: ...

    async def delete_check_item(self, card_id: str, item_id: str) -> None: ...

    async def update_checklist(self, checklist: Checklist, *, name: str | None = None,
                               pos: str | None = None) -> Checklist: ...

    async def delete_checklist(self, checklist_id: str) -> None: ...

    async def attachments(self, card_id: str) -> list[Attachment]: ...

    async def attach_file(self, card_id: str, path: Path) -> Attachment: ...

    async def attach_link(self, card_id: str, url: str, name: str = "") -> Attachment: ...

    async def delete_attachment(self, card_id: str, attachment_id: str) -> None: ...

    # Trello documents no way to rename an attachment: a refusal is a BackendError saying so
    async def rename_attachment(self, card_id: str, attachment: Attachment, name: str) -> Attachment: ...

    # Writes an uploaded file to `dest`, leaving no partial file; raises DownloadRefused if Trello won't serve it
    async def download_attachment(self, card_id: str, attachment: Attachment, dest: Path) -> None: ...

    async def custom_fields(self, board_id: str) -> list[CustomField]: ...  # by pos; none if the board has none

    async def card_extras(self, card_id: str) -> CardExtras: ...  # stickers and custom field values, in one request

    # None clears the card's value; the value's own field says which part of it is sent
    async def set_custom_field(self, card_id: str, field: CustomField, value: FieldValue | None) -> None: ...

    async def card_actions(self, card_id: str) -> list[Action]: ...  # the newest `ACTIONS_LIMIT`, newest first

    async def board_actions(self, board_id: str) -> list[Action]: ...  # likewise, for the whole board

    # `left` and `z_index` place the sticker on the card (Trello wants them); the store spreads them out
    async def add_sticker(self, card_id: str, image: str, *, left: float = 0, z_index: int = 0) -> Sticker: ...

    async def remove_sticker(self, card_id: str, sticker_id: str) -> None: ...

    async def notifications(self) -> list[Notification]: ...

    async def mark_notifications_read(self, ids: list[str]) -> None: ...

    async def mark_all_notifications_read(self) -> None: ...

    async def aclose(self) -> None: ...
