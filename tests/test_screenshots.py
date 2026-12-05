"""`scripts/screenshots.py`: its `annotate` draws numbered marks over Textual's SVG at terminal cells. The script is
loaded by path, as `test_release.py` runs `scripts/release_notes.py`."""

import importlib.util
import re
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "screenshots.py"
spec = importlib.util.spec_from_file_location("screenshots", SCRIPT)
assert spec and spec.loader
screenshots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(screenshots)  # importing it must not take any screenshot

# What Textual writes for a 130 x 30 terminal: 12.2 x 24.4 pixel cells between fixed margins
SVG = '<svg class="rich-terminal" viewBox="0 0 1604 782.0" xmlns="http://www.w3.org/2000/svg"><g/></svg>'


def circles(svg: str) -> list[tuple[float, float, str]]:
    found = re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="[\d.]+".*?>(\d+)</text>', svg)
    return [(float(x), float(y), number) for x, y, number in found]


def test_each_mark_is_drawn_at_the_centre_of_its_cell() -> None:
    marked = screenshots.annotate(SVG, (130, 30), [(1, 0, 0), (2, 129, 29), (3, 10, 5)])
    expected = [(9 + 0.5 * 12.2, 41 + 0.5 * 24.4, "1"), (9 + 129.5 * 12.2, 41 + 29.5 * 24.4, "2"),
                (9 + 10.5 * 12.2, 41 + 5.5 * 24.4, "3")]
    for (x, y, number), (want_x, want_y, want_number) in zip(circles(marked), expected, strict=True):
        assert (x, y, number) == (pytest.approx(want_x, abs=0.1), pytest.approx(want_y, abs=0.1), want_number)


def test_every_mark_is_inside_the_view_box() -> None:
    marked = screenshots.annotate(SVG, (130, 30), [(n, column, row) for n, (column, row) in enumerate(
        [(0, 0), (129, 0), (0, 29), (129, 29), (64, 14)], 1)])
    width, height = 1604, 782
    assert len(circles(marked)) == 5
    for x, y, _ in circles(marked):
        assert 0 < x < width and 0 < y < height
    assert marked.endswith("</svg>") and marked.count("<svg") == 1


def test_a_mark_off_the_screen_is_a_mistake() -> None:
    with pytest.raises(AssertionError, match="off the screen"):
        screenshots.annotate(SVG, (130, 30), [(1, 130, 0)])
    with pytest.raises(AssertionError, match="off the screen"):
        screenshots.annotate(SVG, (130, 30), [(1, 0, 30)])


def test_no_marks_leaves_the_svg_alone() -> None:
    assert screenshots.annotate(SVG, (130, 30), []) == SVG


def test_the_script_imports_nothing_from_arabic_forms() -> None:
    assert "arabic_forms" not in SCRIPT.read_text()
    assert not (SCRIPT.parent / "arabic_forms.py").exists()


async def test_a_real_screenshot_is_annotated_on_its_text(app, tmp_path, monkeypatch) -> None:
    """The marks a shot asks for land on the cell where its text starts, found from the screen."""
    monkeypatch.setattr(screenshots, "OUT", tmp_path)
    async with app.run_test(size=(130, 30)) as pilot:
        await pilot.pause()
        column, row = screenshots.find(app, "Next up")
        screenshots.save(app, "lists", screenshots.marks_at(app, "Next up"))
        svg = (tmp_path / "lists.svg").read_text()
        [(x, y, number)] = circles(svg)
        assert number == "1" and x == pytest.approx(9 + (max(column - 2, 0) + 0.5) * 12.2, abs=0.2)
        assert y == pytest.approx(41 + (row + 0.5) * 24.4, abs=0.2)
