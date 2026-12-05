"""Arabic letters in their joined shapes: `shape("مرحبا")`.

Arabic letters join: most take one of four shapes (isolated, initial, medial, final) from their neighbours. Terminals
that shape on their own (VTE's default, Konsole, mlterm) join the letters they are given in the order they are given,
but `ui/bidi.py` hands them text already in display order, so each letter would be joined to the wrong neighbour.
So the app shapes the letters itself, in reading order and before reordering: each letter becomes the character for the
shape it takes in its word (Arabic Presentation Forms-B, U+FE70 to U+FEFF; Forms-A, U+FB50 and up, for the letters of
Persian and Urdu), one character for one, with no ligatures: a lam before an alef stays two characters, each keeping its
cell. A shaping terminal leaves a presentation form alone, and one that doesn't shape still shows the joined form if its
font has the glyph; `[ui] arabic_shaping = false` turns this off for a font that hasn't. An SVG screenshot needs it for
the same reason: it holds one `<text>` element per character.
"""

import unicodedata
from functools import cache

FIRST, LAST = "ء", "ۓ"  # the Arabic letters, hamza to yeh barree with hamza (Persian, Urdu and the rest included)
TATWEEL = "ـ"  # the letter-stretching stroke: it joins both sides and is not drawn in another shape


@cache
def form(letter: str, which: str) -> str | None:
    """The presentation form of `letter` ("ISOLATED", "INITIAL", "MEDIAL" or "FINAL"), or None if it has none."""
    try:
        return unicodedata.lookup(f"{unicodedata.name(letter)} {which} FORM")
    except KeyError:
        return None


def is_letter(char: str) -> bool:
    # not the digits, the signs or the tatweel; a letter with no presentation form (Pashto, Sindhi) joins nothing,
    # because joins_next and joins_prev look for its initial and final forms
    return FIRST <= char <= LAST and unicodedata.category(char) == "Lo"


def joins_next(char: str) -> bool:
    """Whether `char` joins the letter after it: a letter with an initial form, or a tatweel."""
    return char == TATWEEL or (is_letter(char) and form(char, "INITIAL") is not None)


def joins_prev(char: str) -> bool:
    """Whether `char` can join the letter before it: a letter with a final form, or a tatweel."""
    return char == TATWEEL or (is_letter(char) and form(char, "FINAL") is not None)


def shape(text: str) -> str:
    """`text` with each Arabic letter in the shape its neighbours call for. Harakat (marks on a letter) are skipped
    over when looking for neighbours; every other character is left alone."""
    chars = list(text)
    letters = [i for i, c in enumerate(text) if unicodedata.category(c) != "Mn"]  # the characters that have neighbours
    for n, i in enumerate(letters):
        char = text[i]
        if not is_letter(char):
            continue
        before = joins_prev(char) and n > 0 and joins_next(text[letters[n - 1]])
        after = joins_next(char) and n + 1 < len(letters) and joins_prev(text[letters[n + 1]])
        which = ("MEDIAL" if before else "INITIAL") if after else ("FINAL" if before else "ISOLATED")
        chars[i] = form(char, which) or form(char, "ISOLATED") or char
    return "".join(chars)
