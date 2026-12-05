"""Domain models.

The UI only ever sees these types, never raw API payloads, so a backend can be swapped (REST, demo data, a cache)
without touching any screen.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol

# Trello's label colours mapped onto Rich colour names.
LABEL_COLOURS = {
    "green": "green",
    "yellow": "yellow",
    "orange": "dark_orange",
    "red": "red",
    "purple": "medium_purple",
    "blue": "dodger_blue1",
    "sky": "sky_blue1",
    "lime": "chartreuse3",
    "pink": "hot_pink",
    "black": "grey50",
}


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


OBJECT_ID = re.compile(r"[0-9a-f]{24}\Z")


def created_at(object_id: str) -> datetime | None:
    """When a Trello object was made, from its id: the first 8 hex digits of a 24-digit ObjectId are a Unix time.
    None for an id that isn't one (the demo's)."""
    if not OBJECT_ID.match(object_id):
        return None
    return datetime.fromtimestamp(int(object_id[:8], 16), UTC)


@dataclass(frozen=True)
class Label:
    id: str
    name: str
    color: str | None

    @property
    def rich_colour(self) -> str:
        base = (self.color or "").split("_")[0]  # Trello has variants such as "green_dark"
        return LABEL_COLOURS.get(base, "grey50")

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Label:
        return cls(id=data["id"], name=data.get("name") or "", color=data.get("color"))


@dataclass(frozen=True)
class Member:
    id: str
    full_name: str
    username: str

    @property
    def initials(self) -> str:
        return "".join(part[0] for part in self.full_name.split()[:2]).upper() or self.username[:2].upper()

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Member:
        return cls(id=data["id"], full_name=data.get("fullName") or "", username=data.get("username") or "")


@dataclass(frozen=True)
class Board:
    id: str
    name: str
    url: str = ""
    starred: bool = False
    subscribed: bool = False  # you watch it on Trello; per member, like `starred`

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Board:
        return cls(id=data["id"], name=data["name"], url=data.get("url", ""), starred=data.get("starred", False),
                   subscribed=bool(data.get("subscribed", False)))


def sort_boards(boards: Iterable[Board]) -> list[Board]:
    """Starred boards first, then by name."""
    return sorted(boards, key=lambda b: (not b.starred, b.name.lower()))


@dataclass(frozen=True)
class CardList:
    id: str
    name: str
    board_id: str
    pos: float = 0
    subscribed: bool = False  # you watch it on Trello

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CardList:
        return cls(id=data["id"], name=data["name"], board_id=data.get("idBoard", ""), pos=data.get("pos", 0),
                   subscribed=bool(data.get("subscribed", False)))


@dataclass(frozen=True)
class Cover:
    """A card's cover: a colour band, or one of its attachments (an image) shown at the top of the card."""

    color: str | None = None
    attachment_id: str | None = None

    @property
    def rich_colour(self) -> str:
        return Label("", "", self.color).rich_colour

    @classmethod
    def from_api(cls, data: dict[str, Any] | None) -> Cover | None:
        """None when Trello's `cover` object has neither a colour, an attachment nor an uploaded background."""
        data = data or {}
        if data.get("idUploadedBackground"):
            return cls(attachment_id=data.get("idAttachment"))
        color, attachment_id = data.get("color"), data.get("idAttachment")
        return cls(color, attachment_id) if color or attachment_id else None


@dataclass(frozen=True)
class Card:
    id: str
    name: str
    list_id: str
    board_id: str
    desc: str = ""
    labels: tuple[Label, ...] = ()
    member_ids: tuple[str, ...] = ()
    subscribed: bool = False  # you watch it on Trello (its "subscribed"); per member, so the logged-in one's
    due: datetime | None = None
    start: datetime | None = None
    due_complete: bool = False
    pos: float = 0
    url: str = ""
    last_activity: datetime | None = None
    comment_count: int = 0
    checklist: tuple[int, int] = (0, 0)  # (checked, total)
    attachment_count: int = 0
    closed: bool = False  # archived on Trello; loaded boards never hold one
    list_closed: bool = False  # its list is archived; only known for a card fetched alone (backend.card)
    cover: Cover | None = None
    votes: int = 0  # the Voting Power-Up's: how many members voted for the card
    voted: bool = False  # and whether the logged-in member is one of them
    created: datetime | None = None  # when it was made: from its id, or, for the demo's, set by the demo

    def comment_url(self, comment_id: str) -> str:
        """A link straight to one of the card's comments, as trello.com's "Copy link" on a comment gives."""
        return f"{self.url}#comment-{comment_id}" if self.url else ""

    def with_list(self, list_id: str, pos: float) -> Card:
        return replace(self, list_id=list_id, pos=pos)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Card:
        badges = data.get("badges") or {}
        return cls(
            id=data["id"],
            name=data["name"],
            list_id=data["idList"],
            board_id=data.get("idBoard", ""),
            desc=data.get("desc") or "",
            labels=tuple(Label.from_api(label) for label in data.get("labels") or ()),
            member_ids=tuple(data.get("idMembers") or ()),
            subscribed=bool(data.get("subscribed", False)),
            due=_parse_date(data.get("due")),
            start=_parse_date(data.get("start")),
            due_complete=data.get("dueComplete", False),
            pos=data.get("pos", 0),
            url=data.get("url", ""),
            last_activity=_parse_date(data.get("dateLastActivity")),
            comment_count=badges.get("comments", 0),
            checklist=(badges.get("checkItemsChecked", 0), badges.get("checkItems", 0)),
            attachment_count=badges.get("attachments", 0),
            closed=data.get("closed", False),
            list_closed=(data.get("list") or {}).get("closed", False),
            cover=Cover.from_api(data.get("cover")),
            votes=badges.get("votes", 0),
            voted=bool(badges.get("viewingMemberVoted", False)),
            created=created_at(data["id"]),
        )


@dataclass(frozen=True)
class CardPreview:
    """A card seen through a link, perhaps on a board that isn't loaded: enough to draw it, not to act on it."""

    card: Card
    location: str  # "Board › List"
    members: dict[str, Member] = field(default_factory=dict)
    archived: str = ""  # "card", "list" or "board": what is archived or closed; "" if none


@dataclass(frozen=True)
class Attachment:
    """A file uploaded to a card, or a link attached to it."""

    id: str
    name: str
    url: str
    is_upload: bool
    size: int = 0  # bytes; 0 for links
    mime_type: str = ""
    date: datetime | None = None
    file_name: str = ""  # an upload's file name, which `name` may have been renamed from

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Attachment:
        return cls(id=data["id"], name=data.get("name") or data.get("fileName") or data.get("url", ""),
                   url=data.get("url", ""), is_upload=data.get("isUpload", False), size=data.get("bytes") or 0,
                   mime_type=data.get("mimeType") or "", date=_parse_date(data.get("date")),
                   file_name=data.get("fileName") or "")


@dataclass(frozen=True)
class Reaction:
    """One member's emoji on a comment."""

    id: str
    member_id: str
    member_name: str
    short_name: str  # Trello's (iamcal emoji-data) name: "+1", "tada", ...; what a reaction is added by
    native: str  # the emoji itself

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Reaction:
        emoji = data.get("emoji") or {}
        unified = emoji.get("unified") or data.get("idEmoji") or ""
        native = emoji.get("native") or "".join(chr(int(part, 16)) for part in unified.split("-") if part)
        return cls(id=data["id"], member_id=data.get("idMember") or "",
                   member_name=(data.get("member") or {}).get("fullName", ""),
                   short_name=emoji.get("shortName") or "", native=native)


# The reactions offered on a comment: (Trello's short name, the emoji, its name in the picker).
REACTIONS = (
    ("+1", "👍", "thumbs up"),
    ("-1", "👎", "thumbs down"),
    ("heart", "❤️", "heart"),
    ("joy", "😂", "laugh"),
    ("tada", "🎉", "hooray"),
    ("open_mouth", "😮", "wow"),
    ("cry", "😢", "sad"),
    ("eyes", "👀", "eyes"),
    ("pray", "🙏", "thanks"),
    ("white_check_mark", "✅", "done"),
    ("rocket", "🚀", "rocket"),
    ("fire", "🔥", "fire"),
)


@dataclass(frozen=True)
class Comment:
    id: str
    author: str
    text: str
    date: datetime | None
    reactions: tuple[Reaction, ...] = ()
    author_username: str = ""  # for an @mention in a reply
    author_id: str = ""  # whose it is: only the author can edit a comment
    edited: datetime | None = None  # when it was last edited, if it has been

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Comment:
        creator = data.get("memberCreator") or {}
        return cls(
            id=data["id"],
            author=creator.get("fullName", "?"),
            text=data["data"]["text"],
            date=_parse_date(data.get("date")),
            reactions=tuple(Reaction.from_api(r) for r in data.get("reactions") or ()),
            author_username=creator.get("username") or "",
            author_id=data.get("idMemberCreator") or creator.get("id") or "",
            edited=_parse_date(data["data"].get("dateLastEdited")),
        )

    def mine(self, short_name: str, member_id: str) -> Reaction | None:
        return next((r for r in self.reactions if r.short_name == short_name and r.member_id == member_id), None)

    def reaction_counts(self, member_id: str = "") -> list[tuple[str, str, int, bool]]:
        """(short name, emoji, how many, whether `member_id` is one of them), in the order they were first given."""
        counts: dict[str, tuple[str, str, int, bool]] = {}
        for r in self.reactions:
            _, native, n, mine = counts.get(r.short_name, (r.short_name, r.native, 0, False))
            counts[r.short_name] = (r.short_name, native, n + 1, mine or r.member_id == member_id)
        return list(counts.values())

    def reactors(self, short_name: str, member_id: str = "") -> list[str]:
        """Who gave the reaction, in order, with "you" for `member_id`."""
        return ["you" if r.member_id == member_id else r.member_name or "?" for r in self.reactions
                if r.short_name == short_name]


@dataclass(frozen=True)
class CheckItem:
    id: str
    name: str
    checked: bool = False
    pos: float = 0
    due: datetime | None = None  # Trello's "advanced checklists": a paid-plan feature
    member_id: str = ""  # the member the item is assigned to; likewise

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CheckItem:
        return cls(id=data["id"], name=data.get("name") or "", checked=data.get("state") == "complete",
                   pos=data.get("pos", 0), due=_parse_date(data.get("due")), member_id=data.get("idMember") or "")


@dataclass(frozen=True)
class Checklist:
    id: str
    name: str
    items: tuple[CheckItem, ...] = ()
    pos: float = 0

    @property
    def done(self) -> int:
        return sum(item.checked for item in self.items)

    def with_item(self, item: CheckItem) -> Checklist:
        """The checklist with `item` replaced (by id) or, if it's new, added at the end."""
        if any(i.id == item.id for i in self.items):
            return replace(self, items=tuple(item if i.id == item.id else i for i in self.items))
        return replace(self, items=(*self.items, item))

    def without_item(self, item_id: str) -> Checklist:
        return replace(self, items=tuple(i for i in self.items if i.id != item_id))

    def in_order(self) -> Checklist:
        """The checklist with its items by `pos`, as Trello lists them."""
        return replace(self, items=tuple(sorted(self.items, key=lambda i: i.pos)))

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Checklist:
        items = sorted((CheckItem.from_api(item) for item in data.get("checkItems") or ()), key=lambda i: i.pos)
        return cls(id=data["id"], name=data.get("name") or "", items=tuple(items), pos=data.get("pos", 0))


def format_number(number: float) -> str:
    """A number without a trailing `.0`: `3` for 3.0, `2.5` as it is."""
    return str(int(number)) if number == int(number) else repr(number)


@dataclass(frozen=True)
class FieldOption:
    """One choice of a list custom field."""

    id: str
    text: str
    color: str = ""

    @property
    def rich_colour(self) -> str:
        return LABEL_COLOURS.get((self.color or "").split("_")[0], "")

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> FieldOption:
        return cls(id=data["id"], text=(data.get("value") or {}).get("text", ""), color=data.get("color") or "")


@dataclass(frozen=True)
class CustomField:
    """A custom field a board defines for its cards (the Custom Fields Power-Up): text, number, date, checkbox or a
    list of options. Each card holds its own `FieldValue`."""

    id: str
    name: str
    type: str  # Trello's: "text", "number", "date", "checkbox" or "list"
    options: tuple[FieldOption, ...] = ()
    pos: float = 0

    def option(self, option_id: str) -> FieldOption | None:
        return next((o for o in self.options if o.id == option_id), None)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CustomField:
        options = sorted(data.get("options") or (), key=lambda o: o.get("pos", 0))
        return cls(id=data["id"], name=data.get("name") or "", type=data.get("type") or "text",
                   options=tuple(FieldOption.from_api(o) for o in options),
                   pos=data.get("pos", 0))


@dataclass(frozen=True)
class FieldValue:
    """A card's value for one custom field: only the part the field's type uses is filled."""

    field_id: str
    text: str = ""
    number: float | None = None
    date: datetime | None = None
    checked: bool = False
    option_id: str = ""  # a list field's chosen option

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> FieldValue:
        value = data.get("value") or {}
        number = value.get("number")
        try:
            number = None if number in (None, "") else float(number)
        except (TypeError, ValueError):
            number = None
        return cls(field_id=data.get("idCustomField") or "", text=value.get("text") or "", number=number,
                   date=_parse_date(value.get("date")), checked=str(value.get("checked")).lower() == "true",
                   option_id=data.get("idValue") or "")


@dataclass(frozen=True)
class Sticker:
    """A small picture on a card: `image` is Trello's name for it (`rocketship`, `taco-cool`)."""

    id: str
    image: str
    top: float = 0
    left: float = 0
    z_index: int = 0

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Sticker:
        return cls(id=data["id"], image=data.get("image") or "", top=data.get("top") or 0, left=data.get("left") or 0,
                   z_index=data.get("zIndex") or 0)


# Trello's free stickers: (the name Trello knows it by, an emoji for it). A custom or unknown sticker shows as 🏷.
STICKERS = (
    ("check", "✅"), ("heart", "❤️"), ("warning", "⚠️"), ("clock", "🕒"), ("smile", "😊"), ("laugh", "😂"),
    ("huh", "😕"), ("frown", "☹️"), ("thumbsup", "👍"), ("thumbsdown", "👎"), ("star", "⭐"), ("rocketship", "🚀"),
    ("pete", "🐶"), ("taco-alert", "🌮"), ("taco-angry", "🌮"), ("taco-celebrate", "🌮"), ("taco-clean", "🌮"),
    ("taco-cool", "🌮"), ("taco-confused", "🌮"), ("taco-embarrassed", "🌮"), ("taco-love", "🌮"),
    ("taco-money", "🌮"), ("taco-pixel", "🌮"), ("taco-proud", "🌮"), ("taco-reading", "🌮"), ("taco-robot", "🌮"),
    ("taco-sleeping", "🌮"), ("taco-trophy", "🌮"),
)
UNKNOWN_STICKER = "🏷"


def sticker_emoji(image: str) -> str:
    return next((emoji for name, emoji in STICKERS if name == image), UNKNOWN_STICKER)


@dataclass(frozen=True)
class CardExtras:
    """What a card shows that the board's card list doesn't carry: its stickers and its custom field values."""

    stickers: tuple[Sticker, ...] = ()
    fields: tuple[FieldValue, ...] = ()

    def value(self, field_id: str) -> FieldValue | None:
        return next((v for v in self.fields if v.field_id == field_id), None)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CardExtras:
        return cls(stickers=tuple(Sticker.from_api(s) for s in data.get("stickers") or ()),
                   fields=tuple(FieldValue.from_api(v) for v in data.get("customFieldItems") or ()))


@dataclass(frozen=True)
class Notification:
    """One of the member's Trello notifications (the bell): someone mentioned them, added them to a card, ..."""

    id: str
    type: str  # Trello's: mentionedOnCard, commentCard, addedToCard, changeCard, cardDueSoon, ...
    unread: bool
    date: datetime | None
    creator: str = ""  # who did it; empty for Trello's own (cardDueSoon)
    card_id: str = ""  # empty for notifications not about a card (addedToBoard, ...)
    card_name: str = ""
    board_id: str = ""
    board_name: str = ""
    list_name: str = ""  # where a card was moved to (changeCard)
    text: str = ""  # the comment, for commentCard and mentionedOnCard; the one reacted to, for reactionAdded
    creator_username: str = ""
    reactions: tuple[str, ...] = ()  # the emoji the creator put on the comment, for reactionAdded

    @property
    def is_comment(self) -> bool:
        """About someone's comment on a card, which can be replied to."""
        return self.type in ("commentCard", "mentionedOnCard") and bool(self.card_id and self.text)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Notification:
        detail = data.get("data") or {}
        card, board = detail.get("card") or {}, detail.get("board") or {}
        creator = data.get("memberCreator") or {}
        creator_id = creator.get("id") or data.get("idMemberCreator")
        # A reactionAdded notification carries the comment's reactions; the creator's are the ones it's about.
        reactions = [Reaction.from_api(r) for r in data.get("reactions") or ()]
        return cls(
            id=data["id"],
            type=data.get("type") or "",
            unread=data.get("unread", False),
            date=_parse_date(data.get("date")),
            creator=creator.get("fullName", ""),
            card_id=card.get("id", ""),
            card_name=card.get("name", ""),
            board_id=board.get("id", ""),
            board_name=board.get("name", ""),
            list_name=(detail.get("listAfter") or {}).get("name", ""),
            text=detail.get("text") or "",
            creator_username=creator.get("username") or "",
            reactions=tuple(r.native for r in reactions if not creator_id or r.member_id == creator_id),
        )


@dataclass(frozen=True)
class Action:
    """One entry of Trello's activity history: who did what, when, to which card. Only the parts of the action's data
    that its type uses are filled."""

    id: str
    type: str  # Trello's: createCard, updateCard, commentCard, addMemberToCard, ...
    date: datetime | None
    creator: str = ""
    card_id: str = ""
    card_name: str = ""
    list_before: str = ""  # the lists' names, for a move
    list_after: str = ""
    list_name: str = ""
    text: str = ""  # a comment's text
    item_state: str = ""  # a check item's new state: "complete" or "incomplete"
    item_name: str = ""  # a check item's name
    label_name: str = ""
    attachment_name: str = ""
    board_name: str = ""
    member_name: str = ""  # who was added to or removed from the card or board, or invited to the board
    old: dict[str, Any] = field(default_factory=dict)  # what an update changed: the values before

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Action:
        detail = data.get("data") or {}
        card = detail.get("card") or {}
        label = detail.get("label") or {}
        item = detail.get("checkItem") or {}
        member = data.get("member") or {}
        return cls(
            id=data["id"], type=data.get("type") or "", date=_parse_date(data.get("date")),
            creator=(data.get("memberCreator") or {}).get("fullName", ""), card_id=card.get("id", ""),
            card_name=card.get("name", ""), list_before=(detail.get("listBefore") or {}).get("name", ""),
            list_after=(detail.get("listAfter") or {}).get("name", ""), list_name=(detail.get("list") or {}).get(
                "name", ""), text=detail.get("text") or "", item_state=item.get("state") or "",
            item_name=item.get("name", ""),
            board_name=(detail.get("board") or {}).get("name", ""),
            label_name=label.get("name") or label.get("color") or "",
            attachment_name=(detail.get("attachment") or {}).get("name", ""),
            member_name=member.get("fullName") or (detail.get("memberInvited") or {}).get("fullName") or "",
            old=dict(detail.get("old") or {}))


def checklist_badge(checklists: list[Checklist]) -> tuple[int, int]:
    """(checked, total) over a card's checklists, as `Card.checklist` holds it."""
    return sum(c.done for c in checklists), sum(len(c.items) for c in checklists)


class CardContext(Protocol):
    """What a view needs around a card to draw it and act on it. Both snapshot types provide it."""

    members: dict[str, Member]

    def card(self, card_id: str) -> Card | None: ...

    def list_named(self, list_id: str) -> str: ...

    def location(self, card: Card) -> str: ...

    def lists_for(self, card: Card) -> list[CardList]: ...

    def replace_card(self, card: Card) -> None: ...


@dataclass
class BoardSnapshot:
    """Everything needed to draw one board, loaded together."""

    board: Board
    lists: list[CardList]
    cards: list[Card]
    members: dict[str, Member] = field(default_factory=dict)
    labels: list[Label] = field(default_factory=list)

    def cards_in(self, list_id: str) -> list[Card]:
        return sorted((c for c in self.cards if c.list_id == list_id), key=lambda c: c.pos)

    def list_named(self, list_id: str) -> str:
        return next((lst.name for lst in self.lists if lst.id == list_id), "?")

    def card(self, card_id: str) -> Card | None:
        return next((c for c in self.cards if c.id == card_id), None)

    def location(self, card: Card) -> str:
        return f"{self.board.name} › {self.list_named(card.list_id)}"

    def lists_for(self, card: Card) -> list[CardList]:
        return self.lists

    def replace_card(self, card: Card) -> None:
        self.cards = [card if c.id == card.id else c for c in self.cards]

    def add_card(self, card: Card) -> None:
        self.cards.append(card)

    def remove_card(self, card_id: str) -> None:
        self.cards = [c for c in self.cards if c.id != card_id]

    def add_list(self, card_list: CardList) -> None:
        self.lists = sorted([*self.lists, card_list], key=lambda lst: lst.pos)

    def replace_list(self, card_list: CardList) -> None:
        self.lists = sorted((card_list if lst.id == card_list.id else lst for lst in self.lists),
                            key=lambda lst: lst.pos)

    def remove_list(self, list_id: str) -> None:
        """Drop the list and its cards, as Trello's board hides them."""
        self.lists = [lst for lst in self.lists if lst.id != list_id]
        self.cards = [c for c in self.cards if c.list_id != list_id]


@dataclass
class WorkSnapshot:
    """The current member's open cards across every board, with the boards and lists needed to place them."""

    me: Member
    cards: list[Card]
    boards: dict[str, Board]
    lists: dict[str, CardList]

    @property
    def members(self) -> dict[str, Member]:
        return {self.me.id: self.me}

    def card(self, card_id: str) -> Card | None:
        return next((c for c in self.cards if c.id == card_id), None)

    def list_named(self, list_id: str) -> str:
        return self.lists[list_id].name if list_id in self.lists else "?"

    def board_named(self, board_id: str) -> str:
        return self.boards[board_id].name if board_id in self.boards else "?"

    def location(self, card: Card) -> str:
        return self.place(card.board_id, self.list_named(card.list_id))

    def list_location(self, card_list: CardList) -> str:
        return self.place(card_list.board_id, card_list.name)

    def place(self, board_id: str, list_name: str) -> str:
        return f"{self.board_named(board_id)} › {list_name}"

    def lists_for(self, card: Card) -> list[CardList]:
        return sorted((lst for lst in self.lists.values() if lst.board_id == card.board_id), key=lambda lst: lst.pos)

    def replace_card(self, card: Card) -> None:
        self.cards = [card if c.id == card.id else c for c in self.cards]

    def add_card(self, card: Card) -> None:
        self.cards.append(card)

    def remove_card(self, card_id: str) -> None:
        self.cards = [c for c in self.cards if c.id != card_id]

    def remove_board(self, board_id: str) -> None:
        """Drop the board, its lists and its cards."""
        self.boards = {i: b for i, b in self.boards.items() if i != board_id}
        self.lists = {i: lst for i, lst in self.lists.items() if lst.board_id != board_id}
        self.cards = [c for c in self.cards if c.board_id != board_id]
