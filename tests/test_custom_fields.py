"""Custom fields: the card pane's "Fields" section and the `F` flow that sets a card's values."""

import json
from datetime import datetime, timedelta

import httpx
from textual.widgets import TextArea

from conftest import bearer_auth
from helpers import labels, pick, screen_lines, settle, toasts
from tui_trello.backend.trello import TrelloBackend
from tui_trello.models import CardExtras, CustomField, FieldOption, FieldValue
from tui_trello.ui import render
from tui_trello.ui.screens.picker import PickerScreen, TextPromptScreen


async def on_moving_card(app, pilot) -> str:
    """The browser on "Move cards between lists" (Priority High, Estimate 5, Reviewed no, a Release date, TUI-42)."""
    await pilot.pause()
    await pilot.press("j", "j", "l")
    await settle(pilot)
    card = app.screen.current_card()
    assert card.name == "Move cards between lists"
    return card.id


async def open_fields(app, pilot) -> None:
    await pilot.press("F")
    await settle(pilot)
    assert isinstance(app.screen, PickerScreen)


async def value_of(backend, card_id: str, field_id: str) -> FieldValue | None:
    return (await backend.card_extras(card_id)).value(field_id)


async def test_the_card_pane_lists_the_boards_fields_with_this_cards_values(app) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        await on_moving_card(app, pilot)
        lines = screen_lines(app)
        text = "\n".join(lines)
        assert "Fields" in text
        for expected in ("Priority: High", "Estimate: 5", "Reviewed: ✗", "Ticket: TUI-42"):
            assert any(expected in line for line in lines), expected
        assert any("Release: " in line and "–" not in line.split("Release:")[1] for line in lines)


async def test_a_field_with_no_value_shows_a_dash_and_a_board_without_fields_has_no_section(app) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        await pilot.pause()
        await pilot.press("l")  # Inbox, first card: no values
        await settle(pilot)
        lines = screen_lines(app)
        assert any("Priority: –" in line for line in lines)
        await pilot.press("escape", "b")
        await settle(pilot)
        await pilot.press(*"Home", "enter")
        await settle(pilot, 8)
        assert not any("Priority" in line for line in screen_lines(app))
        assert not app.screen.query_one("#card-fields").display
        await pilot.press("l")
        await pilot.press("F")
        await settle(pilot)
        assert toasts(app)[-1] == "This board has no custom fields"


async def test_the_field_picker_shows_the_values_as_hints(app) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        assert labels(app.screen) == ["Priority", "Estimate", "Reviewed", "Release", "Ticket"]
        assert [c.hint for c in app.screen.shown][:3] == ["High", "5", "✗"]


async def test_set_a_text_field_and_clear_it(app, backend) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        await pick(pilot, "Ticket")
        assert labels(app.screen) == ["Change…", "Clear"]  # it has a value: Clear is offered
        await pick(pilot, "Change…")
        assert isinstance(app.screen, TextPromptScreen) and app.screen.query_one(TextArea).text == "TUI-42"
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"TUI-99", "enter")
        await settle(pilot)
        assert (await value_of(backend, card_id, "f-ticket")).text == "TUI-99"
        assert any("Ticket: TUI-99" in line for line in screen_lines(app))
        await open_fields(app, pilot)
        await pick(pilot, "Ticket")
        await pick(pilot, "Clear")
        assert await value_of(backend, card_id, "f-ticket") is None
        assert any("Ticket: –" in line for line in screen_lines(app))


async def test_an_empty_text_answer_clears_the_field(app, backend, monkeypatch) -> None:
    sent: list = []
    real = backend.set_custom_field

    async def spy(card_id, field, value):
        sent.append(value)
        await real(card_id, field, value)

    monkeypatch.setattr(backend, "set_custom_field", spy)
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        await pick(pilot, "Ticket")
        real_wait = app.push_screen_wait

        async def answer(screen):  # the prompt itself turns a blank box into a cancel; this is an empty answer
            return "" if isinstance(screen, TextPromptScreen) else await real_wait(screen)

        monkeypatch.setattr(app, "push_screen_wait", answer)
        await pick(pilot, "Change…")
        await settle(pilot)
        assert sent == [None] and await value_of(backend, card_id, "f-ticket") is None


async def test_set_a_number_and_refuse_text(app, backend, monkeypatch) -> None:
    calls = []
    original = backend.set_custom_field

    async def spy(*args):
        calls.append(args)
        await original(*args)

    monkeypatch.setattr(backend, "set_custom_field", spy)
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        await pick(pilot, "Estimate")
        await pick(pilot, "Change…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"abc", "enter")
        await settle(pilot)
        assert calls == [] and toasts(app)[-1] == "“abc” isn't a number"
        await open_fields(app, pilot)
        await pick(pilot, "Estimate")
        await pick(pilot, "Change…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"13", "enter")
        await settle(pilot)
        assert (await value_of(backend, card_id, "f-estimate")).number == 13
        assert any("Estimate: 13" in line and "13.0" not in line for line in screen_lines(app))


async def test_set_a_date_like_the_s_menu(app, backend) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        await pick(pilot, "Release")
        await pick(pilot, "Change…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"+3", "enter")
        await settle(pilot)
        date = (await value_of(backend, card_id, "f-release")).date
        assert date.date() == (datetime.now().astimezone() + timedelta(days=3)).date()
        await open_fields(app, pilot)
        await pick(pilot, "Release")
        await pick(pilot, "Change…")
        app.screen.query_one(TextArea).select_all()
        await pilot.press(*"xyz", "enter")
        await settle(pilot)
        assert toasts(app)[-1].startswith("Couldn't read “xyz” as a date")
        assert (await value_of(backend, card_id, "f-release")).date == date


async def test_a_tick_box_ticks_at_once(app, backend) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        await pick(pilot, "Reviewed")
        assert not isinstance(app.screen, PickerScreen)  # no prompt: it ticked
        assert (await value_of(backend, card_id, "f-reviewed")).checked
        assert any("Reviewed: ✓" in line for line in screen_lines(app))
        await open_fields(app, pilot)
        await pick(pilot, "Reviewed")
        assert not (await value_of(backend, card_id, "f-reviewed")).checked


async def test_a_list_field_picks_an_option_and_clears(app, backend) -> None:
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        await open_fields(app, pilot)
        await pick(pilot, "Priority")
        assert labels(app.screen) == ["Clear", "High", "Medium", "Low"]
        await pick(pilot, "Low")
        assert (await value_of(backend, card_id, "f-priority")).option_id == "o-low"
        assert any("Priority: Low" in line for line in screen_lines(app))
        await open_fields(app, pilot)
        await pick(pilot, "Priority")
        await pick(pilot, "Clear")
        assert await value_of(backend, card_id, "f-priority") is None


def test_field_text() -> None:
    priority = CustomField("p", "Priority", "list", (FieldOption("o", "High", "red"),))
    assert render.field_text(priority, FieldValue("p", option_id="o")).plain == "High"
    assert render.field_text(priority, None).plain == "–"
    assert render.field_text(CustomField("n", "N", "number"), FieldValue("n", number=3.0)).plain == "3"
    assert render.field_text(CustomField("n", "N", "number"), FieldValue("n", number=2.5)).plain == "2.5"
    assert render.field_text(CustomField("c", "C", "checkbox"), FieldValue("c", checked=True)).plain == "✓"
    assert render.field_text(CustomField("c", "C", "checkbox"), FieldValue("c")).plain == "✗"


def test_a_card_extras_reply_is_read() -> None:
    extras = CardExtras.from_api({
        "id": "c1", "stickers": [{"id": "s1", "image": "rocketship", "top": 0, "left": 10, "zIndex": 1}],
        "customFieldItems": [
            {"idCustomField": "f1", "idValue": "o1"},
            {"idCustomField": "f2", "value": {"number": "7"}},
            {"idCustomField": "f3", "value": {"checked": "true"}},
            {"idCustomField": "f4", "value": {"date": "2026-12-05T09:00:00.000Z"}},
            {"idCustomField": "f5", "value": {"text": "hi"}}]})
    assert extras.stickers[0].image == "rocketship" and extras.stickers[0].z_index == 1
    assert extras.value("f1").option_id == "o1" and extras.value("f2").number == 7
    assert extras.value("f3").checked and extras.value("f4").date.year == 2026 and extras.value("f5").text == "hi"
    assert extras.value("nope") is None


async def test_the_backend_requests() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/1/boards/b1/customFields":
            return httpx.Response(200, json=[
                {"id": "f2", "name": "Estimate", "type": "number", "pos": 2},
                {"id": "f1", "name": "Priority", "type": "list", "pos": 1, "options": [
                    {"id": "o2", "value": {"text": "Low"}, "color": "green", "pos": 2},
                    {"id": "o1", "value": {"text": "High"}, "color": "red", "pos": 1}]}])
        return httpx.Response(200, json={"id": "c1", "stickers": [], "customFieldItems": []})

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    fields = await backend.custom_fields("b1")
    assert [f.name for f in fields] == ["Priority", "Estimate"] and [o.text for o in fields[0].options] == [
        "High", "Low"]
    await backend.card_extras("c1")
    params = dict(requests[-1].url.params)
    assert requests[-1].url.path == "/1/cards/c1" and params == {"fields": "id", "stickers": "true",
                                                                 "customFieldItems": "true"}
    priority, estimate = fields
    date_field = CustomField("fd", "Release", "date")
    cases = [
        (estimate, FieldValue("f2", number=13.0), {"value": {"number": "13"}}),
        (estimate, FieldValue("f2", number=2.5), {"value": {"number": "2.5"}}),
        (CustomField("ft", "T", "text"), FieldValue("ft", text="hi"), {"value": {"text": "hi"}}),
        (CustomField("fc", "C", "checkbox"), FieldValue("fc", checked=True), {"value": {"checked": "true"}}),
        (CustomField("fc", "C", "checkbox"), FieldValue("fc"), {"value": {"checked": "false"}}),
        (date_field, FieldValue("fd", date=datetime(2026, 12, 5, 9, 0).astimezone()), None),
        (priority, FieldValue("f1", option_id="o1"), {"idValue": "o1"}),
        (priority, None, {"idValue": ""}),
        (estimate, None, {"value": ""}),
    ]
    for field, value, body in cases:
        await backend.set_custom_field("c1", field, value)
        request = requests[-1]
        assert (request.method, request.url.path) == ("PUT", f"/1/cards/c1/customField/{field.id}/item")
        if body is not None:
            assert json.loads(request.content) == body
        else:
            assert json.loads(request.content)["value"]["date"].endswith(":00.000Z")


async def test_an_empty_answer_clears_a_number_and_does_nothing_without_a_value(app, backend, monkeypatch) -> None:
    sent: list = []
    real = backend.set_custom_field

    async def spy(card_id, field, value):
        sent.append((field.id, value))
        await real(card_id, field, value)

    monkeypatch.setattr(backend, "set_custom_field", spy)
    async with app.run_test(size=(120, 50)) as pilot:
        card_id = await on_moving_card(app, pilot)
        real_wait = app.push_screen_wait

        async def answer(screen):
            return "" if isinstance(screen, TextPromptScreen) else await real_wait(screen)

        monkeypatch.setattr(app, "push_screen_wait", answer)
        await open_fields(app, pilot)
        await pick(pilot, "Estimate")  # 5 now
        await pick(pilot, "Change…")
        await settle(pilot)
        assert sent == [("f-estimate", None)] and await value_of(backend, card_id, "f-estimate") is None
        await open_fields(app, pilot)
        await pick(pilot, "Estimate")  # no value now: no menu, straight to the prompt
        await settle(pilot)
        assert sent == [("f-estimate", None)] and "“” isn't a number" not in toasts(app)
