"""How models look on screen: one place, so every view shows a card the same way."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from rich.text import Text

from tui_trello import when
from tui_trello.emoji import with_emoji
from tui_trello.models import Action, Card, CardContext, CustomField, FieldValue, Label, Notification, format_number
from tui_trello.ui.bidi import BidiText, cut, visual

BELL = "🔔"  # U+1F514, two cells wide; the top bar's bell and every unread mark
COVER_BAR = "▀"  # a colour cover, drawn as this many cells of it above the card's name
COVER_WIDTH = 8
IMAGE_COVER = "🖼"  # an image cover, drawn before the name
BELL_COLOUR = "red"  # the colour of `BELL` and its count


def label_chips(labels: tuple[Label, ...] | list[Label]) -> Text:
    text = Text()
    for label in labels:
        name = with_emoji(label.name) or " "
        text.append_text(visual(Text(f" {name} ", style=f"bold black on {label.rich_colour}")))
        text.append(" ")
    return text


def label_dots(labels: tuple[Label, ...]) -> Text:
    """A compact form for narrow rows: one coloured block per label."""
    return Text.assemble(*(("▌", label.rich_colour) for label in labels))


def due_badge(due: datetime | None, complete: bool, now: datetime | None = None) -> Text:
    """The due badge, in local time (see `when.compact`): red with `!` once the time has passed, yellow within two
    days, green with `✓` when complete. For a card and for a check item alike."""
    if due is None:
        return Text("")
    now = now or datetime.now(UTC)
    shown = when.compact(due, now)
    if complete:
        return Text(f"✓ {shown}", style="green")
    if due < now:
        return Text(f"! {shown}", style="bold red")
    days = (due.astimezone().date() - now.astimezone().date()).days
    return Text(f"◷ {shown}", style="yellow" if days <= 2 else "dim")


def due_text(card: Card, now: datetime | None = None) -> Text:
    """The card's due badge."""
    return due_badge(card.due, card.due_complete, now)


def dates_line(card: Card, now: datetime | None = None) -> Text:
    """The card pane's dates: due (with how long, and whether complete), start, when it was made, last activity; one
    per line, a missing date leaves its line out."""
    now = now or datetime.now(UTC)
    lines: list[Text] = []
    if card.due:
        line = Text.assemble(("Due ", "dim"), when.format_when(card.due), (f" · {when.relative(card.due, now)}", "dim"))
        if card.due_complete:
            line.append(" · complete", style="green")
        lines.append(line)
    if card.start:
        lines.append(Text.assemble(("Start ", "dim"), when.format_when(card.start, False)))
    if card.created:
        lines.append(Text.assemble(("Created ", "dim"), when.stamp(card.created, now)))
    if card.last_activity:
        lines.append(Text.assemble(("Last activity ", "dim"), when.stamp(card.last_activity, now),
                                   (f" · {when.relative(card.last_activity, now)}", "dim")))
    return Text("\n").join(lines)


def field_text(field: CustomField, value: FieldValue | None, now: datetime | None = None) -> Text:
    """A custom field's value: a number without a trailing `.0`, a date as `when.stamp` writes it, ✓ or ✗ for a tick
    box, a list option in its colour; a dim `–` for none."""
    empty = Text("–", style="dim")
    if value is None:
        return empty
    match field.type:
        case "number":
            return Text(format_number(value.number)) if value.number is not None else empty
        case "date":
            return Text(when.stamp(value.date, now or datetime.now(UTC))) if value.date else empty
        case "checkbox":
            return Text("✓", style="green") if value.checked else Text("✗", style="dim")
        case "list":
            option = field.option(value.option_id)
            return Text(option.text, style=option.rich_colour) if option else empty
        case _:
            return visual(Text(value.text)) if value.text else empty


def unread_badge(count: int) -> Text:
    """A bell and the number of unread notifications on a board, list or card; blank for none."""
    return Text(f"{BELL}{count}", style=f"bold {BELL_COLOUR}") if count else Text("")


def badges(card: Card, now: datetime | None = None, *, due: bool = True, unread: int = 0) -> Text:
    parts = Text()
    if unread:
        parts.append_text(unread_badge(unread))
        parts.append(" ")
    if card.subscribed:
        parts.append("👀 ")
    if card.votes:
        parts.append(f"👍{card.votes} ", style="bold" if card.voted else "dim")
    if card.comment_count:
        parts.append(f"✎{card.comment_count} ", style="dim")
    checked, total = card.checklist
    if total:
        parts.append(f"☑{checked}/{total} ", style="green" if checked == total else "dim")
    if card.attachment_count:
        parts.append(f"📎{card.attachment_count} ", style="dim")
    if due:
        if card.start:
            parts.append(f"▷ {when.compact(card.start, now or datetime.now(UTC))} ", style="dim")
        parts.append_text(due_text(card, now))
    return parts


def members_text(card: Card, context: CardContext) -> Text:
    initials = [visual(Text(context.members[m].initials, style="cyan")) for m in card.member_ids
                if m in context.members]
    return Text(" ", style="cyan").join(initials)


def card_block(card: Card, context: CardContext, now: datetime | None = None, unread: int = 0) -> BidiText:
    """A card summary for columns: the name (wrapped), then labels, badges (`unread` notifications first) and
    members."""
    block = Text(style="bold")
    if card.cover and card.cover.color:
        block.append(COVER_BAR * COVER_WIDTH + "\n", style=card.cover.rich_colour)
    elif card.cover:
        block.append(IMAGE_COVER + " ")
    block.append(with_emoji(card.name))
    meta = Text.assemble(label_dots(card.labels), " " if card.labels else "", badges(card, now, unread=unread), " ",
                         members_text(card, context))
    if meta.plain.strip():
        block.append("\n")
        block.append_text(meta)
    return BidiText(block)


# What happened, by Trello notification type: "{who} <verb> <card>". The rest read as their type, split into words.
NOTIFICATION_VERBS = {
    "mentionedOnCard": "mentioned you on",
    "commentCard": "commented on",
    "addedToCard": "added you to",
    "removedFromCard": "removed you from",
    "changeCard": "moved",
    "createdCard": "created",
    "addAttachmentToCard": "attached a file to",
    "updateCheckItemStateOnCard": "ticked an item on",
    "addedToBoard": "added you to the board",
    "addAdminToBoard": "made you an admin of the board",
    "invitedToBoard": "invited you to the board",
    "closeBoard": "closed the board",
    "addedToOrganization": "added you to a workspace",
}


def notification_summary(notification: Notification) -> str:
    """One line in plain words: "Grace Hopper mentioned you on Move cards between lists"."""
    n = notification
    if n.type == "cardDueSoon":
        return f"{with_emoji(n.card_name)} is due soon"
    if n.type == "reactionAdded":
        emoji = "".join(n.reactions)
        card = with_emoji(n.card_name)
        return f"{n.creator or 'Someone'} reacted {emoji + ' ' if emoji else ''}to your comment on {card}"
    verb = NOTIFICATION_VERBS.get(n.type) or re.sub(r"(?<!^)(?=[A-Z])", " ", n.type).lower()
    subject = with_emoji(n.card_name if n.card_id else n.board_name)
    line = " ".join(part for part in (n.creator or "Trello", verb, subject) if part)
    if n.type == "changeCard" and n.list_name:
        line += f" to {with_emoji(n.list_name)}"
    return line


# What an action did to a card, by Trello's type: (before the card, after it). The rest read as their type, split into
# words ("moveCardToBoard" is "move card to board").
ACTION_VERBS = {
    "createCard": "created {card}", "copyCard": "copied {card}", "deleteCard": "deleted {card}",
    "moveCardToBoard": "moved {card} to this board", "moveCardFromBoard": "moved {card} to another board",
    "addChecklistToCard": "added a checklist to {card}", "removeChecklistFromCard": "removed a checklist from {card}",
    "convertToCardFromCheckItem": "made a card from an item of {card}",
}
# What an action did to a list or a board (no card in it), by Trello's type; the rest read as their type in words.
LIST_BOARD_VERBS = {
    "createList": "created the list", "updateList": "updated the list", "moveListFromBoard": "moved away the list",
    "moveListToBoard": "moved in the list", "updateBoard": "updated the board", "createBoard": "created the board",
    "addMemberToBoard": "added {member} to the board", "removeMemberFromBoard": "removed {member} from the board",
    "makeAdminOfBoard": "made {member} an admin of the board",
    "makeNormalMemberOfBoard": "made {member} a normal member of the board",
    "makeObserverOfBoard": "made {member} an observer of the board",
    "unconfirmedBoardInvitation": "invited {member} to the board",
}
ACTION_TEXT = 60  # cells of a comment an action's sentence shows


def type_words(action_type: str) -> str:
    """Trello's camel-case action type in words: "enableSomethingNew" is "enable something new"."""
    return re.sub(r"(?<!^)(?=[A-Z])", " ", action_type).lower()


def action_summary(action: Action, on_card: bool = False) -> str:
    """One line in plain words: "Grace Hopper moved “Split backend from UI” from Doing to Review". With `on_card`
    (a history of one card) the card is "the card"."""
    a = action
    if not a.card_id and not on_card:  # a list's or a board's: it has no card to quote
        name = a.list_name if "List" in a.type else a.board_name
        if verb := LIST_BOARD_VERBS.get(a.type):
            verb = verb.format(member=a.member_name or "a member")
        else:  # a type with no sentence of its own: in words, with the member it was done to, if any
            verb = type_words(a.type) + (f" ({a.member_name})" if a.member_name else "")
        return " ".join(part for part in (a.creator or "Trello", verb, f"“{with_emoji(name)}”" if name else "") if part)
    subject = "the card" if on_card else f"“{with_emoji(a.card_name)}”"
    old = a.old
    if a.type == "updateCard":
        if a.list_before and a.list_after:
            before, after = f"moved {subject}", f"from {with_emoji(a.list_before)} to {with_emoji(a.list_after)}"
        elif "name" in old:
            before, after = f"renamed {subject}", f"from “{with_emoji(str(old['name']))}”"
        elif "closed" in old:
            before, after = ("restored" if old["closed"] else "archived"), subject
        elif "due" in old:
            before, after = f"changed the due date of {subject}", ""
        elif "dueComplete" in old:
            before, after = f"changed whether the due date of {subject} is complete", ""
        elif "start" in old:
            before, after = f"changed the start date of {subject}", ""
        elif "desc" in old:
            before, after = f"edited the description of {subject}", ""
        else:
            before, after = f"updated {subject}", ""
    elif a.type == "commentCard":
        before, after = f"commented on {subject}:", f"“{cut(' '.join(with_emoji(a.text).split()), ACTION_TEXT)}”"
    elif a.type in ("addMemberToCard", "removeMemberFromCard"):
        added = a.type == "addMemberToCard"
        before, after = f"{'added' if added else 'removed'} {a.member_name or 'a member'}", (
            f"to {subject}" if added else f"from {subject}")
    elif a.type in ("addLabelToCard", "removeLabelFromCard"):
        added = a.type == "addLabelToCard"
        before, after = f"{'added' if added else 'removed'} the label {with_emoji(a.label_name) or 'with no name'}", (
            f"to {subject}" if added else f"from {subject}")
    elif a.type in ("addAttachmentToCard", "deleteAttachmentFromCard"):
        added = a.type == "addAttachmentToCard"
        before, after = f"{'attached' if added else 'removed'} {with_emoji(a.attachment_name)}", (
            f"to {subject}" if added else f"from {subject}")
    elif a.type == "updateCheckItemStateOnCard":
        state = "unticked" if a.item_state == "incomplete" else "ticked"
        before, after = f"{state} “{with_emoji(a.item_name)}”", f"on {subject}"
    elif a.type == "createCheckItem":
        before, after = f"added “{with_emoji(a.item_name)}” to a checklist on", subject
    elif a.type in ACTION_VERBS:
        before, after = ACTION_VERBS[a.type].format(card=subject), ""
    else:
        before, after = type_words(a.type), subject
    return " ".join(part for part in (a.creator or "Trello", before, after) if part)


def ago(date: datetime | None, now: datetime | None = None) -> str:
    if date is None:
        return ""
    seconds = ((now or datetime.now(UTC)) - date).total_seconds()
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return "now"
