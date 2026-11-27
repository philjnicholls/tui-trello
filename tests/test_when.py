import time as clock
from datetime import datetime, timedelta, timezone

import pytest

from tui_trello import when

NOW = datetime(2026, 11, 25, 10, 0, tzinfo=timezone(timedelta(hours=8)))  # a Wednesday


def use_zone(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("TZ", name)
    clock.tzset()


@pytest.fixture(autouse=True)
def singapore(monkeypatch: pytest.MonkeyPatch):
    """The local zone is NOW's +08:00, with no DST."""
    use_zone(monkeypatch, "Asia/Singapore")
    yield
    monkeypatch.undo()
    clock.tzset()


def at(day: int, month: int = 11, hour: int = 12, minute: int = 0, year: int = 2026) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NOW.tzinfo)


@pytest.mark.parametrize("text, expected", [
    ("today", at(25)), ("tomorrow", at(26)), ("fri", at(27)), ("friday", at(27)), ("wed", at(2, 12)),
    ("+3", at(28)), ("+3d", at(28)), ("+2w", at(9, 12)), ("3 dec", at(3, 12)), ("dec 3", at(3, 12)),
    ("3 december", at(3, 12)), ("1 jan", at(1, 1, year=2027)), ("2026-12-03", at(3, 12)),
    ("2026-12-03 17:00", at(3, 12, 17)), ("fri 5pm", at(27, hour=17)), ("5:30pm", at(25, hour=17, minute=30)),
    ("17:00", at(25, hour=17)), ("tomorrow 9am", at(26, hour=9)), ("12am", at(25, hour=0)), ("  TODAY ", at(25)),
    ("3 dec 5 pm", at(3, 12, 17)),
])
def test_parse_when(text: str, expected: datetime) -> None:
    assert when.parse_when(text, NOW) == expected


def test_a_date_without_a_time_is_noon() -> None:
    assert when.parse_when("tomorrow", NOW).hour == when.DEFAULT_HOUR


def test_editable_reads_back() -> None:
    value = at(3, 12, 17, 30)
    assert when.parse_when(when.editable(value), NOW).astimezone() == value.astimezone()


def test_to_api_is_utc() -> None:
    assert when.to_api(at(3, 12, 12)) == "2026-12-03T04:00:00.000Z"
    assert when.to_api(None) is None


def test_format_when() -> None:
    assert when.format_when(datetime(2026, 12, 3, 12, 0).astimezone(), False).startswith("Thu 03 Dec 2026")


@pytest.mark.parametrize("text", ["xyz", "32 dec", "25:00", "", "13pm", "+x", "2026-13-01", "fri sat"])
def test_unreadable_text_is_a_value_error(text: str) -> None:
    with pytest.raises(ValueError):
        when.parse_when(text, NOW)


def test_a_date_across_a_dst_change_keeps_its_wall_clock_time(monkeypatch: pytest.MonkeyPatch) -> None:
    use_zone(monkeypatch, "Europe/London")
    winter = datetime(2026, 11, 27, 10, 0).astimezone()
    summer = when.parse_when("3 jul 17:00", winter)
    assert when.editable(summer) == "2027-07-03 17:00"
    assert when.to_api(summer) == "2027-07-03T16:00:00.000Z"
    assert when.editable(when.parse_when("tomorrow", winter)) == "2026-11-28 12:00"
    assert when.editable(when.parse_when("3 apr", winter)) == "2027-04-03 12:00"


@pytest.mark.parametrize("text", ["+99999999999d", "+999999w", "+9999999d", "9999-12-31 23:00"])
def test_a_date_out_of_range_is_a_value_error(text: str) -> None:
    with pytest.raises(ValueError):
        when.parse_when(text, NOW)
