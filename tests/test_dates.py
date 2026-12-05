"""Dates and times on cards and comments: the compact badges, the card pane's dates line, comment headers."""

import time as clock
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from helpers import settle
from tui_trello import when
from tui_trello.models import Card, Comment, created_at
from tui_trello.ui import render
from tui_trello.ui.widgets.card_view import CardView


@pytest.fixture(params=["Asia/Singapore", "Pacific/Auckland"])
def zone(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("TZ", request.param)
    clock.tzset()
    yield request.param
    monkeypatch.undo()
    clock.tzset()


@pytest.fixture
def singapore(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TZ", "Asia/Singapore")
    clock.tzset()
    yield
    monkeypatch.undo()
    clock.tzset()


def local(zone_hours: int, *args: int) -> datetime:
    """A datetime at `args` (year, month, day, hour, minute) in a fixed zone `zone_hours` east of UTC."""
    from datetime import timezone

    return datetime(*args, tzinfo=timezone(timedelta(hours=zone_hours)))


def test_compact_is_a_time_today_a_day_this_year_and_a_year_otherwise(singapore) -> None:
    now = local(8, 2026, 12, 5, 10, 0)
    assert when.compact(local(8, 2026, 12, 5, 17, 0), now) == "17:00"
    assert when.compact(local(8, 2026, 12, 20, 17, 0), now) == "20 Dec"
    assert when.compact(local(8, 2027, 1, 2, 17, 0), now) == "02 Jan 2027"
    assert when.compact(local(8, 2025, 12, 30, 17, 0), now) == "30 Dec 2025"


def test_compact_converts_to_local_time(singapore) -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    assert when.compact(datetime(2026, 12, 5, 23, 0, tzinfo=UTC), now) == "06 Dec"  # 07:00 on the 6th in Singapore


def test_compact_across_a_year_boundary_in_auckland(monkeypatch) -> None:
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    clock.tzset()
    try:
        now = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)  # 21:00 on the 31st in Auckland (NZDT, +13)
        assert when.compact(datetime(2026, 12, 31, 12, 0, tzinfo=UTC), now) == "01 Jan 2027"  # 01:00 next day
        assert when.compact(datetime(2026, 12, 31, 9, 0, tzinfo=UTC), now) == "22:00"
    finally:
        monkeypatch.undo()
        clock.tzset()


def test_compact_uses_the_zone_rules_of_the_date_across_a_dst_change(monkeypatch) -> None:
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    clock.tzset()
    try:
        now = datetime(2026, 4, 1, 0, 0, tzinfo=UTC)
        # NZ DST ended on 5 April 2026: 03:00 NZDT became 02:00 NZST. 2026-04-04T13:00Z is 02:00 NZDT the 5th.
        assert when.stamp(datetime(2026, 4, 4, 13, 0, tzinfo=UTC), now) == "05 Apr 02:00"
        assert when.stamp(datetime(2026, 4, 5, 13, 0, tzinfo=UTC), now) == "06 Apr 01:00"  # NZST, +12
    finally:
        monkeypatch.undo()
        clock.tzset()


def test_stamp_has_the_year_only_when_it_is_not_this_year(zone) -> None:
    now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
    assert when.stamp(datetime(2026, 6, 15, 12, 0, tzinfo=UTC), now) in ("15 Jun 20:00", "16 Jun 00:00")
    assert "2025" in when.stamp(datetime(2025, 6, 15, 12, 0, tzinfo=UTC), now)


@pytest.mark.parametrize("delta, expected", [
    (timedelta(seconds=10), "just now"), (timedelta(minutes=-5), "5 minutes ago"),
    (timedelta(minutes=-1), "1 minute ago"), (timedelta(hours=3), "in 3 hours"),
    (timedelta(days=-2), "2 days ago"), (timedelta(days=21), "in 3 weeks"), (timedelta(days=-90), "3 months ago"),
    (timedelta(days=800), "in 2 years"),
])
def test_relative(delta: timedelta, expected: str) -> None:
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    assert when.relative(now + delta, now) == expected


def card(**fields) -> Card:
    return Card("c1", "Card", "l1", "b1", **fields)


def test_due_badge_today_this_year_next_year(singapore) -> None:
    now = datetime(2026, 12, 5, 2, 0, tzinfo=UTC)  # 10:00 in Singapore
    assert render.due_text(card(due=datetime(2026, 12, 5, 9, 0, tzinfo=UTC)), now).plain == "◷ 17:00"
    assert render.due_text(card(due=datetime(2026, 12, 20, 9, 0, tzinfo=UTC)), now).plain == "◷ 20 Dec"
    assert render.due_text(card(due=datetime(2027, 1, 20, 9, 0, tzinfo=UTC)), now).plain == "◷ 20 Jan 2027"


def test_due_badge_is_local_time(singapore) -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    assert render.due_text(card(due=datetime(2026, 12, 5, 23, 0, tzinfo=UTC)), now).plain == "◷ 06 Dec"


def test_due_badge_passed_earlier_today_is_red_with_the_time(singapore) -> None:
    now = datetime(2026, 12, 5, 8, 0, tzinfo=UTC)  # 16:00
    text = render.due_text(card(due=datetime(2026, 12, 5, 3, 30, tzinfo=UTC)), now)  # 11:30
    assert text.plain == "! 11:30" and "red" in str(text.style)


def test_due_badge_complete_is_a_tick_even_when_passed(singapore) -> None:
    now = datetime(2026, 12, 5, 8, 0, tzinfo=UTC)
    text = render.due_text(card(due=datetime(2026, 12, 5, 3, 30, tzinfo=UTC), due_complete=True), now)
    assert text.plain == "✓ 11:30" and text.style == "green"


def test_start_badge_follows_the_same_rule(singapore) -> None:
    now = datetime(2026, 12, 5, 2, 0, tzinfo=UTC)
    shown = render.badges(card(start=datetime(2026, 12, 5, 9, 0, tzinfo=UTC)), now).plain
    assert shown == "▷ 17:00 "


def test_no_due_date_shows_nothing() -> None:
    assert render.due_text(card()).plain == ""


def test_dates_line(singapore) -> None:
    now = datetime(2026, 12, 5, 2, 0, tzinfo=UTC)
    shown = render.dates_line(card(
        due=datetime(2026, 12, 5, 9, 0, tzinfo=UTC), due_complete=True, start=datetime(2026, 12, 3, 4, 0, tzinfo=UTC),
        created=datetime(2026, 11, 12, 1, 14, tzinfo=UTC), last_activity=datetime(2026, 12, 5, 0, 12, tzinfo=UTC)),
        now).plain
    assert shown.splitlines() == [
        "Due Sat 05 Dec 2026 17:00 · in 7 hours · complete", "Start Thu 03 Dec 2026",
        "Created 12 Nov 09:14", "Last activity 05 Dec 08:12 · 1 hour ago"]


def test_dates_line_leaves_out_missing_dates() -> None:
    assert render.dates_line(card()).plain == ""


def test_created_at_reads_an_object_id_and_not_a_demo_id() -> None:
    assert created_at("507f1f77bcf86cd799439011") == datetime(2012, 10, 17, 21, 13, 27, tzinfo=UTC)
    assert created_at("id12") is None
    assert Card.from_api({"id": "507f1f77bcf86cd799439011", "name": "x", "idList": "l"}).created == datetime(
        2012, 10, 17, 21, 13, 27, tzinfo=UTC)


def test_a_comment_knows_when_it_was_edited() -> None:
    data = {"id": "a", "data": {"text": "hi", "dateLastEdited": "2026-12-05T09:00:00.000Z"},
            "date": "2026-12-05T08:00:00.000Z", "memberCreator": {"fullName": "Ada"}}
    assert Comment.from_api(data).edited == datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
    del data["data"]["dateLastEdited"]
    assert Comment.from_api(data).edited is None


async def test_a_comment_header_shows_local_time_ago_and_edited(app, singapore) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        view = app.screen.query_one(CardView)
        now = datetime.now(UTC)
        comment = Comment("k1", "Ada Lovelace", "text", now - timedelta(hours=2), edited=now - timedelta(hours=1))
        header = view.comment_body(comment, "m1").renderables[0].plain
        assert "2 hours ago" in header and header.endswith("· edited")
        assert when.stamp(comment.date, now) in header
        plain = view.comment_body(replace(comment, edited=None), "m1").renderables[0].plain
        assert "edited" not in plain
        await settle(pilot)


async def test_the_card_pane_has_the_dates_line(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j", "l", "j")  # Next up, "Keyboard shortcut cheat sheet"
        await settle(pilot)
        card_ = app.screen.current_card()
        meta = str(app.screen.query_one("#card-meta").content)
        assert "Due " in meta and "Created " in meta and "Last activity " in meta
        assert card_.created is not None
