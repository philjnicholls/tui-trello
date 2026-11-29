from tui_trello.models import Card, CardList
from tui_trello.store import new_position, position_after


def cards(*positions: float) -> list[Card]:
    return [Card(f"c{n}", f"Card {n}", "l1", "b1", pos=pos) for n, pos in enumerate(positions)]


def test_up_and_down_in_the_middle_are_the_midpoint() -> None:
    three_in_a_row = cards(10, 20, 40, 80)
    assert new_position(three_in_a_row, "c3", "up") == "30.0"
    assert new_position(three_in_a_row, "c0", "down") == "30.0"


def test_into_first_and_last_place() -> None:
    row = cards(10, 20, 30)
    assert new_position(row, "c1", "up") == "top"
    assert new_position(row, "c1", "down") == "bottom"


def test_already_there() -> None:
    row = cards(10, 20, 30)
    assert new_position(row, "c0", "up") is None and new_position(row, "c0", "top") is None
    assert new_position(row, "c2", "down") is None and new_position(row, "c2", "bottom") is None


def test_top_and_bottom() -> None:
    row = cards(10, 20, 30)
    assert new_position(row, "c2", "top") == "top"
    assert new_position(row, "c0", "bottom") == "bottom"


def test_top_and_bottom_need_no_list() -> None:
    assert new_position([], "c9", "top") == "top" and new_position([], "c9", "bottom") == "bottom"
    assert new_position([], "c9", "up") is None


def test_up_and_down_land_beside_the_visible_card_not_at_the_end() -> None:
    row = cards(10, 20, 40, 80)
    shown = {"c1", "c2", "c3"}  # c0 is hidden
    assert new_position(row, "c2", "up", shown) == "15.0"  # between the hidden c0 and c1, never "top"
    assert new_position(row, "c1", "up", shown) is None
    assert new_position(row, "c1", "top", shown) == "top"  # the whole list's top
    assert new_position(row, "c0", "top", shown) is None


def lists(*positions: float) -> list[CardList]:
    return [CardList(f"l{n}", f"List {n}", "b1", pos) for n, pos in enumerate(positions)]


def test_new_position_moves_lists_as_it_does_cards() -> None:
    row = lists(10, 20, 40)
    assert new_position(row, "l2", "up") == "15.0"
    assert new_position(row, "l0", "down") == "30.0"
    assert new_position(row, "l1", "top") == "top" and new_position(row, "l0", "top") is None
    assert new_position(row, "l1", "bottom") == "bottom" and new_position(row, "l2", "bottom") is None


def test_position_after_is_the_midpoint_else_the_bottom() -> None:
    row = lists(10, 20, 40)
    assert position_after(row, "l0") == "15.0"
    assert position_after(row, "l1") == "30.0"
    assert position_after(row, "l2") == "bottom"  # the last
    assert position_after(row, None) == "bottom" and position_after([], None) == "bottom"
    assert position_after(row, "gone") == "bottom"
