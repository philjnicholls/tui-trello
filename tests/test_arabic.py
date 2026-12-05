"""`ui/arabic.py`: Arabic letters in the shape their neighbours call for."""

import unicodedata

from tui_trello.ui import bidi
from tui_trello.ui.arabic import is_letter, joins_next, joins_prev, shape
from tui_trello.ui.bidi import has_rtl, visual


def test_shape_joins_a_word() -> None:
    # meem initial, reh final (it joins only the letter before it), hah initial, beh medial, alef final
    assert shape("مرحبا") == "\ufee3\ufeae\ufea3\ufe92\ufe8e"


def test_lam_alef_stays_two_cells() -> None:
    assert shape("بلا") == "\ufe91\ufee0\ufe8e"  # beh initial, lam medial, alef final: three characters, no ligature
    assert shape("لا") == "\ufedf\ufe8e"
    assert len(shape("الصفحة")) == len("الصفحة")


def test_hamza_and_right_joining_letters_break_the_join() -> None:
    assert shape("ءا") == "\ufe80\ufe8d"  # hamza joins nothing, so the alef after it is isolated
    assert shape("دب") == "\ufea9\ufe8f"  # dal joins nothing after it: dal and beh are both isolated
    assert shape("بد") == "\ufe91\ufeaa"  # ...but it takes the join from the letter before it


def test_persian_and_urdu_letters_join() -> None:
    # keheh/kaf, teh, alef, beh: "کتاب"; and peh, cheh, jeh, gaf, farsi yeh, noon ghunna, ttehs
    assert shape("کتاب") == "\ufb90\ufe98\ufe8e\ufe8f"  # keheh initial, teh medial, alef final... then beh
    assert shape("پ") == "\ufb56" and shape("چ") == "\ufb7a" and shape("ژ") == "\ufb8a" and shape("گ") == "\ufb92"
    assert shape("پپ") == "\ufb58\ufb57"  # peh initial, final
    assert shape("پپپ") == "\ufb58\ufb59\ufb57"
    assert shape("گی") == "\ufb94\ufbfd"  # gaf initial, farsi yeh final
    assert shape("ٹ") == "\ufb66" and shape("ں") == "\ufb9e" and shape("ے") == "\ufbae"
    assert shape("ژا") == "\ufb8a\ufe8d"  # jeh joins nothing after it
    assert len(shape("پاکستان")) == len("پاکستان")


def test_other_text_is_unchanged() -> None:
    for text in ("Fix it", "2.5 ٢٫٥ 50%", "ok 😀 👍🏽", "(x) - y"):
        assert shape(text) == text
    assert shape("ك\u064eت\u064eب\u064e")[1] == "\u064e"  # a fatha stays where it was, and doesn't break the join
    assert shape("ك\u064eت\u064eب\u064e") == "\ufedb\u064e\ufe98\u064e\ufe90\u064e"


def test_shaped_text_is_still_rtl() -> None:
    shaped = shape("مرحبا")
    assert has_rtl(shaped)
    assert all(unicodedata.bidirectional(char) == "AL" for char in shaped)
    bidi.set_shaping(False)  # already shaped: reordering it needs no shaping
    try:
        assert visual(shaped).plain == shaped[::-1]
    finally:
        bidi.set_shaping(True)


def test_letters_without_a_presentation_form_are_not_shapeable() -> None:
    # Pashto hah with hamza, tsah and ae: no forms to shape to, so they are left as they are and join nothing
    assert shape("ځځ") == "ځځ" and shape("څە") == "څە"
    assert shape("بځب") == "\ufe8fځ\ufe8f" and shape("پڅپ") == "\ufb56څ\ufb56"  # the letters by it stand alone
    assert is_letter("ب") and is_letter("پ")
    assert is_letter("ځ") and is_letter("څ") and not is_letter("ە")  # the first two are letters ...
    assert not any(joins_next(char) or joins_prev(char) for char in "ځڅە")  # ... that join nothing
