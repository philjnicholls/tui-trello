"""Reading and writing the dates a user types ("fri", "3 dec 17:00", "+2w"). Pure: no Textual, no I/O."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta

DEFAULT_HOUR = 12

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]

TIME = re.compile(r"(?:(\d{1,2}):(\d{2})|(\d{1,2})(?::(\d{2}))?\s*([ap]m))\Z")
RELATIVE = re.compile(r"\+(\d+)([dw]?)\Z")
ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})\Z")


def parse_when(text: str, now: datetime) -> datetime:
    """The moment `text` names, as an aware datetime in the local zone, whose rules for that date apply (a date
    across a DST change keeps its wall-clock time). `now` is aware local time. Raises ValueError for text it can't
    read or a date out of range. Without a time, noon."""
    try:
        return read_when(text, now)
    except OverflowError as exc:  # +99999999999d, or a date past the year 9999
        raise ValueError("date out of range") from exc


def read_when(text: str, now: datetime) -> datetime:
    words = text.strip().lower().split()
    if not words:
        raise ValueError("empty")
    clock = None
    # A time is the last word (`17:00`, `5pm`) or the last two (`5 pm`).
    for count in (2, 1):
        if len(words) >= count and (match := TIME.match(" ".join(words[-count:]))):
            clock = read_time(match)
            words = words[:-count]
            break
    if not words:  # a time on its own: today
        day = now.date()
    else:
        day = read_day(words, now)
    return datetime.combine(day, clock or time(DEFAULT_HOUR)).astimezone()


def read_time(match: re.Match[str]) -> time:
    if match[5]:
        hour, minute = int(match[3]), int(match[4] or 0)
        if not 1 <= hour <= 12:
            raise ValueError("hour")
        hour = hour % 12 + (12 if match[5] == "pm" else 0)
    else:
        hour, minute = int(match[1]), int(match[2])
    if hour > 23 or minute > 59:
        raise ValueError("time")
    return time(hour, minute)


def month_of(word: str) -> int | None:
    if len(word) >= 3:
        for n, name in enumerate(MONTHS, 1):
            if name.startswith(word):
                return n
    return None


def weekday_of(word: str) -> int | None:
    if len(word) >= 3:
        for n, name in enumerate(WEEKDAYS):
            if name.startswith(word):
                return n
    return None


def read_day(words: list[str], now: datetime) -> date:
    today = now.date()
    if len(words) == 1:
        word = words[0]
        if word == "today":
            return today
        if word == "tomorrow":
            return today + timedelta(days=1)
        if match := RELATIVE.match(word):
            return today + timedelta(days=int(match[1]) * (7 if match[2] == "w" else 1))
        if match := ISO.match(word):
            return datetime(int(match[1]), int(match[2]), int(match[3])).date()  # ValueError if not a date
        if (weekday := weekday_of(word)) is not None:
            return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)
    if len(words) == 2:
        first, second = words
        if first.isdigit() and (month := month_of(second)):
            return this_or_next_year(today, month, int(first))
        if second.isdigit() and (month := month_of(first)):
            return this_or_next_year(today, month, int(second))
    raise ValueError(f"can't read {' '.join(words)!r} as a date")


def this_or_next_year(today: date, month: int, day: int) -> date:
    """`day` of `month` this year, or next year if that has passed."""
    found = datetime(today.year, month, day).date()  # ValueError for 32 dec
    return found if found >= today else datetime(today.year + 1, month, day).date()


def format_when(value: datetime, time: bool = True) -> str:
    """`Wed 03 Dec 2026 12:00`, in local time."""
    return value.astimezone().strftime("%a %d %b %Y" + (" %H:%M" if time else ""))


def editable(value: datetime) -> str:
    """`2026-12-03 12:00`, in local time: what a prompt is filled with, and `parse_when` reads back."""
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


def to_api(value: datetime | None) -> str | None:
    """Trello's form: UTC, `2026-12-03T04:00:00.000Z`."""
    return None if value is None else value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def compact(value: datetime, now: datetime) -> str:
    """A date for a narrow badge, in local time: `17:00` if it is today, `05 Dec` this year, `05 Dec 2027` otherwise."""
    local, today = value.astimezone(), now.astimezone()
    if local.date() == today.date():
        return f"{local:%H:%M}"
    return f"{local:%d %b}" if local.year == today.year else f"{local:%d %b %Y}"


def stamp(value: datetime, now: datetime) -> str:
    """A moment, in local time: `05 Dec 14:03`, with the year when it isn't this year."""
    local = value.astimezone()
    if local.year != now.astimezone().year:
        return f"{local:%d %b} {local.year} {local:%H:%M}"
    return f"{local:%d %b %H:%M}"


def relative(value: datetime, now: datetime) -> str:
    """How long ago or until: `just now`, `5 minutes ago`, `in 3 hours`, `2 days ago`, `in 3 weeks`."""
    seconds = int((value - now).total_seconds())
    size = abs(seconds)
    if size < 60:
        return "just now"
    for name, length, limit in (("minute", 60, 3600), ("hour", 3600, 86400), ("day", 86400, 14 * 86400),
                                ("week", 7 * 86400, 60 * 86400), ("month", 30 * 86400, 365 * 86400)):
        if size < limit:
            unit, n = name, size // length
            break
    else:
        unit, n = "year", size // (365 * 86400)
    words = f"{n} {unit}{'s' if n != 1 else ''}"
    return f"in {words}" if seconds > 0 else f"{words} ago"
