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


async def test_create_rename_move_and_archive_a_list() -> None:
    backend = DemoBackend()
    before = await backend.board_snapshot("b-product")
    first, second = before.lists[0], before.lists[1]
    middle = await backend.create_list("b-product", "Ideas", str((first.pos + second.pos) / 2))
    lists = (await backend.board_snapshot("b-product")).lists
    assert [lst.name for lst in lists][:3] == [first.name, "Ideas", second.name]
    assert (await backend.create_list("b-product", "Last")).pos > lists[-1].pos
    assert (await backend.lists("b-product"))[-1].name == "Last"
    assert (await backend.rename_list(middle, "Better")).name == "Better"
    await backend.move_list(middle, "top")
    assert (await backend.board_snapshot("b-product")).lists[0].name == "Better"
    with pytest.raises(BackendError):
        await backend.move_list(middle, "soon")
    with pytest.raises(BackendError):
        await backend.create_list("b-gone", "Nope")

    doing = next(lst for lst in lists if lst.name == "Doing")
    in_doing = {c.id for c in before.cards if c.list_id == doing.id}
    assert in_doing and (await backend.my_work()).cards
    await backend.archive_list(doing)
    after = await backend.board_snapshot("b-product")
    assert doing.id not in {lst.id for lst in after.lists} and not in_doing & {c.id for c in after.cards}
    assert not in_doing & {c.id for c in (await backend.my_work()).cards}
    assert doing.id not in (await backend.my_work()).lists


async def test_move_a_card_to_another_board() -> None:
    backend = DemoBackend()
    product = await backend.board_snapshot("b-product")
    home = await backend.board_snapshot("b-home")
    card = next(c for c in product.cards if {lb.id for lb in c.labels} == {"bug", "blocked"})
    to_do = next(lst for lst in home.lists if lst.name == "To do")
    first = min(c.pos for c in home.cards if c.list_id == to_do.id)
    moved = await backend.move_card_to_board(card, "b-home", to_do.id)
    assert (moved.board_id, moved.list_id) == ("b-home", to_do.id) and moved.pos < first
    assert card.id not in {c.id for c in (await backend.board_snapshot("b-product")).cards}
    assert moved in (await backend.board_snapshot("b-home")).cards
    assert {lb.id for lb in moved.labels} == {"bug", "blocked"}  # Home has the same labels
    arabic = await backend.board_snapshot("b-arabic")
    again = await backend.move_card_to_board(moved, "b-arabic", arabic.lists[0].id)
    assert {lb.id for lb in again.labels} == {"blocked"}  # the Arabic board's "bug" label has another id
    with pytest.raises(BackendError):
        await backend.move_card_to_board(again, "b-home", arabic.lists[0].id)


async def test_copy_a_card_with_its_checklists_and_attachments() -> None:
    backend = DemoBackend()
    snapshot = await backend.board_snapshot("b-product")
    card = next(c for c in snapshot.cards if c.name == "Move cards between lists")
    checklists, attachments = await backend.checklists(card.id), await backend.attachments(card.id)
    assert checklists and attachments and (await backend.comments(card.id))
    copy = await backend.copy_card(card, card.list_id, "Copy of it", "bottom")
    assert copy.id != card.id and copy.url != card.url and copy.name == "Copy of it"
    assert (copy.desc, copy.labels, copy.member_ids, copy.due) == (card.desc, card.labels, card.member_ids, card.due)
    assert copy.pos > card.pos
    assert await backend.comments(copy.id) == [] and copy.comment_count == 0
    new_checklists = await backend.checklists(copy.id)
    assert [c.name for c in new_checklists] == [c.name for c in checklists]
    old_ids = {c.id for c in checklists} | {i.id for c in checklists for i in c.items}
    assert not old_ids & ({c.id for c in new_checklists} | {i.id for c in new_checklists for i in c.items})
    assert copy.checklist == card.checklist
    new_attachments = await backend.attachments(copy.id)
    assert [a.name for a in new_attachments] == [a.name for a in attachments] and copy.attachment_count == len(
        attachments)
    assert not {a.id for a in attachments} & {a.id for a in new_attachments}
    assert all(copy.id in a.url for a in new_attachments if a.is_upload)
    assert await backend.checklists(card.id) == checklists and len(await backend.comments(card.id)) == 3  # untouched
    other = next(lst for lst in snapshot.lists if lst.name == "Done")
    assert (await backend.copy_card(card, other.id, "On another list")).list_id == other.id


async def test_create_close_and_star_a_board() -> None:
    backend = DemoBackend()
    board = await backend.create_board("Garden plans")
    assert board.url.startswith("https://trello.example/b/") and board.url.endswith("/garden-plans")
    snapshot = await backend.board_snapshot(board.id)
    assert [lst.name for lst in snapshot.lists] == ["To Do", "Doing", "Done"]
    assert len(snapshot.labels) == 6 and all(not lb.name for lb in snapshot.labels) and not snapshot.cards
    assert board.id in [b.id for b in await backend.boards()]
    await backend.close_board(board.id)
    assert board.id not in [b.id for b in await backend.boards()]
    assert board.id not in (await backend.my_work()).boards
    with pytest.raises(BackendError):
        await backend.board_snapshot(board.id)

    boards = await backend.boards()
    assert [b.name for b in boards][0] == "Product roadmap"
    home = next(b for b in boards if b.name == "Home")
    assert (await backend.set_starred(home, True)).starred
    assert [b.name for b in await backend.boards()][:2] == ["Home", "Product roadmap"]
    await backend.set_starred(home, False)
    assert [b.name for b in await backend.boards()][0] == "Product roadmap"
