"""Watching boards and lists: `W` in the browser and triage, and the 👀 marks."""

import httpx

from conftest import bearer_auth
from helpers import labels, pick, screen_lines, settle, toasts
from tui_trello.backend.trello import TrelloBackend
from tui_trello.models import Board, CardList
from tui_trello.ui.screens.picker import BoardPickerScreen, PickerScreen
from tui_trello.ui.screens.triage import TriageScreen


def lines_with(app, text: str) -> list[str]:
    return [line for line in screen_lines(app) if text in line]


async def test_watch_and_stop_watching_the_board(app, backend) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert not app.store.snapshot.board.subscribed
        await pilot.press("W")
        await settle(pilot)
        assert isinstance(app.screen, PickerScreen)
        assert labels(app.screen) == ["Watch the board “Product roadmap”", "Watch the list “Inbox”"]
        await pick(pilot, "Watch the board “Product roadmap”")
        assert app.store.snapshot.board.subscribed and toasts(app)[-1] == "Watching the board “Product roadmap”"
        assert (await backend.board_snapshot("b-product")).board.subscribed
        assert "Product roadmap 👀 › Inbox" in screen_lines(app)[0]  # in the top bar
        await pilot.press("W")
        await settle(pilot)
        assert labels(app.screen)[0] == "Stop watching the board “Product roadmap”"
        await pick(pilot, "Stop watching the board “Product roadmap”")
        assert not app.store.snapshot.board.subscribed
        assert toasts(app)[-1] == "Stopped watching the board “Product roadmap”"
        assert "Product roadmap › Inbox" in screen_lines(app)[0]


async def test_watch_a_list_and_see_it_marked_in_the_browser(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j", "j")  # Doing
        await pilot.press("W")
        await settle(pilot)
        await pick(pilot, "Watch the list “Doing”")
        doing = next(lst for lst in app.store.snapshot.lists if lst.name == "Doing")
        assert doing.subscribed and toasts(app)[-1] == "Watching the list “Doing”"
        assert any("Doing" in line and "👀" in line.split("│")[0] for line in screen_lines(app))
        await pilot.press("W")
        await settle(pilot)
        assert labels(app.screen)[1] == "Stop watching the list “Doing”"
        await pick(pilot, "Stop watching the list “Doing”")
        assert not next(lst for lst in app.store.snapshot.lists if lst.name == "Doing").subscribed


async def test_the_demos_watched_list_and_board_are_marked(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        review = next(lst for lst in app.store.snapshot.lists if lst.name == "Review")
        assert review.subscribed
        assert any("Review" in line and "👀" in line for line in screen_lines(app))
        await pilot.press("b")
        await settle(pilot)
        assert isinstance(app.screen, BoardPickerScreen)
        hints = {c.label: c.hint for c in app.screen.choices}
        assert hints["Product roadmap"] == "★" and hints["مشروع الموقع"] == "👀"


async def test_the_board_picker_marks_a_board_once_watched(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await app.store.toggle_board_watching(app.store.snapshot.board)
        await pilot.press("b")
        await settle(pilot)
        assert {c.label: c.hint for c in app.screen.choices}["Product roadmap"] == "★ 👀"


async def test_watch_from_triage_uses_the_cards_list(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("2")
        await settle(pilot)
        assert isinstance(app.screen, TriageScreen)
        card = app.screen.current_card()
        list_name = app.store.snapshot.list_named(card.list_id)
        await pilot.press("W")
        await settle(pilot)
        assert labels(app.screen)[1] == f"Watch the list “{list_name}”"
        await pick(pilot, "Watch the board “Product roadmap”")
        assert app.store.snapshot.board.subscribed
        assert "👀" in lines_with(app, "cards")[0]  # the status line


async def test_watching_updates_the_cached_boards_and_my_work(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await app.store.load_work()
        await app.store.boards()
        board = app.store.snapshot.board
        await app.store.toggle_board_watching(board)
        assert app.store.work.boards[board.id].subscribed
        assert next(b for b in await app.store.boards() if b.id == board.id).subscribed


async def test_a_refusal_is_shown(app, backend, monkeypatch) -> None:
    from tui_trello.backend import BackendError

    async def refuse(*args):
        raise BackendError("Trello returned 400 for /boards/b-product")

    monkeypatch.setattr(backend, "set_board_watching", refuse)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("W")
        await settle(pilot)
        await pick(pilot, "Watch the board “Product roadmap”")
        assert not app.store.snapshot.board.subscribed and "Trello returned 400" in toasts(app)[-1]


async def test_the_backend_requests() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        watching = request.url.params["subscribed"] == "true"
        return httpx.Response(200, json={"id": "x", "name": "x", "subscribed": watching})

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    board = await backend.set_board_watching(Board("b1", "Roadmap"), True)
    assert (requests[-1].method, requests[-1].url.path, requests[-1].url.params["subscribed"]) == (
        "PUT", "/1/boards/b1", "true") and board.subscribed and board.name == "Roadmap"
    card_list = await backend.set_list_watching(CardList("l1", "Doing", "b1", subscribed=True), False)
    assert (requests[-1].method, requests[-1].url.path, requests[-1].url.params["subscribed"]) == (
        "PUT", "/1/lists/l1", "false") and not card_list.subscribed
    assert Board.from_api({"id": "b", "name": "n", "subscribed": True}).subscribed
