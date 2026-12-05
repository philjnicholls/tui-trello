"""In-memory backend with made-up data, for `tui-trello --demo`, tests and screenshots."""

from __future__ import annotations

import itertools
import mimetypes
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tui_trello import links
from tui_trello.backend import ACTIONS_LIMIT, UNSET, VOTE_REFUSED, BackendError
from tui_trello.models import (
    REACTIONS,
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
    Cover,
    CustomField,
    FieldOption,
    FieldValue,
    Label,
    Member,
    Notification,
    Reaction,
    Sticker,
    WorkSnapshot,
    checklist_badge,
    sort_boards,
)


def today_at_nine() -> datetime:
    """The base for the demo's relative dates. Read once when a `DemoBackend` is built (not at import), so a
    backend made late in a process's life, or across midnight UTC in a test run, still has "due today" cards that
    are not yet overdue. A backend that outlives its day keeps the dates it was built with."""
    return datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0)


def later_today() -> datetime:
    """Today at 17:00 local time, or, once that is near or past, 23:59: a due time that shows as a time on the badge
    (`◷ 17:00`) and isn't overdue yet."""
    now = datetime.now().astimezone()
    at = now.replace(hour=17, minute=0, second=0, microsecond=0)
    return at if now < at - timedelta(hours=1) else now.replace(hour=23, minute=59, second=0, microsecond=0)


LATER_TODAY = "Move cards between lists"  # the card due `later_today()`

EDITED = ("Doing", "Move cards between lists", 1)  # (the list, the card, the comment's place): shown as edited


def when_text(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def end_of_day(base: datetime) -> datetime:
    """A card due today isn't overdue until the day is over."""
    return base.replace(hour=23, minute=59)

MEMBERS = {
    "m1": Member("m1", "Ada Lovelace", "ada"),
    "m2": Member("m2", "Grace Hopper", "grace"),
    "m3": Member("m3", "Alan Turing", "alan"),
    "m4": Member("m4", "ليلى حداد", "layla"),
}

ME = "m1"  # the demo's logged-in member

WATCHED = {"Command palette: jump to any card"}  # cards the demo member watches without being on them

LABELS = {
    "bug": Label("bug", "bug", "red"),
    "feat": Label("feat", "feature", "green"),
    "ux": Label("ux", "ux", "purple"),
    "ops": Label("ops", "ops", "blue"),
    "blocked": Label("blocked", "blocked", "orange"),
}

# (list name, [(card name, labels, members, due in days or None, comments, checklist)])
PRODUCT_BOARD = [
    ("Inbox", [
        ("Crash when a card has no description", ["bug"], [], None, 0, (0, 0)),
        ("Support markdown tables in card view", ["feat", "ux"], ["m1"], None, 1, (0, 0)),
        ("Look into rate limiting on /boards/cards", ["ops"], [], None, 0, (0, 0)),
    ]),
    ("Next up", [
        ("Command palette: jump to any card", ["feat"], ["m2"], 3, 2, (1, 4)),
        ("Keyboard shortcut cheat sheet", ["ux"], ["m1", "m3"], 7, 0, (0, 2)),
        ("Offline cache for boards", ["feat"], [], 14, 0, (0, 0)),
    ]),
    ("Doing", [
        ("Move cards between lists", ["feat"], ["m1"], 1, 3, (3, 5)),
        ("Token stored in plain text in config", ["bug", "blocked"], ["m3", "m1"], -2, 1, (0, 1)),
    ]),
    ("Review", [
        ("Split backend from UI", ["feat"], ["m2", "m1"], 0, 4, (6, 6)),
    ]),
    ("Done", [
        ("Show comments on card detail", ["feat"], ["m1"], -10, 1, (2, 2)),
        ("Vim keys for navigation", ["ux"], ["m3"], -12, 0, (0, 0)),
        ("Render labels in colour", ["ux"], ["m2"], -20, 0, (0, 0)),
    ]),
]

# The Product board's custom fields, and the values four of its cards have: card name -> field name -> value.
PRODUCT_FIELDS = [
    CustomField("f-priority", "Priority", "list", (FieldOption("o-high", "High", "red"),
                                                    FieldOption("o-medium", "Medium", "yellow"),
                                                    FieldOption("o-low", "Low", "green")), 1),
    CustomField("f-estimate", "Estimate", "number", pos=2),
    CustomField("f-reviewed", "Reviewed", "checkbox", pos=3),
    CustomField("f-release", "Release", "date", pos=4),
    CustomField("f-ticket", "Ticket", "text", pos=5),
]

VOTING_BOARDS = {"b-product"}  # the boards with the Voting Power-Up on
VOTES = {"Command palette: jump to any card": ["m2", "m3", "m1"], "Keyboard shortcut cheat sheet": ["m2"],
         "Move cards between lists": ["m2", "m3"]}

# Right-to-left text, mixed with English and numbers, to exercise ui/bidi.py.
ARABIC_NAME = "مشروع الموقع"
ARABIC_CHECKLIST = "المهام"
ARABIC_BOARD = [
    ("للمعالجة", [
        ("إصلاح خطأ في نموذج التسجيل (عاجل)", ["bug"], ["m1"], -1, 2, (1, 3)),
        ("تحديث API إلى الإصدار 2.5", ["feat"], ["m4"], 4, 0, (0, 0)),
        ("مراجعة التصميم: الصفحة الرئيسية الجديدة مع دعم كامل للكتابة من اليمين إلى اليسار", ["ux"], ["m1", "m4"], 9, 1,
         (0, 2)),
    ]),
    ("قيد العمل", [
        ("Migrate بيانات الاستبيان إلى PostgreSQL", ["ops"], ["m4"], 2, 0, (2, 4)),
    ]),
    ("مكتمل", [
        ("خصم 50% للمشتركين", ["feat"], ["m1"], -6, 1, (1, 1)),
    ]),
]

ARABIC_DESCRIPTION = """\
يجب إصلاح الخطأ في نموذج التسجيل قبل الإطلاق.

- الحقل **"الهاتف"** لا يقبل الأرقام التي فيها شرطة (555-0123)
- رسالة الخطأ تظهر بالإنجليزية: `Invalid input`

> تم الاختبار في متصفح *Chrome* فقط
"""

ARABIC_COMMENTS = [
    ("ليلى حداد", "جربت في Chrome و Firefox، والخطأ يظهر في الاثنين."),
    ("Ada Lovelace", "Fixed in **v2.5**, @layla هل يمكنك التحقق مرة أخرى؟"),
]

HOME_BOARD = [
    ("To do", [
        ("Book boiler service", [], ["m1"], 5, 0, (0, 0)),
        ("Renew passport", ["blocked"], ["m1"], 30, 1, (1, 3)),
    ]),
    ("Done", [("Fix the garden gate", [], ["m1"], -3, 0, (0, 0))]),
]
# Label names on the Arabic board.
ARABIC_LABELS = {"bug": "خطأ", "feat": "ميزة", "ux": "تصميم", "ops": "بنية تحتية"}

DESCRIPTION = """\
Cards should move with `m`, which opens a picker of the board's lists.

## Acceptance

- Works from the browser and the triage table
- The card lands at the **top** of the target list
- The move is reflected everywhere without a refresh

```
PUT /1/cards/{id}?idList=...&pos=top
```
"""

# The links the demo shows off, filled in with real URLs once the ids exist.
LINKS = """\
Where this came from:

- the card [Move cards between lists]({card})
- Grace's [review comment]({comment})
- a sketch: ![picker-sketch.png]({sketch})
- the [Home]({board}) board
- the docs: https://textual.textualize.io/
"""

CHECK_ITEMS = ["Write the tests", "Update the `README.md`", "Try it on a real board", "Ask for a review",
               "Check the Arabic board", "Take **new** screenshots"]
ARABIC_CHECK_ITEMS = ["الاختبار في Chrome", "الاختبار على الجوال", "تحديث التوثيق", "طلب مراجعة الكود"]

# Attachments on sample cards, by card name: (name, link or None for an upload, the upload's content).
ATTACHMENTS = {
    "Move cards between lists": [("picker-sketch.png", None, b"\x89PNG\r\n\x1a\n sketch"),
                                 ("Pull request #42", "https://example.com/pr/42", b"")],
    "Token stored in plain text in config": [("config-dump.txt", None, b"token = 'redacted'\n")],
}

# Who reacted to the sample comments, by the comment's place in COMMENTS / ARABIC_COMMENTS.
COMMENT_REACTIONS = {0: [("m3", "+1")], 3: [("m1", "tada"), ("m3", "tada"), ("m2", "+1")]}

COMMENTS = [
    ("Grace Hopper", "Picker works, but it should remember the last list I moved to."),
    ("Alan Turing", "Agreed. Also: undo with `u` within a few seconds?"),
    ("Ada Lovelace", "Pushed a first version, @grace please have a look:\n\n- picker opens on `m`\n"
                     "- ~~remembers the last list~~ next time\n\nSee [the PR](https://example.com/pr/42)."),
    ("Grace Hopper", "Looks good to me."),
]


# (type, who, card name, hours ago, unread, comment or the list a card moved to), newest first
NOTIFICATIONS = [
    ("mentionedOnCard", "Grace Hopper", "Move cards between lists", 1, True,
     "@ada can you check the picker remembers the last list?"),
    ("addedToCard", "Alan Turing", "Token stored in plain text in config", 3, True, ""),
    ("cardDueSoon", "", "Move cards between lists", 5, True, ""),
    ("commentCard", "Grace Hopper", "Split backend from UI", 26, False, "Looks good to me."),
    ("reactionAdded", "Alan Turing", "Split backend from UI", 30, False, "Pushed the split: screens use the store."),
    ("changeCard", "Alan Turing", "Show comments on card detail", 50, False, "Done"),
    ("mentionedOnCard", "ليلى حداد", "إصلاح خطأ في نموذج التسجيل (عاجل)", 70, False,
     "@ada جربت في Chrome، والمشكلة ما زالت قائمة."),
]


# What a board made in the demo starts with, as Trello's own new boards have lists and colour labels.
NEW_BOARD_LISTS = ["To Do", "Doing", "Done"]
NEW_BOARD_COLOURS = ["green", "yellow", "orange", "red", "purple", "blue"]


class DemoBackend:
    def __init__(self) -> None:
        self.link_hosts = links.TRELLO_HOSTS | {"trello.example"}  # where the demo's links point; never a real host
        self._ids = (f"id{n}" for n in itertools.count(1))
        self._boards: dict[str, BoardSnapshot] = {}
        self._comments: dict[str, list[Comment]] = {}
        self._checklists: dict[str, list[Checklist]] = {}
        self._attachments: dict[str, list[Attachment]] = {}
        self._action_ids = (f"a{n}" for n in itertools.count(1))  # apart from `_ids`, so that logging moves no id
        self._actions: dict[str, list[Action]] = {}  # newest first, by board id; comments' are made from `_comments`
        self._custom_fields: dict[str, list[CustomField]] = {}  # by board id; a board with none has no entry
        self._field_values: dict[str, dict[str, FieldValue]] = {}  # by card id, then field id
        self._voters: dict[str, set[str]] = {}  # the members who voted, by card id
        self._stickers: dict[str, list[Sticker]] = {}  # by card id
        self._contents: dict[str, bytes] = {}  # what each upload holds, by attachment id
        self._archived: dict[str, list[Card]] = {}  # archived cards, by board id
        self._closed_lists: dict[str, list[CardList]] = {}  # archived lists, by board id; their cards stay put
        self._closed_boards: dict[str, BoardSnapshot] = {}
        base = today_at_nine()
        for board_id, name, slug, starred, layout in [
            ("b-product", "Product roadmap", "product-roadmap", True, PRODUCT_BOARD),
            ("b-home", "Home", "home", False, HOME_BOARD),
            ("b-arabic", ARABIC_NAME, "arabic-site", False, ARABIC_BOARD),
        ]:
            self._boards[board_id] = self._build(Board(board_id, name, f"https://trello.example/b/{board_id}/{slug}",
                                                       starred), layout, base)
        self._add_links_description()
        self._seed_start(base)
        self._seed_fields(base)
        self._seed_watching()
        self._seed_covers()
        self._seed_votes()
        self._seed_stickers()
        self._seed_check_items()
        now = datetime.now(UTC)  # "1h ago" should read so whatever the time of day
        self._notifications = [self.notification(kind, who, card, now - timedelta(hours=hours), unread, extra)
                               for kind, who, card, hours, unread, extra in NOTIFICATIONS]
        self._seed_archived(base)
        self._seed_actions()

    def _seed_archived(self, base: datetime) -> None:
        """One archived card, so that search has one to find."""
        snapshot = self._boards["b-product"]
        done = next(lst for lst in snapshot.lists if lst.name == "Done")
        card_id = next(self._ids)
        self._comments[card_id], self._checklists[card_id], self._attachments[card_id] = [], [], []
        self._archived[snapshot.board.id] = [Card(
            card_id, "Drag and drop cards with the mouse", done.id, snapshot.board.id,
            "Dropped: the app is keyboard first.", pos=99, url=f"https://trello.example/c/{card_id}",
            last_activity=base - timedelta(days=30), closed=True)]

    def _seed_actions(self) -> None:
        """What happened to each card before: its creation, and a move into the list it is in, by turns of the
        members."""
        people = list(MEMBERS.values())
        for board_id, snapshot in self._boards.items():
            for number, card in enumerate(snapshot.cards):
                made = card.created or datetime.now(UTC) - timedelta(days=30)
                who = people[number % 3].full_name  # not the Arabic board's member: its history reads in English
                self._log(card, "createCard", made, who, list_name=snapshot.list_named(card.list_id))
                lists = [lst.name for lst in snapshot.lists]
                where = lists.index(snapshot.list_named(card.list_id))
                if where:
                    self._log(card, "updateCard", made + timedelta(days=2), people[(number + 1) % 3].full_name,
                              list_before=lists[where - 1], list_after=lists[where])
            self._actions[board_id].sort(key=lambda a: a.date or datetime.min.replace(tzinfo=UTC), reverse=True)

    def _log(self, card: Card, type: str, when: datetime | None = None, creator: str = MEMBERS[ME].full_name,
             **fields) -> None:
        """Record something that happened to the card, as Trello's history would."""
        action = Action(next(self._action_ids), type, when or datetime.now(UTC), creator, card.id, card.name, **fields)
        self._actions.setdefault(card.board_id, []).insert(0, action)

    def _comment_actions(self, card: Card) -> list[Action]:
        return [Action(f"c{c.id}", "commentCard", c.date, c.author, card.id, card.name, text=c.text)
                for c in self._comments.get(card.id, [])]

    @staticmethod
    def _newest(actions: list[Action]) -> list[Action]:
        return sorted(actions, key=lambda a: a.date or datetime.min.replace(tzinfo=UTC),
                      reverse=True)[:ACTIONS_LIMIT]

    async def card_actions(self, card_id: str) -> list[Action]:
        card = next((c for _, c in self._cards() if c.id == card_id), None)
        if card is None:
            raise BackendError(f"No card {card_id}")
        mine = [a for a in self._actions.get(card.board_id, []) if a.card_id == card_id]
        return self._newest(mine + self._comment_actions(card))

    async def board_actions(self, board_id: str) -> list[Action]:
        if board_id not in self._boards:
            raise BackendError(f"No board {board_id}")
        cards = [c for s, c in self._cards() if s.board.id == board_id]
        return self._newest(self._actions.get(board_id, []) + [a for c in cards for a in self._comment_actions(c)])

    def _seed_covers(self) -> None:
        """A colour cover and an image cover (the sketch, an upload)."""
        for snapshot in self._boards.values():
            for card in snapshot.cards:
                if card.name == "Token stored in plain text in config":
                    snapshot.replace_card(replace(card, cover=Cover("red")))
                elif card.name == "Move cards between lists":
                    sketch = next(a for a in self._attachments[card.id] if a.is_upload)
                    snapshot.replace_card(replace(card, cover=Cover(None, sketch.id)))

    def _seed_check_items(self) -> None:
        """Two check items with a due date and an assignee (Trello's "advanced checklists")."""
        for snapshot in self._boards.values():
            for card in snapshot.cards:
                if card.name == "Move cards between lists":
                    [checklist] = self._checklists[card.id]
                    items = list(checklist.items)
                    items[3] = replace(items[3], due=later_today() + timedelta(days=2), member_id="m2")
                    items[4] = replace(items[4], member_id="m1")
                    self._checklists[card.id] = [replace(checklist, items=tuple(items))]

    def _seed_stickers(self) -> None:
        for card in self._boards["b-product"].cards:
            if card.name == "Move cards between lists":
                self._stickers[card.id] = [Sticker(next(self._ids), "rocketship", 0, -20, 1),
                                           Sticker(next(self._ids), "check", 0, 40, 2)]

    def _seed_votes(self) -> None:
        """Votes on two cards of the Product board, one of them the demo member's own."""
        for card in self._boards["b-product"].cards:
            if voters := VOTES.get(card.name):
                self._voters[card.id] = set(voters)
                self._boards["b-product"].replace_card(replace(card, votes=len(voters), voted=ME in voters))

    def _seed_watching(self) -> None:
        """A watched board and a watched list, so that `--demo` shows the 👀 marks of both."""
        arabic = self._boards["b-arabic"]
        arabic.board = replace(arabic.board, subscribed=True)
        product = self._boards["b-product"]
        review = next(lst for lst in product.lists if lst.name == "Review")
        product.replace_list(replace(review, subscribed=True))

    def _seed_fields(self, base: datetime) -> None:
        """Custom fields on the Product board, with values on four of its cards."""
        self._custom_fields["b-product"] = list(PRODUCT_FIELDS)
        values = {
            "Move cards between lists": [FieldValue("f-priority", option_id="o-high"),
                                         FieldValue("f-estimate", number=5), FieldValue("f-reviewed", checked=False),
                                         FieldValue("f-release", date=base + timedelta(days=9, hours=3)),
                                         FieldValue("f-ticket", text="TUI-42")],
            "Command palette: jump to any card": [FieldValue("f-priority", option_id="o-medium"),
                                                  FieldValue("f-estimate", number=8)],
            "Split backend from UI": [FieldValue("f-reviewed", checked=True), FieldValue("f-ticket", text="TUI-17")],
            "Keyboard shortcut cheat sheet": [FieldValue("f-priority", option_id="o-low"),
                                              FieldValue("f-estimate", number=2.5)],
        }
        for snapshot in self._boards.values():
            for card in snapshot.cards:
                if card.name in values:
                    self._field_values[card.id] = {v.field_id: v for v in values[card.name]}

    def _seed_start(self, base: datetime) -> None:
        """A start date, so that `--demo` shows the `▷` badge."""
        snapshot, card = next((s, c) for s in self._boards.values() for c in s.cards
                              if c.name == "Offline cache for boards")
        snapshot.replace_card(replace(card, start=base - timedelta(days=2)))

    def _add_links_description(self) -> None:
        """Give "Offline cache for boards" a description with a card, comment, attachment, board and web link, which
        can only be written once the ids exist."""
        snapshot, card = next((s, c) for s in self._boards.values() for c in s.cards
                              if c.name == "Offline cache for boards")
        moving = next(c for s in self._boards.values() for c in s.cards if c.name == "Move cards between lists")
        split = next(c for s in self._boards.values() for c in s.cards if c.name == "Split backend from UI")
        grace = next(c for c in self._comments[split.id] if c.author == "Grace Hopper")
        sketch = self._attachments[moving.id][0]
        home = self._boards["b-home"].board
        desc = LINKS.format(card=moving.url, comment=split.comment_url(grace.id), sketch=sketch.url, board=home.url)
        snapshot.replace_card(replace(card, desc=desc))

    def notification(self, kind: str, creator: str, card_name: str, date: datetime | None = None,
                     unread: bool = True, extra: str = "") -> Notification:
        """A notification about the card named `card_name`; `extra` is the comment, or the list it moved to."""
        snapshot, card = next((s, c) for s in self._boards.values() for c in s.cards if c.name == card_name)
        return Notification(next(self._ids), kind, unread, date or datetime.now(UTC), creator, card.id,
                            card.name, snapshot.board.id, snapshot.board.name,
                            list_name=extra if kind == "changeCard" else "",
                            text=extra if kind in ("commentCard", "mentionedOnCard", "reactionAdded") else "",
                            creator_username=next((m.username for m in MEMBERS.values() if m.full_name == creator),
                                                  ""),
                            reactions=("🎉",) if kind == "reactionAdded" else ())

    def push_notification(self, notification: Notification) -> None:
        """Something happened on Trello: the next `notifications()` call returns it first (tests)."""
        self._notifications.insert(0, notification)

    def _build(self, board: Board, layout: list, base: datetime) -> BoardSnapshot:
        rtl = board.id == "b-arabic"
        labels_by_key = {  # an id of its own on each board, as Trello's are
            key: Label(f"{label.id}-{board.id}", ARABIC_LABELS.get(key, label.name) if rtl else label.name, label.color)
            for key, label in LABELS.items()
        }
        lists, cards = [], []
        for list_pos, (list_name, card_specs) in enumerate(layout):
            card_list = CardList(next(self._ids), list_name, board.id, list_pos)
            lists.append(card_list)
            for card_pos, (name, labels, members, due, comments, checklist) in enumerate(card_specs):
                card_id = next(self._ids)
                self._comments[card_id] = [
                    Comment(next(self._ids), author, text, base - timedelta(hours=3 * i),
                            tuple(self._reaction(member, emoji) for member, emoji in COMMENT_REACTIONS.get(i, ())),
                            next((m.username for m in MEMBERS.values() if m.full_name == author), ""),
                            next((m.id for m in MEMBERS.values() if m.full_name == author), ""))
                    for i, (author, text) in enumerate((ARABIC_COMMENTS if rtl else COMMENTS)[:comments])
                ]
                if (list_name, name) == EDITED[:2]:
                    self._comments[card_id][EDITED[2]] = replace(self._comments[card_id][EDITED[2]],
                                                                 edited=base - timedelta(hours=1))
                self._checklists[card_id] = self._checklist(checklist, rtl)
                self._attachments[card_id] = [self._attachment(card_id, base, *spec)
                                              for spec in ATTACHMENTS.get(name, ())]
                cards.append(Card(
                    id=card_id,
                    name=name,
                    list_id=card_list.id,
                    board_id=board.id,
                    desc=(ARABIC_DESCRIPTION if rtl else DESCRIPTION) if comments else "",
                    labels=tuple(labels_by_key[label] for label in labels),
                    member_ids=tuple(members),
                    subscribed=name in WATCHED,
                    due=(later_today() if name == LATER_TODAY and not rtl else
                         end_of_day(base) + timedelta(days=due) if due is not None else None),
                    due_complete=due is not None and list_name == "Done",
                    pos=card_pos,
                    url=f"https://trello.example/c/{card_id}",
                    last_activity=base - timedelta(days=card_pos),
                    created=base - timedelta(days=30 + 3 * card_pos + list_pos, hours=2),
                    comment_count=comments,
                    checklist=checklist,
                    attachment_count=len(self._attachments[card_id]),
                ))
        return BoardSnapshot(board, lists, cards, dict(MEMBERS), list(labels_by_key.values()))

    def _checklist(self, badge: tuple[int, int], rtl: bool) -> list[Checklist]:
        """A checklist with `badge`'s (checked, total) items."""
        checked, total = badge
        if not total:
            return []
        names = ARABIC_CHECK_ITEMS if rtl else CHECK_ITEMS
        items = tuple(CheckItem(next(self._ids), names[n % len(names)], n < checked, n) for n in range(total))
        return [Checklist(next(self._ids), ARABIC_CHECKLIST if rtl else "Tasks", items)]

    def _attachment(self, card_id: str, base: datetime, name: str, link: str | None, content: bytes) -> Attachment:
        attachment_id = next(self._ids)
        if link:
            return Attachment(attachment_id, name, link, is_upload=False, date=base)
        self._contents[attachment_id] = content
        return Attachment(attachment_id, name, f"https://trello.example/1/cards/{card_id}/attachments/{attachment_id}"
                          f"/download/{name}", is_upload=True, size=len(content), date=base, file_name=name,
                          mime_type=mimetypes.guess_type(name)[0] or "")

    def _reaction(self, member_id: str, short_name: str) -> Reaction:
        native = next(native for name, native, _ in REACTIONS if name == short_name)
        return Reaction(next(self._ids), member_id, MEMBERS[member_id].full_name, short_name, native)

    def _patch_comment(self, comment_id: str, change: Callable[[Comment], Comment]) -> None:
        for comments in self._comments.values():
            for i, comment in enumerate(comments):
                if comment.id == comment_id:
                    comments[i] = change(comment)
                    return
        raise BackendError(f"No comment {comment_id}")

    def _find(self, card_id: str) -> tuple[BoardSnapshot, Card]:
        for snapshot in self._boards.values():
            if card := snapshot.card(card_id):
                return snapshot, card
        raise BackendError(f"No card {card_id}")

    def _find_list(self, list_id: str) -> tuple[BoardSnapshot, CardList]:
        for snapshot in self._boards.values():
            if found := next((lst for lst in snapshot.lists if lst.id == list_id), None):
                return snapshot, found
        raise BackendError(f"No list {list_id}")

    @staticmethod
    def _position(siblings: list[float], pos: str) -> float:
        """The number for `pos` ("top", "bottom" or a number as text) among objects at `siblings`."""
        if pos == "top":
            return min(siblings, default=0) - 1
        if pos == "bottom":
            return max(siblings, default=0) + 1
        try:
            return float(pos)
        except ValueError:
            raise BackendError(f"Not a position: {pos}") from None

    @staticmethod
    def _open_cards(snapshot: BoardSnapshot) -> list[Card]:
        """The board's cards, without those in archived lists, as Trello's board hides them."""
        open_lists = {lst.id for lst in snapshot.lists}
        return [c for c in snapshot.cards if c.list_id in open_lists]

    async def boards(self) -> list[Board]:
        return sort_boards(s.board for s in self._boards.values())

    async def board_snapshot(self, board_id: str) -> BoardSnapshot:
        try:
            snapshot = self._boards[board_id]
        except KeyError:
            raise BackendError(f"No board {board_id}") from None
        # Hand out a copy, as a real backend would.
        return BoardSnapshot(snapshot.board, list(snapshot.lists), self._open_cards(snapshot),
                             dict(snapshot.members), list(snapshot.labels))

    def _cards(self) -> list[tuple[BoardSnapshot, Card]]:
        """Every card with its board's snapshot: the open ones, then the archived ones."""
        return [(s, c) for s in self._boards.values() for c in s.cards] + [
            (self._boards[board_id], c) for board_id, cards in self._archived.items() if board_id in self._boards
            for c in cards]

    async def card(self, card_id: str) -> Card:
        for _, card in self._cards():
            if card_id in (card.id, links.short_link(card.url, self.link_hosts)):
                return card
        raise BackendError(f"No card {card_id}")

    async def card_preview(self, card_id: str) -> CardPreview:
        for snapshot, card in self._cards():
            if card_id in (card.id, links.short_link(card.url, self.link_hosts)):
                return CardPreview(card, snapshot.location(card), dict(snapshot.members),
                                   "card" if card.closed else "")
        raise BackendError(f"No card {card_id}")

    async def board(self, board_id: str) -> Board:
        for snapshot in self._boards.values():
            if board_id in (snapshot.board.id, links.short_link(snapshot.board.url, self.link_hosts)):
                return snapshot.board
        raise BackendError(f"No board {board_id}")

    async def my_work(self) -> WorkSnapshot:
        me = MEMBERS[ME]
        return WorkSnapshot(
            me=me,
            cards=[c for s in self._boards.values() for c in self._open_cards(s) if me.id in c.member_ids],
            boards={board_id: s.board for board_id, s in self._boards.items()},
            lists={lst.id: lst for s in self._boards.values() for lst in s.lists},
        )

    async def comments(self, card_id: str) -> list[Comment]:
        return list(self._comments.get(card_id, []))

    async def move_card(self, card: Card, list_id: str, pos: str = "top") -> Card:
        snapshot, current = self._find(card.id)
        siblings = [c.pos for c in snapshot.cards if c.list_id == list_id and c.id != card.id]
        moved = current.with_list(list_id, self._position(siblings, pos))
        snapshot.replace_card(moved)
        if list_id != current.list_id:
            self._log(moved, "updateCard", list_before=snapshot.list_named(current.list_id),
                      list_after=snapshot.list_named(list_id))
        return moved

    async def move_card_to_board(self, card: Card, board_id: str, list_id: str, pos: str = "top") -> Card:
        source, current = self._find(card.id)
        target, _ = self._find_list(list_id)
        if target.board.id != board_id:
            raise BackendError(f"List {list_id} isn't on board {board_id}")
        siblings = [c.pos for c in target.cards if c.list_id == list_id and c.id != card.id]
        moved = replace(current.with_list(list_id, self._position(siblings, pos)), board_id=board_id,
                        labels=self._labels_on(target, current.labels),
                        member_ids=tuple(m for m in current.member_ids if m in target.members))
        source.remove_card(card.id)
        target.add_card(moved)
        self._log(moved, "updateCard", list_before=source.list_named(current.list_id),
                  list_after=target.list_named(list_id))
        self._actions[board_id] = [replace(a, card_name=moved.name) if a.card_id == card.id else a
                                   for a in self._actions.get(board_id, [])]
        return moved

    @staticmethod
    def _labels_on(snapshot: BoardSnapshot, labels: tuple[Label, ...]) -> tuple[Label, ...]:
        """The board's own labels that match these by name and colour, as Trello carries labels to another board;
        those it has no match for are left behind."""
        return tuple(found for lb in labels if (found := next(
            (other for other in snapshot.labels if (other.name, other.color) == (lb.name, lb.color)), None)))

    async def copy_card(self, card: Card, list_id: str, name: str, pos: str = "top") -> Card:
        _, current = self._find(card.id)
        target, _ = self._find_list(list_id)
        siblings = [c.pos for c in target.cards if c.list_id == list_id]
        copy_id = next(self._ids)
        checklists = [replace(c, id=next(self._ids), items=tuple(replace(i, id=next(self._ids)) for i in c.items))
                      for c in self._checklists.get(card.id, [])]
        attachments = []
        for a in self._attachments.get(card.id, []):
            attachment_id = next(self._ids)
            url = (f"https://trello.example/1/cards/{copy_id}/attachments/{attachment_id}/download/{a.name}"
                   if a.is_upload else a.url)
            attachments.append(replace(a, id=attachment_id, url=url))
            self._contents[attachment_id] = self._contents.get(a.id, b"")
        copy = replace(
            current, id=copy_id, name=name, list_id=list_id, board_id=target.board.id,
            pos=self._position(siblings, pos), url=f"https://trello.example/c/{copy_id}",
            labels=self._labels_on(target, current.labels),
            member_ids=tuple(m for m in current.member_ids if m in target.members), subscribed=False,
            last_activity=datetime.now(UTC), comment_count=0, checklist=checklist_badge(checklists),
            cover=current.cover if current.cover and current.cover.color else None, votes=0, voted=False,
            attachment_count=len(attachments))
        target.add_card(copy)
        self._comments[copy_id], self._checklists[copy_id], self._attachments[copy_id] = [], checklists, attachments
        if card.id in self._field_values:  # what a copy keeps (see COPY_KEEPS)
            self._field_values[copy_id] = dict(self._field_values[card.id])
        self._stickers[copy_id] = [replace(s, id=next(self._ids)) for s in self._stickers.get(card.id, [])]
        return copy

    async def create_card(self, list_id: str, name: str, desc: str = "", *, pos: str = "bottom") -> Card:
        snapshot = next((s for s in self._boards.values() if any(lst.id == list_id for lst in s.lists)), None)
        if not snapshot:
            raise BackendError(f"No list {list_id}")
        siblings = [c.pos for c in snapshot.cards if c.list_id == list_id]
        card_id = next(self._ids)
        card = Card(card_id, name, list_id, snapshot.board.id, desc,
                    pos=(min(siblings, default=0) - 1) if pos == "top" else (max(siblings, default=0) + 1),
                    url=f"https://trello.example/c/{card_id}", last_activity=datetime.now(UTC))
        snapshot.cards.append(card)
        self._comments[card_id], self._checklists[card_id], self._attachments[card_id] = [], [], []
        return card

    async def lists(self, board_id: str) -> list[CardList]:
        try:
            return list(self._boards[board_id].lists)
        except KeyError:
            raise BackendError(f"No board {board_id}") from None

    async def create_list(self, board_id: str, name: str, pos: str = "bottom") -> CardList:
        snapshot = self._boards.get(board_id)
        if not snapshot:
            raise BackendError(f"No board {board_id}")
        card_list = CardList(next(self._ids), name, board_id, self._position([lst.pos for lst in snapshot.lists], pos))
        snapshot.add_list(card_list)
        return card_list

    async def rename_list(self, card_list: CardList, name: str) -> CardList:
        snapshot, current = self._find_list(card_list.id)
        renamed = replace(current, name=name)
        snapshot.replace_list(renamed)
        return renamed

    async def archive_list(self, card_list: CardList) -> CardList:
        snapshot, current = self._find_list(card_list.id)
        snapshot.lists = [lst for lst in snapshot.lists if lst.id != current.id]  # its cards stay, hidden
        self._closed_lists.setdefault(snapshot.board.id, []).append(current)
        return current

    async def move_list(self, card_list: CardList, pos: str) -> CardList:
        snapshot, current = self._find_list(card_list.id)
        moved = replace(current, pos=self._position([lst.pos for lst in snapshot.lists if lst.id != current.id], pos))
        snapshot.replace_list(moved)
        return moved

    async def create_board(self, name: str) -> Board:
        board_id = next(self._ids)
        slug = "-".join(name.lower().split())
        board = Board(board_id, name, f"https://trello.example/b/{board_id}/{slug}")
        lists = [CardList(next(self._ids), list_name, board_id, n) for n, list_name in enumerate(NEW_BOARD_LISTS)]
        labels = [Label(next(self._ids), "", color) for color in NEW_BOARD_COLOURS]
        self._boards[board_id] = BoardSnapshot(board, lists, [], {ME: MEMBERS[ME]}, labels)
        return board

    async def close_board(self, board_id: str) -> None:
        try:
            self._closed_boards[board_id] = self._boards.pop(board_id)
        except KeyError:
            raise BackendError(f"No board {board_id}") from None

    async def set_starred(self, board: Board, starred: bool) -> Board:
        try:
            snapshot = self._boards[board.id]
        except KeyError:
            raise BackendError(f"No board {board.id}") from None
        snapshot.board = replace(snapshot.board, starred=starred)
        return snapshot.board

    async def set_board_watching(self, board: Board, watching: bool) -> Board:
        try:
            snapshot = self._boards[board.id]
        except KeyError:
            raise BackendError(f"No board {board.id}") from None
        snapshot.board = replace(snapshot.board, subscribed=watching)
        return snapshot.board

    async def set_list_watching(self, card_list: CardList, watching: bool) -> CardList:
        snapshot, current = self._find_list(card_list.id)
        updated = replace(current, subscribed=watching)
        snapshot.replace_list(updated)
        return updated

    async def archive_card(self, card: Card) -> Card:
        snapshot, current = self._find(card.id)
        archived = replace(current, closed=True)
        self._log(archived, "updateCard", old={"closed": False})
        snapshot.remove_card(card.id)
        self._archived.setdefault(snapshot.board.id, []).append(archived)
        return archived

    async def delete_card(self, card_id: str) -> None:
        for cards in self._archived.values():
            if any(c.id == card_id for c in cards):
                cards[:] = [c for c in cards if c.id != card_id]
                break
        else:
            self._find(card_id)[0].remove_card(card_id)
        for things in (self._comments, self._checklists, self._attachments):
            things.pop(card_id, None)

    async def add_comment(self, card_id: str, text: str) -> Comment:
        comment = Comment(next(self._ids), "You", text, datetime.now(UTC), author_id=ME)
        self._comments.setdefault(card_id, []).insert(0, comment)
        for snapshot in self._boards.values():
            if card := snapshot.card(card_id):
                snapshot.replace_card(replace(card, comment_count=card.comment_count + 1))
        return comment

    async def edit_comment(self, card_id: str, comment_id: str, text: str) -> None:
        self._patch_comment(comment_id, lambda c: replace(c, text=text))

    async def delete_comment(self, card_id: str, comment_id: str) -> None:
        if not any(c.id == comment_id for c in self._comments.get(card_id, [])):
            raise BackendError(f"No comment {comment_id}")
        self._comments[card_id] = [c for c in self._comments[card_id] if c.id != comment_id]
        for snapshot in self._boards.values():  # an archived card isn't on its board
            if card := snapshot.card(card_id):
                snapshot.replace_card(replace(card, comment_count=max(card.comment_count - 1, 0)))

    async def search_cards(self, query: str) -> list[CardPreview]:
        """Cards whose name or description has every word of the query, open ones first. Trello's search terms
        (`board:`, `is:open`, ...) aren't interpreted here."""
        words = query.lower().split()
        hits = []
        for snapshot, card in self._cards():
            text = f"{card.name} {card.desc}".lower()
            if words and all(word in text for word in words):
                hits.append(CardPreview(card, snapshot.location(card), dict(snapshot.members),
                                        "card" if card.closed else ""))
        return sorted(hits, key=lambda hit: bool(hit.archived))

    async def me(self) -> Member:
        return MEMBERS[ME]

    async def attachments(self, card_id: str) -> list[Attachment]:
        return list(self._attachments.get(card_id, []))

    async def attach_file(self, card_id: str, path: Path) -> Attachment:
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise BackendError(f"Could not read {path}: {exc.strerror}") from exc
        return self._attach(card_id, self._attachment(card_id, datetime.now(UTC), path.name, None, content))

    async def attach_link(self, card_id: str, url: str, name: str = "") -> Attachment:
        return self._attach(card_id, self._attachment(card_id, datetime.now(UTC), name or url, url, b""))

    async def delete_attachment(self, card_id: str, attachment_id: str) -> None:
        if not any(a.id == attachment_id for a in self._attachments.get(card_id, [])):
            raise BackendError(f"No attachment {attachment_id}")
        self._attachments[card_id] = [a for a in self._attachments[card_id] if a.id != attachment_id]
        self._contents.pop(attachment_id, None)
        snapshot, card = self._find(card_id)
        snapshot.replace_card(replace(card, attachment_count=len(self._attachments[card_id])))

    async def rename_attachment(self, card_id: str, attachment: Attachment, name: str) -> Attachment:
        attachments = self._attachments.get(card_id, [])
        for n, current in enumerate(attachments):
            if current.id == attachment.id:
                attachments[n] = renamed = replace(current, name=name)
                return renamed
        raise BackendError(f"No attachment {attachment.id}")

    async def download_attachment(self, card_id: str, attachment: Attachment, dest: Path) -> None:
        if not attachment.is_upload or attachment.id not in self._contents:
            raise BackendError(f"{attachment.name} isn't an uploaded file")
        try:
            dest.write_bytes(self._contents[attachment.id])
        except OSError as exc:
            raise BackendError(f"Could not write {dest}: {exc.strerror}") from exc

    def _attach(self, card_id: str, attachment: Attachment) -> Attachment:
        self._attachments.setdefault(card_id, []).append(attachment)
        snapshot, card = self._find(card_id)
        snapshot.replace_card(replace(card, attachment_count=len(self._attachments[card_id])))
        return attachment

    async def add_reaction(self, comment_id: str, short_name: str) -> Reaction:
        reaction = self._reaction(ME, short_name)
        self._patch_comment(comment_id, lambda c: replace(c, reactions=(*c.reactions, reaction)))
        return reaction

    async def remove_reaction(self, comment_id: str, reaction_id: str) -> None:
        self._patch_comment(comment_id, lambda c: replace(
            c, reactions=tuple(r for r in c.reactions if r.id != reaction_id)))

    async def set_description(self, card: Card, desc: str) -> Card:
        snapshot, current = self._find(card.id)
        updated = replace(current, desc=desc)
        snapshot.replace_card(updated)
        return updated

    async def labels(self, board_id: str) -> list[Label]:
        return list((await self.board_snapshot(board_id)).labels)

    async def members(self, board_id: str) -> list[Member]:
        return list((await self.board_snapshot(board_id)).members.values())

    async def add_label(self, card: Card, label: Label) -> Card:
        snapshot, current = self._find(card.id)
        updated = replace(current, labels=(*current.labels, label))
        snapshot.replace_card(updated)
        self._log(updated, "addLabelToCard", label_name=label.name)
        return updated

    async def remove_label(self, card: Card, label: Label) -> Card:
        snapshot, current = self._find(card.id)
        updated = replace(current, labels=tuple(lb for lb in current.labels if lb.id != label.id))
        snapshot.replace_card(updated)
        return updated

    async def add_member(self, card: Card, member_id: str) -> Card:
        snapshot, current = self._find(card.id)
        if member_id not in snapshot.members:
            raise BackendError("That member isn't on this board")
        if member_id in current.member_ids:
            return current
        updated = replace(current, member_ids=(*current.member_ids, member_id))
        snapshot.replace_card(updated)
        return updated

    async def remove_member(self, card: Card, member_id: str) -> Card:
        snapshot, current = self._find(card.id)
        updated = replace(current, member_ids=tuple(m for m in current.member_ids if m != member_id))
        snapshot.replace_card(updated)
        return updated

    async def set_watching(self, card: Card, watching: bool) -> Card:
        snapshot, current = self._find(card.id)
        updated = replace(current, subscribed=watching)
        snapshot.replace_card(updated)
        return updated

    async def add_vote(self, card: Card, member_id: str) -> Card:
        return self._vote(card, member_id, True)

    async def remove_vote(self, card: Card, member_id: str) -> Card:
        return self._vote(card, member_id, False)

    def _vote(self, card: Card, member_id: str, voting: bool) -> Card:
        snapshot, current = self._find(card.id)
        if snapshot.board.id not in VOTING_BOARDS:
            raise BackendError(VOTE_REFUSED.format("Voting isn't turned on for this board"))
        voters = self._voters.setdefault(card.id, set())
        if voting:
            voters.add(member_id)
        else:
            voters.discard(member_id)
        return self._change(current, votes=len(voters), voted=ME in voters)

    async def set_due(self, card: Card, due: datetime | None) -> Card:
        updated = self._change(card, due=due)
        self._log(updated, "updateCard", old={"due": when_text(card.due)})
        return updated

    async def set_start(self, card: Card, start: datetime | None) -> Card:
        return self._change(card, start=start)

    async def set_due_complete(self, card: Card, complete: bool) -> Card:
        return self._change(card, due_complete=complete)

    async def rename_card(self, card: Card, name: str) -> Card:
        current = self._find(card.id)[1]
        updated = self._change(card, name=name)
        self._log(updated, "updateCard", old={"name": current.name})
        return updated

    def _change(self, card: Card, **fields: object) -> Card:
        snapshot, current = self._find(card.id)
        updated = replace(current, **fields)
        snapshot.replace_card(updated)
        return updated

    async def set_cover(self, card: Card, *, color: str | None = None, attachment_id: str | None = None) -> Card:
        return self._change(card, cover=Cover(color, None) if color else Cover(None, attachment_id))

    async def remove_cover(self, card: Card) -> Card:
        return self._change(card, cover=None)

    async def archived_cards(self, board_id: str) -> list[Card]:
        cards = self._archived.get(board_id, [])
        return sorted(cards, key=lambda c: c.last_activity or datetime.min.replace(tzinfo=UTC), reverse=True)

    async def restore_card(self, card: Card) -> Card:
        for board_id, cards in self._archived.items():
            if found := next((c for c in cards if c.id == card.id), None):
                cards.remove(found)
                restored = replace(found, closed=False)
                self._boards[board_id].cards.append(restored)
                return restored
        raise BackendError(f"Card {card.id} isn't archived")

    async def create_label(self, board_id: str, name: str, color: str | None) -> Label:
        label = Label(next(self._ids), name, color)
        self._boards[board_id].labels.append(label)
        return label

    def _relabel(self, label_id: str, new: Label | None) -> None:
        """Replace the label (by id) on its board and every card there, archived ones too; drop it if `new` is None."""
        def patch(labels: tuple[Label, ...]) -> tuple[Label, ...]:
            return tuple(new if new and lb.id == label_id else lb for lb in labels if new or lb.id != label_id)

        for board_id, snapshot in self._boards.items():
            if any(lb.id == label_id for lb in snapshot.labels):
                snapshot.labels = list(patch(tuple(snapshot.labels)))
                for card in [*snapshot.cards, *self._archived.get(board_id, [])]:
                    if any(lb.id == label_id for lb in card.labels):
                        updated = replace(card, labels=patch(card.labels))
                        if card.closed:
                            self._archived[board_id] = [updated if c.id == card.id else c
                                                        for c in self._archived[board_id]]
                        else:
                            snapshot.replace_card(updated)
                return
        raise BackendError(f"No label {label_id}")

    async def update_label(self, label: Label, *, name: str | None = None, color: str | None = UNSET) -> Label:
        updated = replace(label, **({"name": name} if name is not None else {}),
                          **({} if color is UNSET else {"color": color}))
        self._relabel(label.id, updated)
        return updated

    async def delete_label(self, label_id: str) -> None:
        self._relabel(label_id, None)

    async def checklists(self, card_id: str) -> list[Checklist]:
        return list(self._checklists.get(card_id, []))

    async def set_check_item(self, card_id: str, item: CheckItem, checked: bool) -> CheckItem:
        updated = replace(item, checked=checked)
        if card := next((c for _, c in self._cards() if c.id == card_id), None):
            self._log(card, "updateCheckItemStateOnCard", item_name=item.name,
                      item_state="complete" if checked else "incomplete")
        self._checklists[card_id] = [c.with_item(updated) if any(i.id == item.id for i in c.items) else c
                                     for c in self._checklists.get(card_id, [])]
        return updated

    async def add_check_item(self, checklist_id: str, name: str) -> CheckItem:
        for checklists in self._checklists.values():
            for n, checklist in enumerate(checklists):
                if checklist.id == checklist_id:
                    item = CheckItem(next(self._ids), name, pos=max((i.pos for i in checklist.items), default=-1) + 1)
                    checklists[n] = checklist.with_item(item)
                    return item
        raise BackendError(f"No checklist {checklist_id}")

    async def create_checklist(self, card_id: str, name: str) -> Checklist:
        existing = self._checklists.get(card_id, [])
        checklist = Checklist(next(self._ids), name, pos=max((c.pos for c in existing), default=-1) + 1)
        self._checklists.setdefault(card_id, []).append(checklist)
        return checklist

    def _find_item(self, card_id: str, item_id: str) -> tuple[list[Checklist], int, Checklist, CheckItem]:
        checklists = self._checklists.get(card_id, [])
        for n, checklist in enumerate(checklists):
            if item := next((i for i in checklist.items if i.id == item_id), None):
                return checklists, n, checklist, item
        raise BackendError(f"No check item {item_id}")

    async def update_check_item(self, card_id: str, item: CheckItem, *, name: str | None = None,
                                pos: str | None = None, due: datetime | None = UNSET,
                                member_id: str | None = UNSET) -> CheckItem:
        checklists, n, checklist, current = self._find_item(card_id, item.id)
        changes: dict[str, object] = {}
        if name is not None:
            changes["name"] = name
        if pos is not None:
            changes["pos"] = self._position([i.pos for i in checklist.items if i.id != item.id], pos)
        if due is not UNSET:
            changes["due"] = due
        if member_id is not UNSET:
            changes["member_id"] = member_id or ""
        updated = replace(current, **changes)
        checklists[n] = checklist.with_item(updated).in_order()
        return updated

    async def delete_check_item(self, card_id: str, item_id: str) -> None:
        checklists, n, checklist, _ = self._find_item(card_id, item_id)
        checklists[n] = checklist.without_item(item_id)

    def _find_checklist(self, checklist_id: str) -> tuple[list[Checklist], int]:
        for checklists in self._checklists.values():
            for n, checklist in enumerate(checklists):
                if checklist.id == checklist_id:
                    return checklists, n
        raise BackendError(f"No checklist {checklist_id}")

    async def update_checklist(self, checklist: Checklist, *, name: str | None = None,
                               pos: str | None = None) -> Checklist:
        checklists, n = self._find_checklist(checklist.id)
        current = checklists[n]
        changes: dict[str, object] = {}
        if name is not None:
            changes["name"] = name
        if pos is not None:
            changes["pos"] = self._position([c.pos for c in checklists if c.id != current.id], pos)
        updated = replace(current, **changes)
        checklists[n] = updated
        checklists.sort(key=lambda c: c.pos)
        return updated

    async def delete_checklist(self, checklist_id: str) -> None:
        checklists, n = self._find_checklist(checklist_id)
        del checklists[n]

    async def custom_fields(self, board_id: str) -> list[CustomField]:
        if board_id not in self._boards:
            raise BackendError(f"No board {board_id}")
        return sorted(self._custom_fields.get(board_id, []), key=lambda f: f.pos)

    async def card_extras(self, card_id: str) -> CardExtras:
        self._find(card_id)
        return CardExtras(tuple(self._stickers.get(card_id, ())), tuple(self._field_values.get(card_id, {}).values()))

    async def set_custom_field(self, card_id: str, field: CustomField, value: FieldValue | None) -> None:
        snapshot, _ = self._find(card_id)
        if not any(f.id == field.id for f in self._custom_fields.get(snapshot.board.id, [])):
            raise BackendError(f"“{field.name}” isn't a custom field of this board")
        if value is None:
            self._field_values.get(card_id, {}).pop(field.id, None)
        else:
            self._field_values.setdefault(card_id, {})[field.id] = replace(value, field_id=field.id)

    async def add_sticker(self, card_id: str, image: str, *, left: float = 0, z_index: int = 0) -> Sticker:
        self._find(card_id)
        sticker = Sticker(next(self._ids), image, 0, left, z_index)
        self._stickers.setdefault(card_id, []).append(sticker)
        return sticker

    async def remove_sticker(self, card_id: str, sticker_id: str) -> None:
        if not any(s.id == sticker_id for s in self._stickers.get(card_id, [])):
            raise BackendError(f"No sticker {sticker_id}")
        self._stickers[card_id] = [s for s in self._stickers[card_id] if s.id != sticker_id]

    async def notifications(self) -> list[Notification]:
        return list(self._notifications)

    async def mark_notifications_read(self, ids: list[str]) -> None:
        self._notifications = [replace(n, unread=False) if n.id in ids else n for n in self._notifications]

    async def mark_all_notifications_read(self) -> None:
        self._notifications = [replace(n, unread=False) for n in self._notifications]

    async def aclose(self) -> None:
        pass
