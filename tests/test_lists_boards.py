"""Lists, moving and copying cards between boards, and board actions, driven by key presses against the demo."""

import asyncio

from textual.widgets import OptionList, TextArea

from tui_trello.config import Settings
from tui_trello.ui.app import TrelloApp
from tui_trello.ui.screens.browser import BrowserScreen
from tui_trello.ui.screens.card import CardScreen
from tui_trello.ui.screens.mywork import MyWorkScreen
from tui_trello.ui.screens.picker import BoardPickerScreen, ConfirmScreen, PickerScreen
from tui_trello.ui.screens.triage import TriageScreen


async def settle(pilot, times: int = 4) -> None:
    for _ in range(times):
        await pilot.pause()


def toasts(app) -> list[str]:
    return [toast.message for toast in app._notifications]


def list_names(app) -> list[str]:
    return [lst.name for lst in app.store.snapshot.lists]


def screen_text(app) -> str:
    return "\n".join("".join(segment.text for segment in strip)
                     for strip in app.screen._compositor.render_update(full=True).strips)


async def make_list(app, pilot, name: str) -> None:
    await pilot.press("H", "enter")  # "New list after this one", the menu's first row
    await settle(pilot)
    await pilot.press(*name, "enter")
    await settle(pilot)


async def test_new_list_goes_after_the_current_one_and_is_highlighted(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("j")  # "Next up"
        await pilot.press("H")
        await settle(pilot)
        assert isinstance(app.screen, PickerScreen)
        assert app.screen.query_one(".title").content == "List “Next up”"
        await pilot.press("enter")
        await settle(pilot)
        await pilot.press(*"Ideas", "enter")
        await settle(pilot)
        assert list_names(app) == ["Inbox", "Next up", "Ideas", "Doing", "Review", "Done"]
        assert app.screen.current_list().name == "Ideas"
        assert toasts(app)[-1] == "Added list “Ideas”"


async def test_new_list_after_the_last_list_goes_to_the_end(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("G")
        assert app.screen.current_list().name == "Done"
        await make_list(app, pilot, "Archive")
        assert list_names(app)[-1] == "Archive" and app.screen.current_list().name == "Archive"


async def test_rename_a_list_everywhere(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("3", "1")  # my work is loaded, so a rename must reach it
        await pilot.press("H", *"rename", "enter")
        await settle(pilot)
        assert app.screen.query_one(".title").content == "Rename list “Inbox”"
        await pilot.press("enter")  # unchanged: nothing happens
        await settle(pilot)
        assert toasts(app) == []
        await pilot.press("H", *"rename", "enter")
        await settle(pilot)
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"Backlog", "enter")
        await settle(pilot)
        assert list_names(app)[0] == "Backlog" and toasts(app)[-1] == "Renamed list to “Backlog”"
        assert "Backlog" in {lst.name for lst in app.store.work.lists.values()}
        await pilot.press("2")
        await settle(pilot)
        assert {app.store.snapshot.list_named(c.list_id) for c in app.screen.rows} >= {"Backlog"}


async def test_archive_a_list_takes_its_cards_off_every_view(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("3", "1")
        doing = next(lst for lst in app.store.snapshot.lists if lst.name == "Doing")
        in_doing = {c.id for c in app.store.snapshot.cards_in(doing.id)}
        assert in_doing & {c.id for c in app.store.work.cards}
        await pilot.press("j", "j", "H", *"archive", "enter")
        await settle(pilot)
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")  # asked first: no
        await settle(pilot)
        assert "Doing" in list_names(app)
        await pilot.press("H", *"archive", "enter", "y")
        await settle(pilot)
        assert "Doing" not in list_names(app) and toasts(app)[-1] == "Archived list “Doing”"
        assert not in_doing & {c.id for c in app.store.snapshot.cards}
        assert not in_doing & {c.id for c in app.store.work.cards}
        lists = app.screen.query_one("#lists", OptionList)
        assert [lists.get_option_at_index(n).id for n in range(lists.option_count)] == [
            lst.id for lst in app.store.snapshot.lists]
        await pilot.press("2")
        await settle(pilot)
        assert not in_doing & {c.id for c in app.screen.rows}
        assert not in_doing & {c.id for c in (await backend.board_snapshot("b-product")).cards}


async def test_move_a_list_along_the_board(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("less_than_sign")
        await settle(pilot)
        assert toasts(app)[-1] == "“Inbox” is already first"
        await pilot.press("greater_than_sign")
        await settle(pilot)
        assert list_names(app)[:2] == ["Next up", "Inbox"] and toasts(app)[-1] == "“Inbox” is 2 of 5 lists"
        assert app.screen.current_list().name == "Inbox"  # the highlight follows
        await pilot.press("greater_than_sign")
        await settle(pilot)
        assert list_names(app)[:3] == ["Next up", "Doing", "Inbox"] or list_names(app)[2] == "Inbox"
        assert toasts(app)[-1] == "“Inbox” is 3 of 5 lists"
        await pilot.press("less_than_sign")
        await settle(pilot)
        assert toasts(app)[-1] == "“Inbox” is 2 of 5 lists" and app.screen.current_list().name == "Inbox"


async def test_move_a_list_to_the_ends_with_the_menu(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("H", *"end", "enter")
        await settle(pilot)
        assert list_names(app)[-1] == "Inbox"
        await pilot.press("H", *"start", "enter")
        await settle(pilot)
        assert list_names(app)[0] == "Inbox"


async def test_list_commands_run_from_the_command_line(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("colon", *"new_list", "enter")
        await settle(pilot)
        await pilot.press(*"Ideas", "enter")
        await settle(pilot)
        assert list_names(app)[1] == "Ideas"
        await pilot.press("colon", *"list_last", "enter")
        await settle(pilot)
        assert list_names(app)[-1] == "Ideas"
        await pilot.press("colon", *"list_first", "enter")
        await settle(pilot)
        assert list_names(app)[0] == "Ideas"
        await pilot.press("colon", *"rename_list", "enter")
        await settle(pilot)
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"Thoughts", "enter")
        await settle(pilot)
        assert list_names(app)[0] == "Thoughts"
        await pilot.press("colon", *"archive_list", "enter", "y")
        await settle(pilot)
        assert "Thoughts" not in list_names(app)


async def test_list_actions_in_triage_act_on_the_highlighted_cards_list(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("2")
        await settle(pilot)
        assert isinstance(app.screen, TriageScreen)
        list_name = app.store.snapshot.list_named(app.screen.current_card().list_id)
        await pilot.press("H")
        await settle(pilot)
        assert app.screen.query_one(".title").content == f"List “{list_name}”"
        await pilot.press("escape", "greater_than_sign")
        await settle(pilot)
        assert list_names(app)[1] == list_name
        assert toasts(app)[-1] == f"“{list_name}” is 2 of 5 lists"
        assert isinstance(app.screen, TriageScreen)


async def test_list_menu_with_no_board_open(app) -> None:
    app.settings.default_board = None
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("escape")  # the board picker that opens at start-up
        await settle(pilot)
        assert "No board open (b picks one)" in screen_text(app)
        await pilot.press("H")
        await settle(pilot)
        assert toasts(app)[-1] == "Open a board first (b)"


async def test_move_a_card_to_another_board(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("3", "1")
        await pilot.press("l", "j")  # "Support markdown tables in card view", which is mine
        card = app.screen.current_card()
        assert card.member_ids == ("m1",) and app.store.work.card(card.id)
        await pilot.press("m", *"another", "enter")
        await settle(pilot)
        assert isinstance(app.screen, PickerScreen)
        assert [c.label for c in app.screen.choices][0] == "Home" and len(app.screen.choices) == 2  # not this board
        await pilot.press(*"home", "enter")
        await settle(pilot)
        await pilot.press(*"to do", "enter")
        await settle(pilot)
        assert toasts(app)[-1] == "Moved to Home › To do"
        assert app.store.snapshot.card(card.id) is None
        home = await backend.board_snapshot("b-home")
        moved = home.card(card.id)
        assert moved and home.list_named(moved.list_id) == "To do" and moved.pos == min(c.pos for c in home.cards)
        assert app.store.work.card(card.id).board_id == "b-home"
        await pilot.press("3")
        await settle(pilot)
        assert isinstance(app.screen, MyWorkScreen)
        assert card.name in {c.name for c in app.screen.cards_by_option.values()}
        assert app.store.work.location(app.store.work.card(card.id)) == "Home › To do"


async def test_move_from_the_card_screen_closes_it_once_nothing_holds_the_card(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("l", "enter")  # "Crash when a card has no description": nobody's, so not in my work
        await settle(pilot)
        assert isinstance(app.screen, CardScreen)
        await pilot.press("m", *"another", "enter", *"home", "enter", *"done", "enter")
        await settle(pilot)
        assert isinstance(app.screen, BrowserScreen)
        assert toasts(app)[-1] == "Moved to Home › Done"


async def test_copy_a_card_to_its_own_list_goes_below_it(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("l", "j")
        original = app.screen.current_card()
        await pilot.press("P")
        await settle(pilot)
        assert app.screen.query_one(".title").content == f"Copy “{original.name}” to…"
        assert app.screen.shown[0].hint == "this list" and app.screen.shown[-1].label == "Another board…"
        await pilot.press("enter")  # this list
        await settle(pilot)
        await pilot.press("enter")  # the name, as it is
        await settle(pilot)
        order = app.store.snapshot.cards_in(original.list_id)
        index = [c.id for c in order].index(original.id)
        copy = order[index + 1]
        assert copy.name == original.name and copy.id != original.id
        assert len(order) == 4
        assert app.screen.current_card().id == copy.id
        assert toasts(app)[-1] == f"Copied “{original.name}” to Inbox"
        assert copy.comment_count == 0 and copy.member_ids == original.member_ids
        assert await backend.comments(copy.id) == []


async def test_copy_a_card_to_another_board(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("l")
        original = app.screen.current_card()
        await pilot.press("P", *"another", "enter", *"home", "enter", *"to do", "enter")
        await settle(pilot)
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"Copied over", "enter")
        await settle(pilot)
        assert app.store.snapshot.card(original.id) is not None
        home = await backend.board_snapshot("b-home")
        copy = next(c for c in home.cards if c.name == "Copied over")
        assert home.list_named(copy.list_id) == "To do" and copy.pos == min(c.pos for c in home.cards)
        assert toasts(app)[-1] == f"Copied “{original.name}” to Home › To do"


async def test_a_new_name_in_the_board_picker_makes_a_board_and_opens_it(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"Garden")
        await settle(pilot)
        assert isinstance(app.screen, BoardPickerScreen)
        assert [c.label for c in app.screen.shown] == ["new board “Garden”"]
        await pilot.press("enter")
        await settle(pilot)
        assert app.store.snapshot.board.name == "Garden"
        assert list_names(app) == ["To Do", "Doing", "Done"]
        assert "Garden" in [b.name for b in await app.store.boards()]


async def test_no_new_board_row_for_a_name_a_board_has(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"home")
        await settle(pilot)
        assert [c.label for c in app.screen.shown] == ["Home"]


async def test_star_and_unstar_a_board_in_the_picker(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"home", "ctrl+s")
        await settle(pilot)
        assert isinstance(app.screen, BoardPickerScreen)  # stays open
        assert [b.name for b in await backend.boards()][:2] == ["Home", "Product roadmap"]
        assert next(c for c in app.screen.choices if c.label == "Home").hint == "★"
        assert [c.label for c in app.screen.choices][:2] == ["Home", "Product roadmap"]
        assert app.screen.shown[app.screen.query_one(OptionList).highlighted].label == "Home"
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert next(c for c in app.screen.choices if c.label == "Home").hint == ""
        assert [c.label for c in app.screen.choices][0] == "Product roadmap"
        assert [b.name for b in await backend.boards()][0] == "Product roadmap"


async def test_close_the_open_board_empties_the_views(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("3", "1")
        assert any(c.board_id == "b-product" for c in app.store.work.cards)
        await pilot.press("b", *"product", "alt+c")
        await settle(pilot)
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")  # asked first
        await settle(pilot)
        assert app.store.snapshot is not None
        await pilot.press("alt+c", "y")
        await settle(pilot)
        assert isinstance(app.screen, BoardPickerScreen)  # stays open, without the board
        assert "Product roadmap" not in [c.label for c in app.screen.choices]
        assert app.store.snapshot is None
        assert not any(c.board_id == "b-product" for c in app.store.work.cards)
        await pilot.press("escape")
        await settle(pilot)
        assert isinstance(app.screen, BrowserScreen) and "No board open (b picks one)" in screen_text(app)
        assert app.screen.list_id is None and app.screen.cards == []
        await pilot.press("2")
        await settle(pilot)
        assert "No board open (b picks one)" in screen_text(app) and app.screen.rows == []
        await pilot.press("H")
        await settle(pilot)
        assert toasts(app)[-1] == "Open a board first (b)"


async def test_closing_the_board_a_card_screen_is_open_on_breaks_nothing(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("l", "enter")
        await settle(pilot)
        assert isinstance(app.screen, CardScreen)
        await pilot.press("b", *"product", "alt+c", "y", "escape")
        await settle(pilot)
        assert app.store.snapshot is None and isinstance(app.screen, BrowserScreen)  # nothing holds the card now
        assert app.sub_title == ""


async def test_close_warns_about_the_default_board(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"product", "alt+c")
        await settle(pilot)
        assert "default_board" in "\n".join(label.content for label in app.screen.query("Label")
                                            if isinstance(label.content, str))
        await pilot.press("n")
        await pilot.press("escape")
        await pilot.press("b", *"home", "alt+c")
        await settle(pilot)
        assert "default_board" not in "\n".join(label.content for label in app.screen.query("Label")
                                                if isinstance(label.content, str))


async def test_help_in_the_browser_lists_the_list_keys_and_copy(app) -> None:
    async with app.run_test(size=(120, 120)) as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await settle(pilot)
        text = screen_text(app)
        for expected in ("menu for the list", "move the list one place", ":board.new_list",
                         "copy, but for its comments", "board picker"):
            assert expected in text, expected


async def test_move_to_a_board_my_work_does_not_know_keeps_my_card(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("3", "1")
        store = app.store
        card = next(c for c in store.work.cards if c.board_id == "b-product" and c.member_ids == ("m1",))
        board = next(b for b in await store.boards() if b.id == "b-home")
        home = await backend.board_snapshot("b-home")
        to_do = next(lst for lst in home.lists if lst.name == "To do")
        store.work.remove_board("b-home")  # a board joined after my work loaded
        assert to_do.id not in store.work.lists
        moved = await store.move_card_to_board(card, "b-home", to_do.id, board, to_do)
        assert store.work.card(moved.id) is not None
        assert store.work.location(store.work.card(moved.id)) == "Home › To do"


async def test_a_second_enter_does_not_make_a_second_board(app, backend, monkeypatch) -> None:
    made = []
    create = backend.create_board

    async def slow_create(name):
        made.append(name)
        await asyncio.sleep(0.2)
        return await create(name)

    monkeypatch.setattr(backend, "create_board", slow_create)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"Garden", "enter", "enter")
        await asyncio.sleep(0.5)
        await settle(pilot)
        assert made == ["Garden"]
        assert [b.name for b in await backend.boards()].count("Garden") == 1


async def test_quick_star_then_unstar_toggles_twice(app, backend, monkeypatch) -> None:
    asked = []
    set_starred = backend.set_starred

    async def slow_set_starred(board, starred):
        asked.append(starred)
        await asyncio.sleep(0.1)
        return await set_starred(board, starred)

    monkeypatch.setattr(backend, "set_starred", slow_set_starred)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"home")
        await settle(pilot)
        app.screen.action_star()  # two presses before the first is answered
        app.screen.action_star()
        await asyncio.sleep(0.5)
        await settle(pilot)
        assert asked == [True, False]
        assert toasts(app)[-2:] == ["Starred “Home”", "Unstarred “Home”"]


async def test_closing_the_open_board_clears_the_title(app) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert app.sub_title == "Product roadmap"
        await pilot.press("b", *"product", "alt+c", "y")
        await settle(pilot)
        assert app.sub_title == ""


async def test_no_board_open_is_not_said_while_the_default_board_loads(app, backend) -> None:
    release = asyncio.Event()
    snapshot = backend.board_snapshot

    async def slow_snapshot(board_id):
        await release.wait()
        return await snapshot(board_id)

    backend.board_snapshot = slow_snapshot
    notifications = backend.notifications

    async def slow_notifications():  # its redraw must not be what hides the hint
        await release.wait()
        return await notifications()

    backend.notifications = slow_notifications
    async with app.run_test(size=(120, 30)) as pilot:
        await settle(pilot)
        assert app.store.board_loading == 1 and "No board open" not in screen_text(app)
        release.set()
        await settle(pilot)
        assert app.store.snapshot is not None and "No board open" not in screen_text(app)


async def test_copy_onto_its_own_list_from_a_board_that_is_not_open_goes_below_it(app, backend) -> None:
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("3")
        await settle(pilot)
        original = next(c for c in app.store.work.cards if c.board_id == "b-home")
        agenda = app.screen.query_one("#agenda", OptionList)
        agenda.highlighted = agenda.get_option_index(original.id)
        await settle(pilot)
        assert app.screen.current_card().id == original.id
        await pilot.press("P", "enter", "enter")  # this list, then the name as it is
        await settle(pilot)
        home = await backend.board_snapshot("b-home")
        copy = next(c for c in home.cards if c.name == original.name and c.id != original.id)
        assert copy.list_id == original.list_id and copy.pos == original.pos + 1


async def test_following_a_card_link_to_another_board_and_back_returns_to_the_first_card(app, backend) -> None:
    from tui_trello.ui import follow
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("l", "enter")  # a card nobody holds, so not in my work
        await settle(pilot)
        first = app.screen
        assert isinstance(first, CardScreen)
        other = next(c for c in backend._boards["b-home"].cards if c.name == "Renew passport")
        assert await follow.show_card(app, other.id, "b-home") == "opened"
        await settle(pilot)
        assert isinstance(app.screen, CardScreen) and app.screen.card_id == other.id
        await pilot.press("escape")
        await settle(pilot)
        assert app.screen is first


async def test_a_failed_open_leaves_the_no_board_hint(app, backend) -> None:
    from tui_trello.backend import BackendError
    from tui_trello.ui import follow

    async def fail(board_id):
        raise BackendError("no such board")

    backend.board_snapshot = fail
    async with app.run_test(size=(120, 30)) as pilot:
        await settle(pilot)
        assert "No board open (b picks one)" in screen_text(app)
        assert await follow.show_card(app, "nope", "b-home") == "error"
        await settle(pilot)
        assert app.store.board_loading == 0
        assert "No board open (b picks one)" in screen_text(app)


async def test_open_link_at_start_to_a_web_page_leaves_the_no_board_hint(backend, monkeypatch) -> None:
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: True)
    app = TrelloApp(backend, Settings(default_board="b-product"), open_url="https://example.com/page")
    async with app.run_test(size=(120, 30)) as pilot:
        await settle(pilot, 8)
        assert app.store.snapshot is None and app.store.board_loading == 0
        assert "No board open (b picks one)" in screen_text(app)


async def test_a_second_new_board_enter_says_it_is_still_making_the_first(app, backend) -> None:
    release = asyncio.Event()
    create = backend.create_board

    async def slow(name):
        await release.wait()
        return await create(name)

    backend.create_board = slow
    before = len(await backend.boards())
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        await pilot.press("b", *"Garden", "enter")
        await settle(pilot)
        await pilot.press("ctrl+u", *"Shed", "enter")
        await settle(pilot)
        assert "Still making “Garden”…" in toasts(app)
        release.set()
        await settle(pilot)
        assert len(await backend.boards()) == before + 1  # "Shed" was never made
