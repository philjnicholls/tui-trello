"""The label popup's row menu (ctrl+r): rename, colour and delete a label, shown at once on every card that has it."""



from textual.widgets import OptionList, TextArea

from helpers import labels, pick, screen_lines, settle, toasts
from tui_trello.backend import BackendError
from tui_trello.ui.screens.picker import ConfirmScreen, LabelPickerScreen, PickerScreen
from tui_trello.ui.screens.triage import TriageScreen


async def open_labels(app, pilot) -> str:
    """The browser on "Crash when a card has no description" (bug), its label popup open."""
    await pilot.pause()
    await pilot.press("l")
    card = app.screen.current_card()
    assert [lb.name for lb in card.labels] == ["bug"]
    await pilot.press("t")
    await settle(pilot)
    assert isinstance(app.screen, LabelPickerScreen)
    return card.id


async def row_menu(app, pilot, name: str) -> list[str]:
    row = next(n for n, c in enumerate(app.screen.shown) if c.label == name)
    app.screen.query_one(OptionList).highlighted = row
    await pilot.press("ctrl+r")
    await settle(pilot)
    assert isinstance(app.screen, PickerScreen) and not isinstance(app.screen, LabelPickerScreen)
    return labels(app.screen)


def names(app, card_id: str) -> list[str]:
    return [lb.name for lb in app.store.snapshot.card(card_id).labels]


async def test_the_menu(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await open_labels(app, pilot)
        assert await row_menu(app, pilot, "bug") == ["Rename…", "Colour…", "Delete from the board (asks first)"]


async def test_rename_shows_on_every_card_in_the_browser_and_in_triage(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_labels(app, pilot)
        await row_menu(app, pilot, "bug")
        await pick(pilot, "Rename…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"defect", "enter")
        await settle(pilot)
        assert names(app, card_id) == ["defect"]
        assert all(lb.name != "bug" for c in app.store.snapshot.cards for lb in c.labels)  # every card with the label
        assert [lb.name for lb in app.store.snapshot.labels if lb.id == app.store.snapshot.card(card_id).labels[0].id
                ] == ["defect"]
        assert "defect" in labels(app.screen)
        await pilot.press("escape")
        await settle(pilot)
        assert any("defect" in line for line in screen_lines(app))
        await pilot.press("2")
        await settle(pilot)
        assert isinstance(app.screen, TriageScreen) and any("defect" in line for line in screen_lines(app))


async def test_recolour_and_no_colour(app, backend) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_labels(app, pilot)
        await row_menu(app, pilot, "bug")
        await pick(pilot, "Colour…")
        assert labels(app.screen)[:3] == ["green", "yellow", "orange"] and labels(app.screen)[-1] == "No colour"
        assert next(c.hint for c in app.screen.shown if c.label == "red") == "current"
        await pick(pilot, "sky")
        assert app.store.snapshot.card(card_id).labels[0].color == "sky"
        assert (await backend.board_snapshot("b-product")).card(card_id).labels[0].color == "sky"
        await row_menu(app, pilot, "bug")
        await pick(pilot, "Colour…")
        await pick(pilot, "No colour")
        assert app.store.snapshot.card(card_id).labels[0].color is None


async def test_delete_asks_first_and_the_label_goes_from_the_card_and_the_picker(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_labels(app, pilot)
        await row_menu(app, pilot, "bug")
        await pick(pilot, "Delete from the board (asks first)")
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("n")
        await settle(pilot)
        assert names(app, card_id) == ["bug"]
        await row_menu(app, pilot, "bug")
        await pick(pilot, "Delete from the board (asks first)")
        await pilot.press("y")
        await settle(pilot)
        assert names(app, card_id) == [] and "bug" not in labels(app.screen)
        assert all(lb.name != "bug" for c in app.store.snapshot.cards for lb in c.labels)


async def test_the_change_shows_in_my_work_without_a_reload(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await app.store.load_work()
        mine = next(c for c in app.store.work.cards if c.labels)
        label = mine.labels[0]
        await app.store.edit_label(mine.board_id, label, name="renamed")
        assert app.store.work.card(mine.id).labels[0].name == "renamed"


async def test_the_create_row_still_works_and_has_no_menu(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_labels(app, pilot)
        await pilot.press(*"urgent")
        await settle(pilot)
        assert app.screen.shown[-1].value == ("create", "urgent")
        app.screen.query_one(OptionList).highlighted = len(app.screen.shown) - 1
        await pilot.press("ctrl+r")
        await settle(pilot)
        assert isinstance(app.screen, LabelPickerScreen)  # no menu on the create row
        await pilot.press("enter")
        await settle(pilot)
        assert "urgent" in names(app, card_id)


async def test_a_refusal_is_shown_and_the_label_stays(app, backend, monkeypatch) -> None:
    async def refuse(*args, **kwargs):
        raise BackendError("Trello returned 400 for /labels/x")

    monkeypatch.setattr(backend, "update_label", refuse)
    async with app.run_test(size=(120, 40)) as pilot:
        card_id = await open_labels(app, pilot)
        await row_menu(app, pilot, "bug")
        await pick(pilot, "Rename…")
        await pilot.press(*"x", "enter")
        await settle(pilot)
        assert names(app, card_id) == ["bug"] and "Trello returned 400" in toasts(app)[-1]


