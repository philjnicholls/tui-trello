"""Activity history: `i` on a card, `I` on a board, and the sentences that describe an action."""

import httpx
import pytest
from textual.widgets import OptionList

from conftest import bearer_auth
from helpers import choose_row, labels, settle, toasts
from tui_trello.backend import ACTIONS_LIMIT
from tui_trello.backend.trello import TrelloBackend
from tui_trello.models import Action
from tui_trello.ui import render
from tui_trello.ui.screens.card import CardScreen
from tui_trello.ui.screens.picker import HistoryScreen
from tui_trello.ui.screens.triage import TriageScreen


def action(type_: str, **fields) -> Action:
    return Action("a1", type_, None, "Grace Hopper", "c1", "Split backend from UI", **fields)


@pytest.mark.parametrize("fields, kind, on_card, expected", [
    ({"list_before": "Doing", "list_after": "Review"}, "updateCard", False,
     "Grace Hopper moved “Split backend from UI” from Doing to Review"),
    ({"list_before": "Doing", "list_after": "Review"}, "updateCard", True,
     "Grace Hopper moved the card from Doing to Review"),
    ({"old": {"name": "Old name"}}, "updateCard", False,
     "Grace Hopper renamed “Split backend from UI” from “Old name”"),
    ({"old": {"closed": False}}, "updateCard", False, "Grace Hopper archived “Split backend from UI”"),
    ({"old": {"closed": True}}, "updateCard", True, "Grace Hopper restored the card"),
    ({"old": {"due": None}}, "updateCard", True, "Grace Hopper changed the due date of the card"),
    ({"old": {"desc": "x"}}, "updateCard", False,
     "Grace Hopper edited the description of “Split backend from UI”"),
    ({}, "updateCard", True, "Grace Hopper updated the card"),
    ({"text": "Looks good to me."}, "commentCard", True, "Grace Hopper commented on the card: “Looks good to me.”"),
    ({}, "createCard", False, "Grace Hopper created “Split backend from UI”"),
    ({"member_name": "Ada Lovelace"}, "addMemberToCard", True, "Grace Hopper added Ada Lovelace to the card"),
    ({"member_name": "Ada Lovelace"}, "removeMemberFromCard", True, "Grace Hopper removed Ada Lovelace from the card"),
    ({"label_name": "bug"}, "addLabelToCard", True, "Grace Hopper added the label bug to the card"),
    ({"attachment_name": "a.png"}, "addAttachmentToCard", True, "Grace Hopper attached a.png to the card"),
    ({"item_name": "Ship it", "item_state": "complete"}, "updateCheckItemStateOnCard", True,
     "Grace Hopper ticked “Ship it” on the card"),
    ({}, "moveCardToBoard", True, "Grace Hopper moved the card to this board"),
    ({}, "enableSomethingNew", True, "Grace Hopper enable something new the card"),
])
def test_action_summary(fields, kind, on_card, expected) -> None:
    assert render.action_summary(action(kind, **fields), on_card) == expected


def test_a_long_comment_is_cut_to_sixty_cells() -> None:
    summary = render.action_summary(action("commentCard", text="word " * 40), True)
    assert summary.endswith("…”") and len(summary.split(": “")[1]) <= render.ACTION_TEXT + 2


def test_an_action_is_read_from_trellos_data() -> None:
    a = Action.from_api({
        "id": "a1", "type": "updateCard", "date": "2026-12-05T09:00:00.000Z", "memberCreator": {"fullName": "Grace"},
        "data": {"card": {"id": "c1", "name": "Card"}, "listBefore": {"name": "Doing"}, "listAfter": {"name": "Review"},
                 "old": {"idList": "l1"}}})
    assert (a.creator, a.card_id, a.list_before, a.list_after, a.old) == ("Grace", "c1", "Doing", "Review",
                                                                           {"idList": "l1"})
    member = Action.from_api({"id": "a2", "type": "addMemberToCard", "date": None, "member": {"fullName": "Ada"},
                              "data": {"card": {"id": "c1", "name": "Card"}}})
    assert member.member_name == "Ada" and member.date is None


def test_a_check_item_state_is_read_from_the_check_item() -> None:
    """Trello puts it in data.checkItem.state, not in data.text."""
    data = {"id": "a3", "type": "updateCheckItemStateOnCard", "date": None, "memberCreator": {"fullName": "Grace"},
            "data": {"card": {"id": "c1", "name": "Card"}, "checkItem": {"name": "Ship it", "state": "incomplete"}}}
    assert render.action_summary(Action.from_api(data), True) == "Grace unticked “Ship it” on the card"
    data["data"]["checkItem"]["state"] = "complete"
    assert render.action_summary(Action.from_api(data), True) == "Grace ticked “Ship it” on the card"


@pytest.mark.parametrize("kind, detail, expected", [
    ("createList", {"list": {"name": "Done"}}, "Grace created the list “Done”"),
    ("updateList", {"list": {"name": "Done"}}, "Grace updated the list “Done”"),
    ("updateBoard", {"board": {"name": "Work"}}, "Grace updated the board “Work”"),
    ("enableSomething", {"board": {"name": "Work"}}, "Grace enable something “Work”"),
    ("updateBoard", {}, "Grace updated the board"),
])
def test_an_action_with_no_card_is_about_its_list_or_board(kind, detail, expected) -> None:
    a = Action.from_api({"id": "a4", "type": kind, "date": None, "memberCreator": {"fullName": "Grace"},
                         "data": detail})
    assert (a.card_id, render.action_summary(a)) == ("", expected)


async def test_card_history_lists_moves_and_comments_newest_first(app) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j", "j", "j", "l")  # Review: "Split backend from UI"
        await pilot.press("i")
        await settle(pilot)
        assert isinstance(app.screen, HistoryScreen)
        rows = labels(app.screen)
        assert rows[0].startswith("Grace Hopper commented on the card") and "created the card" in rows[-1]
        assert "Ada Lovelace moved the card from Doing to Review" in rows
        dates = [c.value.date for c in app.screen.shown]
        assert dates == sorted(dates, reverse=True)
        assert " · " in app.screen.shown[0].hint and "ago" in app.screen.shown[0].hint
        assert str(app.screen.query_one(".title").content).endswith(f"the last {ACTIONS_LIMIT}")


async def test_after_a_move_the_move_is_first(app) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("l", "enter")  # Inbox, first card, full screen: it stays on the card once moved
        await settle(pilot)
        card = app.store.find_card(app.screen.card_id)
        assert card.name == "Crash when a card has no description"
        await pilot.press("m")
        await settle(pilot)
        await choose_row(pilot, "Next up")
        await pilot.press("i")
        await settle(pilot)
        assert labels(app.screen)[0] == "Ada Lovelace moved the card from Inbox to Next up"
        await pilot.press("enter")  # a card's history has no card to open
        await settle(pilot)
        assert isinstance(app.screen, HistoryScreen)
        assert card.id == app.screen.shown[0].value.card_id


async def test_typing_filters_the_history(app) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j", "j", "j", "l", "i")
        await settle(pilot)
        total = len(app.screen.shown)
        await pilot.press(*"created")
        await settle(pilot)
        assert 0 < len(app.screen.shown) < total and "created the card" in labels(app.screen)[0]


async def test_board_history_and_enter_opens_the_card(app) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("I")
        await settle(pilot)
        assert isinstance(app.screen, HistoryScreen)
        assert "“" in labels(app.screen)[0]  # named cards: it isn't one card's history
        row = next(n for n, c in enumerate(app.screen.shown) if "moved “Split backend from UI” from Doing to Review"
                   in c.label)
        app.screen.query_one(OptionList).highlighted = row
        await pilot.press("enter")
        await settle(pilot, 6)
        assert isinstance(app.screen, CardScreen) and app.store.find_card(app.screen.card_id).name == (
            "Split backend from UI")


async def test_enter_on_an_action_with_no_card_does_nothing_harmful(app) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("I")
        await settle(pilot)
        screen = app.screen
        assert isinstance(screen, HistoryScreen)
        screen.choose(screen.shown[0].__class__("Grace updated the board", Action("a", "updateBoard", None)))
        await settle(pilot)
        assert app.screen is screen and toasts(app)[-1] == "That one isn't about a card"


async def test_board_history_works_in_triage_and_a_gone_card_says_so(app) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("2")
        await settle(pilot)
        assert isinstance(app.screen, TriageScreen)
        await pilot.press("I")
        await settle(pilot)
        assert isinstance(app.screen, HistoryScreen)
        archived = next(c for c in app.screen.shown if c.value.card_id)
        await app.store.archive_card(app.store.find_card(archived.value.card_id))
        app.screen.query_one(OptionList).highlighted = app.screen.shown.index(archived)
        await pilot.press("enter")
        await settle(pilot)
        assert isinstance(app.screen, HistoryScreen) and toasts(app)[-1] == "That card isn't on a loaded board"


async def test_the_demo_records_what_it_does(app, backend) -> None:
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        await pilot.press("l")
        card = app.screen.current_card()
        await app.store.rename_card(card, "A new name")
        await app.store.set_due(app.store.find_card(card.id), None)
        first, second = (await backend.card_actions(card.id))[:2]
        assert first.old.get("due", 1) is None and second.old == {"name": card.name}
        assert render.action_summary(second, True) == f"Ada Lovelace renamed the card from “{card.name}”"


async def test_the_backend_asks_for_the_latest_fifty_of_every_kind() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=[{"id": "a1", "type": "createCard", "date": "2026-12-05T09:00:00.000Z",
                                          "memberCreator": {"fullName": "Ada"},
                                          "data": {"card": {"id": "c1", "name": "Card"}}}])

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    [action_] = await backend.card_actions("c1")
    assert action_.creator == "Ada" and requests[-1].url.path == "/1/cards/c1/actions"
    assert dict(requests[-1].url.params) == {"filter": "all", "limit": "50",
                                             "memberCreator_fields": "fullName,username"}
    await backend.board_actions("b1")
    assert requests[-1].url.path == "/1/boards/b1/actions" and requests[-1].url.params["limit"] == "50"


@pytest.mark.parametrize("kind, detail, expected", [
    ("addMemberToBoard", {"board": {"name": "Work"}}, "Grace added Ada to the board “Work”"),
    ("removeMemberFromBoard", {"board": {"name": "Work"}}, "Grace removed Ada from the board “Work”"),
    ("makeAdminOfBoard", {"board": {"name": "Work"}}, "Grace made Ada an admin of the board “Work”"),
    ("makeNormalMemberOfBoard", {"board": {"name": "Work"}}, "Grace made Ada a normal member of the board “Work”"),
    ("makeObserverOfBoard", {"board": {"name": "Work"}}, "Grace made Ada an observer of the board “Work”"),
    ("unconfirmedBoardInvitation", {"board": {"name": "Work"}}, "Grace invited Ada to the board “Work”"),
    ("moveListFromBoard", {"list": {"name": "Done"}}, "Grace moved away the list “Done”"),
    ("moveListToBoard", {"list": {"name": "Done"}}, "Grace moved in the list “Done”"),
])
def test_a_list_or_board_row_names_the_member_and_the_move_direction(kind, detail, expected) -> None:
    a = Action.from_api({"id": "a5", "type": kind, "date": None, "memberCreator": {"fullName": "Grace"},
                         "member": {"fullName": "Ada"}, "data": detail})
    assert render.action_summary(a) == expected


def test_an_invitation_names_the_invitee_from_member_invited() -> None:
    # Trello may name the invitee only in the action's data, not as its member
    a = Action.from_api({"id": "a8", "type": "unconfirmedBoardInvitation", "date": None,
                         "memberCreator": {"fullName": "Grace"},
                         "data": {"board": {"name": "Work"}, "memberInvited": {"fullName": "Ada"}}})
    assert render.action_summary(a) == "Grace invited Ada to the board “Work”"


@pytest.mark.parametrize("member, expected", [
    ({"fullName": "Ada"}, "Grace make something of board (Ada) “Work”"),
    (None, "Grace make something of board “Work”"),
])
def test_a_list_or_board_row_with_no_sentence_names_the_member_if_any(member, expected) -> None:
    a = Action.from_api({"id": "a7", "type": "makeSomethingOfBoard", "date": None,
                         "memberCreator": {"fullName": "Grace"}, "data": {"board": {"name": "Work"}}}
                        | ({"member": member} if member else {}))
    assert render.action_summary(a) == expected


def test_a_check_item_state_is_not_the_text() -> None:
    a = Action.from_api({"id": "a6", "type": "updateCheckItemStateOnCard", "date": None,
                         "data": {"card": {"id": "c1", "name": "Card"},
                                  "checkItem": {"name": "x", "state": "complete"}}})
    assert (a.text, a.item_state) == ("", "complete")
