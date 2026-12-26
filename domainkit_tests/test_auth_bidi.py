"""Text in the order a screen shows it: UAX #9, as ``holds_link`` reads it (A30).

``Layout`` passes Unicode's conformance tests whole
(``BidiCharacterTest.txt``, 91,707 cases, and ``BidiTest.txt``, 770,241,
on Unicode 15.1). ``CASES`` are the few of them that reach every line and
branch of the module, picked from both files by the lines they run, each
character written as one of its type (brackets kept): the file's own
characters may change type between Unicode versions, these do not.
"""

from typing import Final

import pytest

from domainkit.contrib.auth._bidi import Layout, moves, shown

LRE: Final = "\u202a"
RLE: Final = "\u202b"
PDF: Final = "\u202c"
LRO: Final = "\u202d"
RLO: Final = "\u202e"
LRI: Final = "\u2066"
PDI: Final = "\u2069"
CASES: Final = (
    # The text, its paragraph's level (None: by its first strong letter),
    # each character's level (x: removed), and the order shown.
    (
        (
            "a(a\u2067\u05d0[\u05d0\u2066a{a\u202b} {\u202c\u05d0}"
            "\u05d0\u2069a]a\u2069\u05d0)\u05d0"
        ),
        0,
        "0 0 0 0 1 1 1 1 2 2 2 x 3 3 3 x 3 3 3 1 2 1 2 0 1 0 1",
        "0 1 2 3 22 21 20 19 8 9 10 18 17 16 14 13 12 7 6 5 4 23 24 25 26",
    ),
    ("\u202e\u2068$\u2029", None, "x 1 2 0", "2 1 3"),
    ("a\u05d0[\u05d0]\xad\u0300", 0, "0 1 1 1 1 x 1", "0 6 4 3 2 1"),
    ("\u2068\u202d\u05d0\u2069", None, "0 x 2 0", "0 2 3"),
    ("(\u0627) 1,1", 0, "0 1 0 0 2 2 2", "0 1 2 3 4 5 6"),
    ("a$1\u202c", None, "0 0 0 x", "0 1 2"),
    (
        "a(({a![])}[a[]]\u05d0)",
        1,
        "2 1 1 1 2 1 1 1 1 1 1 2 1 1 1 1 1",
        "16 15 14 13 12 11 10 9 8 7 6 5 4 3 2 1 0",
    ),
    ("\u202d\u2069\u202d", None, "x 0 x", "1"),
    ("a 1 1+1", 1, "2 2 2 2 2 2 2", "0 1 2 3 4 5 6"),
    ("\u202e", None, "x", ""),
    ("1$\xad", None, "0 0 x", "0 1"),
    (f"a {LRO * 63}{RLO}aaa", None, "0 0 " + "x " * 64 + "124 124 124", "0 1 66 67 68"),
    (
        "a" + "(" * 64 + "a" + ")" * 64,
        1,
        " ".join(["2"] * 66 + ["1"] * 64),
        " ".join(map(str, [*range(129, 65, -1), 0, *range(1, 66)])),
    ),
)


@pytest.mark.parametrize(("text", "base", "levels", "order"), CASES)
def test_a_paragraph_is_laid_out_as_unicode_s_conformance_tests_say(
    text: str, base: int | None, levels: str, order: str
) -> None:
    """Each character's level, and the order a line shows them in."""
    layout = Layout(text, base)

    assert " ".join("x" if each is None else str(each) for each in layout.levels) == (
        levels
    )
    assert " ".join(map(str, layout.order())) == order


def test_a_line_is_read_left_to_right_as_shown() -> None:
    """An override reverses what it holds; an RTL line moves a mark's runs.

    Brackets a right-to-left run holds are shown mirrored (L4); the
    characters X9 removes are left out.
    """
    assert shown(f"{RLO}moc.elpmaxe", rtl=False) == "example.com"
    assert shown(f"{RLO}moc[.]elpmaxe", rtl=False) == "example[.]com"
    assert shown(f"{RLO}moc].[elpmaxe", rtl=False) == "example].[com"
    assert (
        shown("\u200fcom\u200f.\u200fevil", rtl=False) == "\u200fcom\u200f.\u200fevil"
    )
    assert shown("\u200fcom\u200f.\u200fevil", rtl=True) == "evil\u200f.\u200fcom\u200f"
    assert shown("a\u2029\u05d0\u05d1", rtl=False) == "a\u2029\u05d1\u05d0"
    assert shown("", rtl=True) == ""


def test_only_a_right_to_left_letter_or_a_mark_of_direction_moves_text() -> None:
    """Latin, digits and punctuation are shown as stored on a left-to-right line."""
    assert not moves("evil.com (1) - [x]")
    assert all(moves(each) for each in ("\u05d0", "\u0627", RLO, "\u2069", "\u200f"))


def test_past_the_deepest_level_marks_are_counted_and_matched_never_applied() -> None:
    """Past level 125 an isolate or an embedding overflows (X5a to X7).

    The conformance files hold no isolate past it: these are read off the
    rules, and python-bidi lays them out in the same order. A ``PDI``
    closes the isolate that overflowed, not the last valid one; a ``PDF``
    in an isolate that overflowed does nothing; one that closes an
    embedding that overflowed leaves the valid ones open; an embedding in
    an isolate that overflowed is not counted.
    """
    isolates = Layout(f"{LRI * 63}a{PDI}b", 0).levels
    ignored = Layout(f"{LRI * 63}{PDF}a", 0).levels
    uncounted = Layout(f"{LRI * 63}{LRE}a", 0).levels
    embeddings = Layout(f"{LRE * 63}{PDF}a{PDF}b", 0).levels

    assert isolates[:3] == [0, 2, 4]
    assert isolates[62:] == [124, 124, 124, 124]  # The last LRI, a, PDI, b.
    assert ignored[62:] == uncounted[62:] == [124, None, 124]
    assert embeddings[63:] == [None, 124, None, 122]


def test_a_bracket_pair_without_a_letter_before_takes_the_run_s_start() -> None:
    """N0: the context before a pair is its sequence's start, ``sos``, if no letter.

    After an embedding closes, the run's ``sos`` is the higher level's:
    a pair holding a Hebrew letter takes right to left from it.
    """
    layout = Layout(f"{RLE}a{PDF}(\u05d0)", 0)

    assert layout.levels == [None, 2, None, 1, 1, 1]
    assert layout.order() == [5, 4, 3, 1]
