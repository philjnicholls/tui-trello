"""The command line's matching and choices, without running the app."""

from textual.fuzzy import Matcher

from tui_trello.ui.keymap import KeyMap
from tui_trello.ui.screens.browser import BrowserScreen
from tui_trello.ui.screens.command_line import CommandLineScreen, command_choices, no_match_text
from tui_trello.ui.screens.notifications import NotificationsScreen
from tui_trello.ui.screens.triage import TriageScreen


def ranked(screen_cls: type, query: str) -> list[str]:
    matcher = Matcher(query)
    choices = command_choices(screen_cls, KeyMap.default())
    scored = [(CommandLineScreen.score(matcher, choice), choice.label) for choice in choices]
    return [label for score, label in sorted(scored, key=lambda item: -item[0]) if score > 0]


def test_the_long_and_short_name_rank_the_command_first() -> None:
    assert ranked(BrowserScreen, "rename")[0] == "card.rename"
    assert ranked(BrowserScreen, "card.rename")[0] == "card.rename"
    assert ranked(BrowserScreen, "move-up")[0] == "card.move_up"
    assert ranked(BrowserScreen, "quit")[0] == "app.quit"


def test_a_prefix_finds_the_command() -> None:
    assert ranked(BrowserScreen, "ren")[0] == "card.rename"


def test_matching_looks_at_what_the_command_does() -> None:
    assert set(ranked(BrowserScreen, "due")[:2]) == {"card.dates", "card.due_complete"}


def test_a_short_name_two_commands_share_lists_both() -> None:
    assert set(ranked(TriageScreen, "open")[:2]) == {"card.open", "list.open"}


def test_nothing_matches_gibberish() -> None:
    assert ranked(BrowserScreen, "zzzq") == []


def test_the_choices_are_the_screens_commands() -> None:
    ids = [choice.label for choice in command_choices(BrowserScreen, KeyMap.default())]
    assert "app.command_line" not in ids and "notifications.mark_read" not in ids
    assert "board.archived" in ids and "card.rename" in ids
    notifications = [choice.label for choice in command_choices(NotificationsScreen, KeyMap.default())]
    assert "card.rename" not in notifications and "board.archived" not in notifications


def test_a_choice_shows_what_it_does_and_its_key() -> None:
    choices = {c.label: c for c in command_choices(BrowserScreen, KeyMap.default())}
    assert choices["card.rename"].hint == "Rename the card  T"
    assert choices["card.due_complete"].hint.endswith(":card.due_complete")


def test_the_toast_for_text_that_matched_nothing() -> None:
    assert no_match_text("xyz") == ("No command “xyz” here (? lists the keys; tui-trello keys lists every command)")


def test_an_exact_name_outranks_longer_names_that_start_with_it() -> None:
    assert ranked(BrowserScreen, "delete")[0] == "card.delete"
    assert ranked(BrowserScreen, "archive")[0] == "card.archive"
