from datetime import UTC, datetime, timedelta

import pytest

from tui_trello.backend import BackendError, demo
from tui_trello.backend.demo import DemoBackend


async def test_all_the_dates_come_from_one_base_time(monkeypatch) -> None:
    base = datetime(2020, 3, 4, 9, tzinfo=UTC)
    calls: list[int] = []
    monkeypatch.setattr(demo, "today_at_nine", lambda: calls.append(1) or base)
    backend = DemoBackend()
    assert len(calls) == 1
    snapshot = await backend.board_snapshot("b-product")
    assert snapshot.cards[0].last_activity == base
    assert snapshot.cards[1].last_activity == base - timedelta(days=1)
    commented = next(c for c in snapshot.cards if c.comment_count >= 2)
    comments = await backend.comments(commented.id)
    assert [c.date for c in comments][:2] == [base, base - timedelta(hours=3)]
    assert [c.date for c in comments] == [base - timedelta(hours=3 * i) for i in range(len(comments))]  # going back
    archived = backend._archived["b-product"][0]
    assert archived.last_activity == base - timedelta(days=30)
    due_today = next(c for c in snapshot.cards if c.due and c.due.date() == base.date())
    assert due_today.due == base.replace(hour=23, minute=59)


async def test_attachments_are_dated_and_returned() -> None:
    backend = DemoBackend()
    snapshot = await backend.board_snapshot("b-product")
    attachments = [a for card in snapshot.cards for a in await backend.attachments(card.id)]
    assert attachments and all(a.date is not None and a.url for a in attachments)
    assert any(a.is_upload for a in attachments) and any(not a.is_upload for a in attachments)


async def test_add_and_remove_member() -> None:
    backend = DemoBackend()
    card = (await backend.board_snapshot("b-product")).cards[0]
    assert "m2" not in card.member_ids
    await backend.add_member(card, "m2")
    await backend.add_member(card, "m2")  # twice: no duplicate
    after = (await backend.board_snapshot("b-product")).card(card.id)
    assert after.member_ids.count("m2") == 1
    await backend.remove_member(card, "m2")
    assert "m2" not in (await backend.board_snapshot("b-product")).card(card.id).member_ids


async def test_add_member_not_on_the_board() -> None:
    backend = DemoBackend()
    card = (await backend.board_snapshot("b-product")).cards[0]
    with pytest.raises(BackendError):
        await backend.add_member(card, "nobody")


async def test_set_watching() -> None:
    backend = DemoBackend()
    cards = (await backend.board_snapshot("b-product")).cards
    watched = [c for c in cards if c.subscribed]
    assert [c.name for c in watched] == list(demo.WATCHED)
    await backend.set_watching(cards[0], True)
    assert (await backend.board_snapshot("b-product")).card(cards[0].id).subscribed
    await backend.set_watching(watched[0], False)
    assert not (await backend.board_snapshot("b-product")).card(watched[0].id).subscribed


async def test_my_work_follows_membership() -> None:
    backend = DemoBackend()
    card = (await backend.board_snapshot("b-product")).cards[0]
    assert card.id not in [c.id for c in (await backend.my_work()).cards]
    await backend.add_member(card, "m1")
    assert card.id in [c.id for c in (await backend.my_work()).cards]
    await backend.remove_member(card, "m1")
    assert card.id not in [c.id for c in (await backend.my_work()).cards]


async def test_dates_complete_and_rename() -> None:
    backend = DemoBackend()
    card = (await backend.board_snapshot("b-product")).cards[0]
    due = datetime(2026, 12, 3, 12, tzinfo=UTC)
    await backend.set_due(card, due)
    await backend.set_start(card, due - timedelta(days=1))
    await backend.set_due_complete(card, True)
    await backend.rename_card(card, "Renamed")
    stored = (await backend.board_snapshot("b-product")).card(card.id)
    assert (stored.due, stored.start, stored.due_complete, stored.name) == (
        due, due - timedelta(days=1), True, "Renamed")
    await backend.set_due(card, None)
    await backend.set_start(card, None)
    stored = (await backend.board_snapshot("b-product")).card(card.id)
    assert stored.due is None and stored.start is None


async def test_one_card_starts_before_its_due_date() -> None:
    cards = (await DemoBackend().board_snapshot("b-product")).cards
    assert [c.name for c in cards if c.start] == ["Offline cache for boards"]


async def test_move_card_to_a_numeric_position() -> None:
    backend = DemoBackend()
    snapshot = await backend.board_snapshot("b-product")
    cards = snapshot.cards_in(snapshot.lists[0].id)
    first, _, third = cards
    moved = await backend.move_card(third, third.list_id, str((first.pos + cards[1].pos) / 2))
    assert first.pos < moved.pos < cards[1].pos
    assert (await backend.move_card(third, third.list_id, "top")).pos < first.pos
    assert (await backend.move_card(third, third.list_id, "bottom")).pos > cards[1].pos
    with pytest.raises(BackendError):
        await backend.move_card(third, third.list_id, "soon")


async def test_archived_cards_and_restore() -> None:
    backend = DemoBackend()
    archived = await backend.archived_cards("b-product")
    assert [c.name for c in archived] == ["Drag and drop cards with the mouse"]
    assert await backend.archived_cards("b-home") == []
    restored = await backend.restore_card(archived[0])
    assert not restored.closed
    snapshot = await backend.board_snapshot("b-product")
    assert snapshot.card(restored.id).list_id == archived[0].list_id and snapshot.card(restored.id).pos == 99
    assert await backend.archived_cards("b-product") == []
    with pytest.raises(BackendError):
        await backend.restore_card(archived[0])
