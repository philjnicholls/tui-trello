"""Card covers (`O`), voting (`V`) and stickers (`K`)."""

import asyncio
import json

import httpx
import pytest

from conftest import bearer_auth
from helpers import labels, pick, screen_lines, settle, toasts
from tui_trello.backend.trello import TrelloBackend
from tui_trello.models import Card, Cover, FieldValue, Sticker, sticker_emoji
from tui_trello.ui import render
from tui_trello.ui.screens.picker import PickerScreen, StickerPickerScreen


async def on_card(app, pilot, *keys: str) -> Card:
    await pilot.pause()
    await pilot.press(*keys)
    await settle(pilot)
    return app.screen.current_card()


# -- covers --------------------------------------------------------------------------------------------------------

def test_a_cover_is_read_from_trellos_object() -> None:
    assert Cover.from_api({"color": "green", "idAttachment": None}) == Cover("green", None)
    assert Cover.from_api({"idAttachment": "at1", "color": None}) == Cover(None, "at1")
    assert Cover.from_api({"idUploadedBackground": "bg1"}) is not None
    assert Cover.from_api({"color": None, "idAttachment": None, "idUploadedBackground": None}) is None
    assert Cover.from_api(None) is None
    assert Card.from_api({"id": "c", "name": "n", "idList": "l", "cover": {"color": "red"}}).cover == Cover("red")


async def test_the_browser_draws_a_colour_bar_and_an_image_marker(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j", "j", "l")  # Doing: "Move cards between lists" (an image cover), then a red cover
        await settle(pilot)
        lines = screen_lines(app)
        assert any("🖼 Move cards between lists" in line for line in lines)
        assert any("Cover: picker-sketch.png" in line for line in lines)
        bar = next(n for n, line in enumerate(lines) if render.COVER_BAR * render.COVER_WIDTH in line)
        assert "Token stored in plain text in config" in lines[bar + 1]  # the bar is above the name


async def test_set_a_colour_an_image_and_remove_the_cover(app, backend) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "l")  # Inbox, "Crash when ...": no cover
        assert card.cover is None
        await pilot.press("O")
        await settle(pilot)
        assert isinstance(app.screen, PickerScreen)
        assert labels(app.screen)[:3] == ["green", "yellow", "orange"] and "Remove the cover" not in labels(app.screen)
        await pick(pilot, "blue")
        assert app.store.snapshot.card(card.id).cover == Cover("blue")
        assert any("Cover: blue" in line for line in screen_lines(app))
        assert (await backend.card(card.id)).cover == Cover("blue")
        await pilot.press("O")
        await settle(pilot)
        assert labels(app.screen)[0] == "Remove the cover"
        assert next(c.hint for c in app.screen.shown if c.label == "blue") == "current"
        await pick(pilot, "Remove the cover")
        assert app.store.snapshot.card(card.id).cover is None and toasts(app)[-1] == "Cover removed"


async def test_an_image_cover_offers_the_cards_images(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")  # Doing: the sketch is an image, the other attachment a link
        await pilot.press("O")
        await settle(pilot)
        assert "picker-sketch.png" in labels(app.screen) and "Pull request #42" not in labels(app.screen)
        await pick(pilot, "blue")
        sketch = next(a for a in await app.store.attachments(card.id) if a.name == "picker-sketch.png")
        await pilot.press("O")
        await settle(pilot)
        await pick(pilot, "picker-sketch.png")
        assert app.store.snapshot.card(card.id).cover == Cover(None, sketch.id)


async def test_a_removal_that_leaves_the_cover_says_trello_kept_it(app, backend, monkeypatch) -> None:
    async def keep(card):
        return card

    monkeypatch.setattr(backend, "remove_cover", keep)
    async with app.run_test(size=(120, 40)) as pilot:
        await on_card(app, pilot, "j", "j", "l", "j")  # Doing: "Token stored ...", a red cover
        await pilot.press("O")
        await settle(pilot)
        await pick(pilot, "Remove the cover")
        assert toasts(app)[-1] == "Trello kept the cover"


# -- votes ---------------------------------------------------------------------------------------------------------

async def test_vote_and_take_the_vote_back(app, backend) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")  # Doing: "Move cards between lists", two votes, not mine
        assert (card.votes, card.voted) == (2, False)
        await pilot.press("V")
        await settle(pilot)
        stored = app.store.snapshot.card(card.id)
        assert (stored.votes, stored.voted) == (3, True) and toasts(app)[-1] == "Voted for “Move cards between lists”"
        assert any("👍3" in line for line in screen_lines(app))
        await pilot.press("V")
        await settle(pilot)
        assert app.store.snapshot.card(card.id).votes == 2
        assert toasts(app)[-1] == "Took your vote off “Move cards between lists”"
        assert (await backend.card(card.id)).voted is False


async def test_the_badge_is_bold_when_the_vote_is_yours() -> None:
    mine = render.badges(Card("c", "n", "l", "b", votes=3, voted=True))
    other = render.badges(Card("c", "n", "l", "b", votes=3, voted=False))
    assert mine.plain.startswith("👍3") and other.plain.startswith("👍3")
    assert [str(s.style) for s in mine.spans][0] == "bold" and [str(s.style) for s in other.spans][0] == "dim"


async def test_voting_on_a_board_without_the_power_up_says_so(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("b")
        await settle(pilot)
        await pilot.press(*"Home", "enter")
        await settle(pilot, 8)
        await pilot.press("l")
        await settle(pilot)
        card = app.screen.current_card()
        await pilot.press("V")
        await settle(pilot)
        assert toasts(app)[-1].startswith("Trello refused the vote: voting may be off on this board")
        assert app.store.snapshot.card(card.id).votes == 0


# -- stickers ------------------------------------------------------------------------------------------------------

def test_sticker_emoji() -> None:
    assert sticker_emoji("rocketship") == "🚀" and sticker_emoji("taco-cool") == "🌮"
    assert sticker_emoji("a-custom-one") == "🏷"


async def test_the_card_pane_shows_stickers_as_emoji(app) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        await on_card(app, pilot, "j", "j", "l")
        assert any("Stickers 🚀 ✅" in line for line in screen_lines(app))


async def test_a_field_save_keeps_a_sticker_added_meanwhile(app, backend, monkeypatch) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        field = (await store.custom_fields(card.board_id))[0]
        await store.card_extras(card.id)
        real = backend.set_custom_field

        async def slow(card_id, field, value):
            await real(card_id, field, value)
            await store.add_sticker(card_id, "heart")  # lands while the save is in flight

        monkeypatch.setattr(backend, "set_custom_field", slow)
        await store.set_custom_field(card.id, field, FieldValue(field.id, option_id=field.options[0].id)
                                     if field.options else FieldValue(field.id, text="x"))
        assert "heart" in [s.image for s in store.cached_extras(card.id).stickers]


async def test_put_a_sticker_on_and_take_it_off(app, backend) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        await pilot.press("K")
        await settle(pilot)
        assert isinstance(app.screen, StickerPickerScreen)
        assert labels(app.screen)[:2] == ["rocketship", "check"] and app.screen.shown[0].hint == "on the card"
        await pick(pilot, "heart")
        assert [s.image for s in app.store.cached_extras(card.id).stickers] == ["rocketship", "check", "heart"]
        assert isinstance(app.screen, StickerPickerScreen)  # stays open
        assert [s.image for s in (await backend.card_extras(card.id)).stickers] == ["rocketship", "check", "heart"]
        heart = app.store.cached_extras(card.id).stickers[-1]
        assert heart.left != app.store.cached_extras(card.id).stickers[0].left  # spread along the card
        await pick(pilot, "rocketship")  # the one on the card: takes it off
        assert [s.image for s in app.store.cached_extras(card.id).stickers] == ["check", "heart"]
        await pilot.press("escape")
        await settle(pilot)
        assert any("Stickers ✅ ❤️" in line for line in screen_lines(app))


# -- the requests --------------------------------------------------------------------------------------------------

async def test_the_backend_requests() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/1/cards/c1/stickers":
            return httpx.Response(200, json={"id": "s1", "image": "heart", "top": 0, "left": 20, "zIndex": 2})
        return httpx.Response(200, json={"id": "c1", "name": "Card", "idList": "l1", "idBoard": "b1",
                                         "badges": {"votes": 1, "viewingMemberVoted": True},
                                         "cover": {"color": "green"}})

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(handler))
    card = Card("c1", "Card", "l1", "b1")
    updated = await backend.set_cover(card, color="green")
    assert (requests[-1].method, requests[-1].url.path) == ("PUT", "/1/cards/c1")
    assert json.loads(requests[-1].content) == {"cover": {"color": "green", "idAttachment": None,
                                                                  "idUploadedBackground": None}}
    assert updated.cover == Cover("green")
    await backend.set_cover(card, attachment_id="at1")
    assert json.loads(requests[-1].content) == {"cover": {"idAttachment": "at1", "color": None,
                                                                  "idUploadedBackground": None}}
    await backend.remove_cover(card)
    assert json.loads(requests[-1].content) == {"cover": None}
    voted = await backend.add_vote(card, "m1")
    assert [(r.method, r.url.path) for r in requests[-2:]] == [("POST", "/1/cards/c1/membersVoted"),
                                                               ("GET", "/1/cards/c1")]
    assert requests[-2].url.params["value"] == "m1" and (voted.votes, voted.voted) == (1, True)
    await backend.remove_vote(card, "m1")
    assert (requests[-2].method, requests[-2].url.path) == ("DELETE", "/1/cards/c1/membersVoted/m1")
    sticker = await backend.add_sticker("c1", "heart", left=20, z_index=2)
    assert requests[-1].method == "POST"
    assert dict(requests[-1].url.params) == {"image": "heart", "top": "0", "left": "20", "zIndex": "2"}
    assert sticker == Sticker("s1", "heart", 0, 20, 2)
    await backend.remove_sticker("c1", "s1")
    assert (requests[-1].method, requests[-1].url.path) == ("DELETE", "/1/cards/c1/stickers/s1")


async def test_a_refused_vote_is_explained() -> None:
    from tui_trello.backend import BackendError

    backend = TrelloBackend(bearer_auth(), transport=httpx.MockTransport(
        lambda request: httpx.Response(400, text="invalid value")))
    for call in (backend.add_vote, backend.remove_vote):
        try:
            await call(Card("c1", "Card", "l1", "b1"), "m1")
        except BackendError as exc:
            assert str(exc).startswith("Trello refused the vote: voting may be off on this board")
            assert "Trello said: Trello returned 400" in str(exc)
        else:
            raise AssertionError("no error")


def held_extras(backend, monkeypatch) -> list[asyncio.Event]:
    """Make each extras fetch read the card at once but answer only when its gate, the next in the list, is set.
    Each gate's `task` is the task that asked."""
    real, gates = backend.card_extras, []

    async def held(card_id):
        extras = await real(card_id)
        gates.append(gate := asyncio.Event())
        gate.task = asyncio.current_task()
        await gate.wait()
        return extras

    monkeypatch.setattr(backend, "card_extras", held)
    return gates


async def release(pilot, gates, *fetches) -> None:
    """Open every gate, the refetches' too, until the fetches are done; fail rather than hang on a fetch loop."""
    for _ in range(100):
        if all(fetch.done() for fetch in fetches) and all(gate.is_set() for gate in gates):
            return
        for gate in gates:
            gate.set()
        await settle(pilot)
    raise AssertionError(f"fetches still under way after 100 rounds: {len(gates)} asked for")


def stickers(extras) -> list[str]:
    return [s.image for s in extras.stickers]


async def test_a_save_overtakes_a_fetch_under_way(app, backend, monkeypatch) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        gates = held_extras(backend, monkeypatch)
        fetch = asyncio.create_task(store.card_extras(card.id, refresh=True))
        await settle(pilot)
        await store.add_sticker(card.id, "heart")  # lands while the fetch, which read the card before it, is out
        await release(pilot, gates, fetch)  # the refresh fetches again, reading the card after the save
        assert stickers(await fetch) == ["rocketship", "check", "heart"]  # not the stale reply ...
        assert stickers(store.cached_extras(card.id)) == ["rocketship", "check", "heart"]  # ... nor kept
        await settle(pilot)
        assert any("Stickers 🚀 ✅ ❤️" in line for line in screen_lines(app))


async def test_a_save_with_nothing_cached_has_the_showing_pane_fetch_again(app, backend, monkeypatch) -> None:
    gates = held_extras(backend, monkeypatch)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("j", "j", "l")
        await settle(pilot)  # the pane's fetch is out
        card = app.screen.current_card()
        store = app.store
        assert store.cached_extras(card.id) is None
        fetch = asyncio.create_task(store.card_extras(card.id))
        await settle(pilot)
        ticket = next(f for f in await store.custom_fields(card.board_id) if f.name == "Ticket")
        await store.set_custom_field(card.id, ticket, FieldValue(ticket.id, text="TUI-7"))
        await release(pilot, gates, fetch)  # the refetches read it after the save
        assert (await fetch).value(ticket.id).text == "TUI-7"
        assert store.cached_extras(card.id).value(ticket.id).text == "TUI-7"
        assert any("Ticket: TUI-7" in line for line in screen_lines(app))


async def test_a_board_reload_during_a_save(app, backend, monkeypatch) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        ticket = next(f for f in await store.custom_fields(card.board_id) if f.name == "Ticket")
        real = backend.set_custom_field

        async def reload_meanwhile(*args):
            await real(*args)
            await store.open_board(card.board_id)  # drops the cached extras while the save is in flight

        monkeypatch.setattr(backend, "set_custom_field", reload_meanwhile)
        await store.set_custom_field(card.id, ticket, FieldValue(ticket.id, text="TUI-8"))
        await settle(pilot)
        assert (await store.card_extras(card.id)).value(ticket.id).text == "TUI-8"
        assert any("Ticket: TUI-8" in line for line in screen_lines(app))


@pytest.mark.parametrize("first", ["older", "newer"])
async def test_two_fetches_with_a_save_between_them(app, backend, monkeypatch, first) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        gates = held_extras(backend, monkeypatch)
        older = asyncio.create_task(store.card_extras(card.id, refresh=True))
        await settle(pilot)
        await store.add_sticker(card.id, "heart")
        newer = asyncio.create_task(store.card_extras(card.id, refresh=True))
        await settle(pilot)
        assert len(gates) == 2
        for gate in (gates if first == "older" else gates[::-1]):
            gate.set()
            await settle(pilot)
        await release(pilot, gates, older, newer)
        for fetch in (older, newer):
            assert stickers(await fetch) == ["rocketship", "check", "heart"]
        assert stickers(store.cached_extras(card.id)) == ["rocketship", "check", "heart"]
        assert any("Stickers 🚀 ✅ ❤️" in line for line in screen_lines(app))


async def test_a_fetch_overtaken_by_a_delete_is_not_repeated_or_kept(app, backend, monkeypatch) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        gates = held_extras(backend, monkeypatch)
        fetch = asyncio.create_task(store.card_extras(card.id, refresh=True))
        await settle(pilot)
        await store.delete_card(card)
        await settle(pilot)
        count = len(gates)  # the pane may have started fetches of its own
        gates[0].set()
        extras = await asyncio.wait_for(fetch, 5)  # a refetch would wait on a gate no one opens
        await settle(pilot)
        assert len(gates) == count  # no second fetch, which would ask Trello for a deleted card
        assert stickers(extras) == ["rocketship", "check"]  # the reply, as it came
        assert store.cached_extras(card.id) is None


async def test_a_fetch_overtaken_by_a_board_reload_is_fetched_again_and_kept(app, backend, monkeypatch) -> None:
    # The card is still on the reloaded board, so its extras are worth keeping: the overtaken fetch asks again.
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        gates = held_extras(backend, monkeypatch)
        fetch = asyncio.create_task(store.card_extras(card.id, refresh=True))
        await settle(pilot)
        await store.open_board(card.board_id)
        await release(pilot, gates, fetch)
        assert sum(gate.task is fetch for gate in gates) == 2  # the pane's own fetches aside
        assert stickers(await fetch) == ["rocketship", "check"]
        assert stickers(store.cached_extras(card.id)) == ["rocketship", "check"]


@pytest.mark.parametrize("refresh", [False, True])
async def test_a_save_then_a_reload_during_a_fetch(app, backend, monkeypatch, refresh) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        ticket = next(f for f in await store.custom_fields(card.board_id) if f.name == "Ticket")
        gates = held_extras(backend, monkeypatch)
        store._extras.pop(card.id, None)  # nothing cached, so the fetch below goes to Trello either way
        fetch = asyncio.create_task(store.card_extras(card.id, refresh=refresh))
        await settle(pilot)
        await store.set_custom_field(card.id, ticket, FieldValue(ticket.id, text="TUI-9"))
        await store.open_board(card.board_id)  # the fetch read the card before the save
        await release(pilot, gates, fetch)
        assert (await fetch).value(ticket.id).text == "TUI-9"  # not the reply from before the save
        assert store.cached_extras(card.id).value(ticket.id).text == "TUI-9"


async def test_remove_sticker_races_a_drop_and_a_fetch(app, backend, monkeypatch) -> None:
    async with app.run_test(size=(120, 40)) as pilot:
        card = await on_card(app, pilot, "j", "j", "l")
        store = app.store
        sticker = (await store.card_extras(card.id)).stickers[0]
        real = backend.remove_sticker

        async def drop_meanwhile(*args):
            await real(*args)
            await store.open_board(card.board_id)  # drops the cached extras while the removal is in flight

        monkeypatch.setattr(backend, "remove_sticker", drop_meanwhile)
        gates = held_extras(backend, monkeypatch)
        await store.remove_sticker(card.id, sticker)  # nothing cached to patch
        assert store.cached_extras(card.id) is None
        fetch = asyncio.create_task(store.card_extras(card.id))
        await settle(pilot)
        await release(pilot, gates, fetch)
        assert sticker.id not in [s.id for s in (await fetch).stickers]
        assert sticker.id not in [s.id for s in store.cached_extras(card.id).stickers]
