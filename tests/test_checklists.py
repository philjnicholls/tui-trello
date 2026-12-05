"""The checklist popup's row menu (ctrl+r): rename, due date, assignee, move and delete, for items and checklists."""

from datetime import UTC, datetime, timedelta

from textual.widgets import OptionList, TextArea

from helpers import labels, pick, screen_lines, settle, toasts
from tui_trello.models import CheckItem, Checklist
from tui_trello.ui.screens.picker import ChecklistPickerScreen, ConfirmScreen, PickerScreen, TextPromptScreen


async def open_checklist(app, pilot) -> str:
    """The browser on "Command palette: jump to any card" (four items, one ticked), its checklist popup open."""
    await pilot.pause()
    await pilot.press("j", "l")
    card = app.screen.current_card()
    assert card.checklist == (1, 4)
    await pilot.press("x")
    await settle(pilot)
    assert isinstance(app.screen, ChecklistPickerScreen)
    return card.id


async def row_menu(app, pilot, row: int) -> list[str]:
    """Highlight the row, open its menu, and return the menu's rows."""
    app.screen.query_one(OptionList).highlighted = row
    await pilot.press("ctrl+r")
    await settle(pilot)
    assert isinstance(app.screen, PickerScreen) and not isinstance(app.screen, ChecklistPickerScreen)
    return labels(app.screen)


def items(app, card_id: str) -> list[CheckItem]:
    return [item for checklist in app.store._checklists[card_id] for item in checklist.items]


async def test_the_item_menu_offers_every_verb(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await open_checklist(app, pilot)
        assert await row_menu(app, pilot, 0) == [
            "Rename…", "Due date…", "Assign…", "Move up", "Move down", "Move to the top", "Move to the bottom",
            "Delete (asks first)", "Rename the checklist…", "Delete the checklist (asks first)"]


async def test_rename_an_item(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        await row_menu(app, pilot, 0)
        await pick(pilot, "Rename…")
        assert isinstance(app.screen, TextPromptScreen)
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"Write more tests", "enter")
        await settle(pilot)
        assert items(app, card_id)[0].name == "Write more tests"
        assert isinstance(app.screen, ChecklistPickerScreen) and app.screen.choices[0].label == "Write more tests"


async def test_give_an_item_a_due_date_and_an_assignee_and_see_them_in_the_card_pane(app, backend) -> None:
    async with app.run_test(size=(120, 80)) as pilot:  # tall enough for the card pane's checklist
        card_id = await open_checklist(app, pilot)
        await row_menu(app, pilot, 1)
        await pick(pilot, "Due date…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"+2", "enter")
        await settle(pilot)
        item = items(app, card_id)[1]
        assert item.due and item.due.date() == (datetime.now().astimezone() + timedelta(days=2)).date()
        assert "◷" in app.screen.choices[1].hint
        menu = await row_menu(app, pilot, 1)
        assert "Clear the due date" in menu
        await pick(pilot, "Assign…")
        assert "Nobody" not in labels(app.screen)
        await pick(pilot, "Grace Hopper")
        assert items(app, card_id)[1].member_id == "m2"
        assert app.screen.choices[1].hint.startswith("GH ")
        await pilot.press("escape")
        await settle(pilot)
        line = next(line for line in screen_lines(app) if "Update the README.md" in line)
        assert "GH" in line and "◷" in line
        assert (await backend.checklists(card_id))[0].items[1].member_id == "m2"


async def test_clear_the_due_date_and_the_assignee(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        item = items(app, card_id)[1]
        await app.store.set_check_item_due(card_id, item, datetime.now(UTC) + timedelta(days=1))
        await app.store.set_check_item_member(card_id, item, "m3")
        app.screen.choices = await app.screen.item_choices()
        app.screen.refilter()
        await row_menu(app, pilot, 1)
        await pick(pilot, "Clear the due date")
        assert items(app, card_id)[1].due is None
        await row_menu(app, pilot, 1)
        await pick(pilot, "Assign…")
        assert "Nobody" in labels(app.screen)
        await pick(pilot, "Nobody")
        assert items(app, card_id)[1].member_id == ""


async def test_an_unreadable_due_date_changes_nothing(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        await row_menu(app, pilot, 1)
        await pick(pilot, "Due date…")
        await pilot.press(*"xyz", "enter")
        await settle(pilot)
        assert items(app, card_id)[1].due is None
        assert toasts(app)[-1].startswith("Couldn't read “xyz” as a date")


async def test_move_an_item_down_and_to_the_top(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        before = [i.name for i in items(app, card_id)]
        await row_menu(app, pilot, 0)
        await pick(pilot, "Move down")
        assert [i.name for i in items(app, card_id)] == [before[1], before[0], *before[2:]]
        assert app.screen.choices[1].label == before[0]
        await row_menu(app, pilot, 3)
        await pick(pilot, "Move to the top")
        assert [i.name for i in items(app, card_id)][0] == before[3]
        await row_menu(app, pilot, 0)
        await pick(pilot, "Move up")
        assert toasts(app)[-1] == "Already at the top"
        await row_menu(app, pilot, 0)
        await pick(pilot, "Move to the bottom")
        assert [i.name for i in items(app, card_id)][-1] == before[3]


async def test_delete_an_item_asks_first_and_the_badge_drops(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        await row_menu(app, pilot, 1)
        await pick(pilot, "Delete (asks first)")
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")
        await settle(pilot)
        assert len(items(app, card_id)) == 4
        await row_menu(app, pilot, 1)
        await pick(pilot, "Delete (asks first)")
        await pilot.press("y")
        await settle(pilot)
        assert len(items(app, card_id)) == 3
        assert app.store.find_card(card_id).checklist == (1, 3)
        assert app.store.snapshot.card(card_id).checklist == (1, 3)


async def test_rename_move_and_delete_a_checklist(app, backend) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        await app.store.create_checklist(card_id, "Release")
        await app.store.add_check_item(card_id, app.store._checklists[card_id][1].id, "Tag it")
        app.screen.choices = await app.screen.item_choices()
        app.screen.refilter()
        menu = await row_menu(app, pilot, 0)
        assert "Move the checklist up" in menu and "Move the checklist down" in menu
        await pick(pilot, "Rename the checklist…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"Build", "enter")
        await settle(pilot)
        assert [c.name for c in app.store._checklists[card_id]] == ["Build", "Release"]
        await row_menu(app, pilot, 0)
        await pick(pilot, "Move the checklist down")
        assert [c.name for c in app.store._checklists[card_id]] == ["Release", "Build"]
        assert [c.name for c in await backend.checklists(card_id)] == ["Release", "Build"]
        last = len(app.screen.shown) - 1
        await row_menu(app, pilot, last)
        await pick(pilot, "Delete the checklist (asks first)")
        assert app.screen.query_one(".title").content == "Delete the checklist “Build”?"
        assert "Its 4 items go with it." in str(app.screen.query("Label")[1].content)
        await pilot.press("y")
        await settle(pilot)
        assert [c.name for c in app.store._checklists[card_id]] == ["Release"]
        assert app.store.find_card(card_id).checklist == (0, 1)


async def test_an_empty_checklist_has_a_row_of_its_own(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("l")  # Inbox, first card: no checklist
        card_id = app.screen.current_card().id
        await app.store.create_checklist(card_id, "Tasks")
        await pilot.press("x")
        await settle(pilot)
        assert labels(app.screen) == ["Tasks (no items)"]
        await pilot.press("enter")  # nothing to tick
        await settle(pilot)
        assert isinstance(app.screen, ChecklistPickerScreen)
        assert await row_menu(app, pilot, 0) == ["Rename the checklist…", "Delete the checklist (asks first)"]
        await pick(pilot, "Rename the checklist…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"Chores", "enter")
        await settle(pilot)
        assert labels(app.screen) == ["Chores (no items)"]
        await row_menu(app, pilot, 0)
        await pick(pilot, "Delete the checklist (asks first)")
        await pilot.press("y")
        await settle(pilot)
        assert app.store._checklists[card_id] == [] and labels(app.screen) == []


async def test_a_refusal_from_the_backend_is_shown_and_nothing_changes(app, backend, monkeypatch) -> None:
    from tui_trello.backend import BackendError

    async def refuse(*args, **kwargs):
        raise BackendError("Trello refused that: a checklist item's due date and assignee may need a paid workspace.")

    monkeypatch.setattr(backend, "update_check_item", refuse)
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_checklist(app, pilot)
        await row_menu(app, pilot, 1)
        await pick(pilot, "Assign…")
        await pick(pilot, "Grace Hopper")
        assert items(app, card_id)[1].member_id == ""
        assert "paid workspace" in toasts(app)[-1]


def test_with_item_and_without_item() -> None:
    a, b = CheckItem("a", "A", pos=1), CheckItem("b", "B", pos=2)
    checklist = Checklist("c", "C", (a, b))
    assert checklist.without_item("a").items == (b,)
    assert Checklist("c", "C", (b, a)).in_order().items == (a, b)


def test_an_item_is_due_the_same_in_the_picker_and_the_card_pane() -> None:
    """One badge function: a due-soon item reads the same in both (and the picker no longer lacks the state)."""
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from tui_trello.models import CheckItem
    from tui_trello.ui import render
    from tui_trello.ui.screens.picker import ChecklistPickerScreen

    now = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
    for due, checked in ((now + timedelta(hours=5), False), (now - timedelta(days=1), False), (now, True)):
        item = CheckItem("i", "Item", checked=checked, due=due)
        hint = ChecklistPickerScreen.item_hint(SimpleNamespace(members={}), item, now)
        assert hint == render.due_badge(due, checked, now).plain
