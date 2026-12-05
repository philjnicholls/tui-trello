import unicodedata

import pytest
from rich.cells import cell_len
from rich.console import Console
from rich.text import Text

from tui_trello.ui import arabic, bidi
from tui_trello.ui.bidi import BidiText, base_is_rtl, fit, has_rtl, visual


@pytest.fixture(autouse=True)
def unshaped(monkeypatch):
    """These tests are about reordering: the raw letters, in display order. Shaping has tests of its own below."""
    monkeypatch.setattr(bidi, "SHAPING", False)


@pytest.fixture
def shaped(monkeypatch):
    monkeypatch.setattr(bidi, "SHAPING", True)


@pytest.mark.parametrize(("logical", "display"), [
    ("plain english", "plain english"),
    ("مرحبا world", "world ابحرم"),
    ("Fix الصفحة الرئيسية now", "Fix ةيسيئرلا ةحفصلا now"),
    ("خطأ 123 في النموذج", "جذومنلا يف 123 أطخ"),  # digits after Arabic letters (AN) still read left to right
    ("إصلاح (عاجل)", "(لجاع) حالصإ"),  # brackets are mirrored
    ("السعر: 1,000 €", "€ 1,000 :رعسلا"),
    ("50% خصم", "مصخ 50%"),
    # Digits after an Arabic letter are Arabic numbers (rule W2), so W5 doesn't attach the % to them: it lands on
    # the far side.
    ("خصم 50%", "%50 مصخ"),
    ("تحديث API إلى الإصدار 2.5", "2.5 رادصإلا ىلإ API ثيدحت"),
    ("الإصدار ٢٫٥ جاهز", "زهاج ٢٫٥ رادصإلا"),  # Arabic-Indic digits and the Arabic decimal separator
    ("هل انتهيت؟ نعم، تماما", "امامت ،معن ؟تيهتنا له"),  # the Arabic question mark and comma
])
def test_visual(logical: str, display: str) -> None:
    assert visual(logical).plain == display


def test_direction() -> None:
    assert has_rtl("abc ب") and not has_rtl("abc 123")
    assert base_is_rtl("123 مرحبا abc") and not base_is_rtl("abc مرحبا")


def test_visual_keeps_styles() -> None:
    text = Text.assemble(("مرحبا", "bold"), " ", ("عالم", "italic"))
    result = visual(text)
    assert result.plain == "ملاع ابحرم"
    assert str(result.get_style_at_offset(Console(), 0)) == "italic"
    assert str(result.get_style_at_offset(Console(), 5)) == "bold"


def test_fit_cuts_the_logical_end() -> None:
    line = fit("بطاقة باسم طويل جدا جدا", 12)
    assert line.cell_len == 12
    assert line.plain.startswith("…")  # the end of the sentence is cut, and in RTL the end is on the left
    assert line.plain.endswith("ةقاطب")  # ...so the first word is still there, on the right


def render(renderable, width: int) -> list[str]:
    console = Console(width=width, record=True, color_system=None)
    console.print(renderable)
    return console.export_text().splitlines()


def test_bidi_text_wraps_before_reordering() -> None:
    lines = render(BidiText("واحد اثنان ثلاثة أربعة"), 12)
    # Logical lines "واحد اثنان" and "ثلاثة أربعة", each reordered and right-aligned: read top to bottom.
    assert [line.rstrip() for line in lines] == ["  نانثا دحاو", " ةعبرأ ةثالث"]


def test_bidi_text_leaves_ltr_alone() -> None:
    assert render(BidiText("hello world"), 20) == ["hello world"]


def test_explicit_mode_outside_tmux(monkeypatch) -> None:
    import io

    from tui_trello.ui import bidi

    monkeypatch.delenv("TMUX", raising=False)
    out = io.StringIO()
    with bidi.explicit_mode(out):
        assert out.getvalue() == "\x1b[8l"
    assert out.getvalue() == "\x1b[8l\x1b[8h"


def test_explicit_mode_in_tmux(monkeypatch) -> None:
    import io

    from tui_trello.ui import bidi

    calls: list[tuple[str, ...]] = []

    def fake_tmux(*args: str) -> str | None:
        calls.append(args)
        return "off" if args[0] == "show" else ""

    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1,0")
    monkeypatch.setenv("TMUX_PANE", "%7")
    monkeypatch.setattr(bidi, "_tmux", fake_tmux)
    out = io.StringIO()
    with bidi.explicit_mode(out):
        assert out.getvalue() == "\x1bPtmux;\x1b\x1b[8l\x1b\\"
        assert calls[-1] == ("set", "-p", "-t", "%7", "allow-passthrough", "on")
    assert out.getvalue().endswith("\x1bPtmux;\x1b\x1b[8h\x1b\\")
    assert calls[-1] == ("set", "-pu", "-t", "%7", "allow-passthrough")  # put back as it was


@pytest.mark.parametrize("emoji", ["❤️", "👍🏽", "👨‍👩‍👦", "1️⃣"])
def test_visual_keeps_emoji_whole(emoji: str) -> None:
    assert emoji in visual(f"مرحبا {emoji} عالم").plain
    assert visual(f"مرحبا {emoji}").plain.startswith(emoji)


def test_visual_keeps_harakat_on_its_letter() -> None:
    kataba = "كَتَبَ"  # kaf, teh and beh, each with a fatha
    assert visual(kataba + " abc").plain == "abc " + "بَ" + "تَ" + "كَ"  # each fatha still after its letter


def test_harakat_take_no_cells() -> None:
    assert cell_len("كَتَبَ") == 3


def is_presentation_form(char: str) -> bool:
    return 0xFE70 <= ord(char) <= 0xFEFF


def arabic_letters(text: str) -> list[str]:
    return [char for char in text if unicodedata.bidirectional(char) == "AL"]


def test_visual_shapes_before_it_reorders(shaped) -> None:
    word = "مرحبا"
    assert visual(word).plain == arabic.shape(word)[::-1]  # the joined forms, in display order
    assert visual(word).plain != word[::-1]
    assert visual(f"Fix {word} now").plain == f"Fix {arabic.shape(word)[::-1]} now"


def test_visual_with_shaping_off_is_the_raw_letters_reversed() -> None:
    bidi.set_shaping(False)
    assert visual("مرحبا").plain == "ابحرم"
    bidi.set_shaping(True)
    assert visual("مرحبا").plain == "\ufe8e\ufe92\ufea3\ufeae\ufee3"  # the shaped letters, reversed


def test_shaping_keeps_styles(shaped) -> None:
    text = Text.assemble(("مرحبا", "bold"), " ", ("عالم", "italic"))
    result = visual(text)
    assert result.plain == arabic.shape("مرحبا عالم")[::-1]
    assert str(result.get_style_at_offset(Console(), 0)) == "italic"
    assert str(result.get_style_at_offset(Console(), 5)) == "bold"


def test_a_cut_line_ends_in_a_final_form(shaped) -> None:
    line = fit("مرحبا بالعالم", 11)  # cut after the ain: "مرحبا بالع…"
    assert line.plain.startswith("…") and cell_len(line.plain) == 11  # the logical end is the left of the line
    kept = arabic_letters(line.plain)[::-1]  # in reading order
    assert all(is_presentation_form(char) for char in kept)
    assert unicodedata.name(kept[-1]) == "ARABIC LETTER AIN FINAL FORM"  # nothing joins it after the cut


def test_a_terminal_that_shapes_itself_finds_nothing_left_to_join(shaped) -> None:
    shown = visual("مرحبا بالعالم").plain
    assert all(is_presentation_form(char) for char in arabic_letters(shown))
    assert cell_len(shown) == cell_len("مرحبا بالعالم")  # one cell for one: layout is untouched


def test_bidi_text_shapes_each_wrapped_line(shaped) -> None:
    console = Console(width=7)
    with console.capture() as captured:
        console.print(BidiText("مرحبا بالعالم"))
    letters = arabic_letters(captured.get())
    assert letters and all(is_presentation_form(char) for char in letters)
    first = captured.get().splitlines()[0].strip()
    assert first == arabic.shape("مرحبا")[::-1]  # the word ends where the line does: its last letter is final
