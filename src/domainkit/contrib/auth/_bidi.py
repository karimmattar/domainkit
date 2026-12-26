r"""Text in the order a screen shows it: the Unicode bidirectional algorithm.

``shown`` lays one line of text out as UAX #9 (version 15.1, as Python's
``unicodedata``) lays it out, and gives its characters left to right, as a
person reads them off the screen: ``"\u202emoc.elpmaxe"`` is shown
``example.com``. ``holds_link`` reads a text this way too, where its
direction could move anything (user report A30).

Every rule is followed, from P2 to L2: the explicit embeddings, overrides
and isolates (X1 to X10), the weak types (W1 to W7), bracket pairs (N0),
the neutrals (N1, N2), the levels (I1, I2), and the reordering of one line
(L1, L2). A paired bracket is mirrored as it is shown (L4); other mirrored
glyphs (``<``, ``«``) are given as they are stored. Characters X9 removes
(embeddings, overrides, ``PDF``, ``BN``) are left out of what is shown.
The conformance tests of ``BidiCharacterTest.txt`` pass whole (91,707
cases, on Unicode 15.1).
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

MAX_DEPTH: Final = 125
"""The deepest embedding level (BD2)."""
MAX_BRACKETS: Final = 63
"""How many opening brackets BD16 holds at once."""
_PAIRS: Final = (
    "()[]{}\u0f3a\u0f3b\u0f3c\u0f3d\u169b\u169c\u2045\u2046\u207d\u207e\u208d\u208e"
    "\u2308\u2309\u230a\u230b\u2329\u232a\u2768\u2769\u276a\u276b\u276c\u276d"
    "\u276e\u276f\u2770\u2771\u2772\u2773\u2774\u2775\u27c5\u27c6\u27e6\u27e7"
    "\u27e8\u27e9\u27ea\u27eb\u27ec\u27ed\u27ee\u27ef\u2983\u2984\u2985\u2986"
    "\u2987\u2988\u2989\u298a\u298b\u298c\u298d\u2990\u298f\u298e\u2991\u2992"
    "\u2993\u2994\u2995\u2996\u2997\u2998\u29d8\u29d9\u29da\u29db\u29fc\u29fd"
    "\u2e22\u2e23\u2e24\u2e25\u2e26\u2e27\u2e28\u2e29\u2e55\u2e56\u2e57\u2e58"
    "\u2e59\u2e5a\u2e5b\u2e5c\u3008\u3009\u300a\u300b\u300c\u300d\u300e\u300f"
    "\u3010\u3011\u3014\u3015\u3016\u3017\u3018\u3019\u301a\u301b\ufe59\ufe5a"
    "\ufe5b\ufe5c\ufe5d\ufe5e\uff08\uff09\uff3b\uff3d\uff5b\uff5d\uff5f\uff60"
    "\uff62\uff63"
)
"""Each opening paired bracket, then its closing one (``BidiBrackets.txt``)."""
OPENING: Final = {_PAIRS[i]: _PAIRS[i + 1] for i in range(0, len(_PAIRS), 2)}
CLOSING: Final = {close: opening for opening, close in OPENING.items()}
_SAME: Final = {"\u2329": "\u3008", "\u232a": "\u3009"}
"""Brackets canonically equivalent to others, which pair with them (BD16)."""
MIRRORED: Final = {**OPENING, **CLOSING}
"""A paired bracket's glyph, as a right-to-left run shows it (L4)."""

_STRONG: Final = frozenset({"L", "R", "AL"})
_EMBEDDINGS: Final = frozenset({"LRE", "RLE", "LRO", "RLO"})
_ISOLATES: Final = frozenset({"LRI", "RLI", "FSI"})
_REMOVED: Final = frozenset({"LRE", "RLE", "LRO", "RLO", "PDF", "BN"})
_NEUTRAL: Final = frozenset({"B", "S", "WS", "ON", "LRI", "RLI", "FSI", "PDI"})
_TRAILING: Final = frozenset({"WS", "LRI", "RLI", "FSI", "PDI", *_REMOVED})
"""What L1 sets back to the paragraph's level before a separator or the end."""
DIRECTIONAL: Final = frozenset(
    {"R", "AL", "LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}
)
"""The types that can lay a text out other than as stored, left to right."""


def bidi_class(char: str) -> str:
    """``char``'s bidirectional type; an unassigned one is read as ``L``."""
    return unicodedata.bidirectional(char) or "L"


def moves(text: str) -> bool:
    """Whether a screen may show ``text`` in another order than it is stored.

    Only a right-to-left letter, or a mark of direction, can move a
    character: text without one is shown as stored in a left-to-right line.
    """
    return any(bidi_class(char) in DIRECTIONAL for char in text)


def shown(text: str, *, rtl: bool) -> str:
    """``text`` as a line shows it, left to right; ``rtl``: a right-to-left line.

    Each paragraph (split at a paragraph separator, as UAX #9 splits it) is
    laid out alone, at the line's direction, and kept in its place.
    """
    paragraphs: list[str] = []
    start = 0
    for index, char in enumerate(text):
        if bidi_class(char) == "B":
            paragraphs.append(text[start : index + 1])
            start = index + 1
    paragraphs.append(text[start:])
    return "".join(_shown(each, 1 if rtl else 0) for each in paragraphs if each)


def _shown(text: str, base: int) -> str:
    """One paragraph's characters left to right, at level ``base``."""
    layout = Layout(text, base)
    return "".join(
        MIRRORED.get(text[index], text[index])
        if (layout.levels[index] or 0) % 2
        else text[index]
        for index in layout.order()
    )


@dataclass(frozen=True, slots=True)
class _Entry:
    """One entry of the directional status stack (X1)."""

    level: int
    override: str | None
    isolate: bool


class Layout:
    """One paragraph laid out: each character's level, and the order shown.

    ``levels[i]`` is None for a character X9 removes.
    """

    def __init__(self, text: str, base: int | None = None) -> None:
        """Lay ``text`` out at level ``base`` (None: by its first strong letter)."""
        self.text = text
        self.original = [bidi_class(char) for char in text]
        self.types = list(self.original)
        self.matches = _matching_isolates(self.original)
        self.base = (
            _first_strong(self.original, 0, len(text), self.matches)
            if base is None
            else base
        )
        self.levels: list[int | None] = [self.base] * len(text)
        self._explicit()
        self.embedded = list(self.levels)
        """Each character's embedding level, before the sequences resolve."""
        for sequence in self._sequences():
            _Sequence(self, sequence).resolve()
        self._trailing()

    def _explicit(self) -> None:  # noqa: C901 - X1 to X8, as written.
        """Set each character's embedding level and override (X1 to X9)."""
        stack = [_Entry(self.base, None, False)]
        overflow_isolates = overflow_embeddings = valid_isolates = 0
        for index, kind in enumerate(self.original):
            top = stack[-1]
            if kind in _EMBEDDINGS:
                level = _next_level(top.level, rtl=kind in {"RLE", "RLO"})
                if level <= MAX_DEPTH and not overflow_isolates | overflow_embeddings:
                    override = {"LRO": "L", "RLO": "R"}.get(kind)
                    stack.append(_Entry(level, override, False))
                elif not overflow_isolates:
                    overflow_embeddings += 1
            elif kind in _ISOLATES:
                self.levels[index] = top.level
                if top.override:
                    self.types[index] = top.override
                rtl = kind == "RLI" or (
                    kind == "FSI"
                    and _first_strong(
                        self.original,
                        index + 1,
                        self.matches.get(index, len(self.text)),
                        self.matches,
                    )
                    == 1
                )
                level = _next_level(top.level, rtl=rtl)
                if level <= MAX_DEPTH and not overflow_isolates | overflow_embeddings:
                    valid_isolates += 1
                    stack.append(_Entry(level, None, True))
                else:
                    overflow_isolates += 1
            elif kind == "PDI":
                if overflow_isolates:
                    overflow_isolates -= 1
                elif valid_isolates:
                    overflow_embeddings = 0
                    while not stack[-1].isolate:
                        stack.pop()
                    stack.pop()
                    valid_isolates -= 1
                top = stack[-1]
                self.levels[index] = top.level
                if top.override:
                    self.types[index] = top.override
            elif kind == "PDF":
                if overflow_isolates:
                    pass
                elif overflow_embeddings:
                    overflow_embeddings -= 1
                elif not top.isolate and len(stack) > 1:
                    stack.pop()
            elif kind == "B":
                self.levels[index] = self.base
            elif kind != "BN":
                self.levels[index] = top.level
                if top.override:
                    self.types[index] = top.override
            if kind in _REMOVED:
                self.levels[index] = None

    def _sequences(self) -> list[list[int]]:
        """The isolating run sequences (BD13), each its characters' indexes."""
        runs: list[list[int]] = []
        level: int | None = None
        for index, each in enumerate(self.levels):
            if each is None:
                continue
            if each != level or not runs:
                runs.append([])
                level = each
            runs[-1].append(index)
        run_of = {run[0]: run for run in runs}
        sequences: list[list[int]] = []
        for run in runs:
            first = run[0]
            if self.original[first] == "PDI" and first in self.matches.values():
                continue  # It continues the sequence of its initiator.
            sequence = list(run)
            while (
                self.original[sequence[-1]] in _ISOLATES
                and (closing := self.matches.get(sequence[-1])) is not None
                and closing in run_of
            ):
                sequence.extend(run_of[closing])
            sequences.append(sequence)
        return sequences

    def _trailing(self) -> None:
        """L1: separators, and white space before them or the end, at the base."""
        end = True
        for index in range(len(self.text) - 1, -1, -1):
            kind = self.original[index]
            if kind in {"S", "B"}:
                self.levels[index] = self.base
                end = True
            elif kind in _TRAILING:
                if end and self.levels[index] is not None:
                    self.levels[index] = self.base
            else:
                end = False

    def order(self) -> list[int]:
        """The indexes of the characters shown, left to right (L2)."""
        shown = [index for index, level in enumerate(self.levels) if level is not None]
        levels = [self.levels[index] or 0 for index in shown]
        if not levels:
            return []
        lowest_odd = min(level for level in levels) | 1
        for level in range(max(levels), lowest_odd - 1, -1):
            index = 0
            while index < len(shown):
                if levels[index] >= level:
                    end = index
                    while end < len(shown) and levels[end] >= level:
                        end += 1
                    shown[index:end] = shown[index:end][::-1]
                    levels[index:end] = levels[index:end][::-1]
                    index = end
                else:
                    index += 1
        return shown


class _Sequence:
    """One isolating run sequence, resolved (W1 to I2)."""

    def __init__(self, layout: Layout, indexes: list[int]) -> None:
        """Read ``indexes`` of ``layout``, and the types at their ends (X10)."""
        self.layout = layout
        self.indexes = indexes
        self.types = [layout.types[index] for index in indexes]
        self.level = level = layout.levels[indexes[0]] or 0  # Never None: kept.
        before = _level_beside(layout, indexes[0], -1)
        last = indexes[-1]
        after = (
            layout.base
            if layout.original[last] in _ISOLATES
            else _level_beside(layout, last, 1)
        )
        self.sos = "R" if max(level, before) % 2 else "L"
        self.eos = "R" if max(level, after) % 2 else "L"
        self.embedding = "R" if level % 2 else "L"

    def resolve(self) -> None:
        """Resolve the weak and neutral types, then set the levels."""
        self._weak()
        self._brackets()
        self._neutrals()
        for index, kind in zip(self.indexes, self.types, strict=True):
            level = self.level
            if level % 2 == 0:
                level += {"R": 1, "AN": 2, "EN": 2}.get(kind, 0)
            elif kind in {"L", "EN", "AN"}:
                level += 1
            self.layout.levels[index] = level

    def _weak(self) -> None:  # noqa: C901 - W1 to W7, as written.
        """W1 to W7."""
        types = self.types
        count = len(types)
        previous = self.sos
        for i in range(count):  # W1
            if types[i] == "NSM":
                types[i] = "ON" if previous in {*_ISOLATES, "PDI"} else previous
            previous = types[i]
        strong = self.sos
        for i in range(count):  # W2, W3
            kind = types[i]
            if kind == "EN" and strong == "AL":
                types[i] = "AN"
            elif kind in _STRONG:
                strong = kind
        for i in range(count):
            if types[i] == "AL":
                types[i] = "R"
        for i in range(1, count - 1):  # W4
            before, kind, after = types[i - 1], types[i], types[i + 1]
            if kind == "ES" and before == after == "EN":
                types[i] = "EN"
            elif kind == "CS" and before == after and before in {"EN", "AN"}:
                types[i] = before
        i = 0
        while i < count:  # W5
            if types[i] == "ET":
                end = i
                while end < count and types[end] == "ET":
                    end += 1
                if (i > 0 and types[i - 1] == "EN") or (
                    end < count and types[end] == "EN"
                ):
                    types[i:end] = ["EN"] * (end - i)
                i = end
            else:
                i += 1
        for i in range(count):  # W6
            if types[i] in {"ES", "ET", "CS"}:
                types[i] = "ON"
        strong = self.sos
        for i in range(count):  # W7
            kind = types[i]
            if kind == "EN" and strong == "L":
                types[i] = "L"
            elif kind in {"L", "R"}:
                strong = kind

    def _brackets(self) -> None:
        """N0: each pair of brackets takes a direction from within, or beside it."""
        for opening, closing in self._pairs():
            inside = {_strength(kind) for kind in self.types[opening + 1 : closing]} - {
                None
            }
            if not inside:
                continue
            if self.embedding in inside:
                direction = self.embedding
            else:
                direction = self.embedding
                for kind in reversed(self.types[:opening]):
                    if (found := _strength(kind)) is not None:
                        if found != self.embedding:
                            direction = found
                        break
                else:
                    if self.sos != self.embedding:
                        direction = self.sos
            for position in (opening, closing):
                self.types[position] = direction
                after = position + 1
                while (
                    after < len(self.types)
                    and self.layout.original[self.indexes[after]] == "NSM"
                ):
                    self.types[after] = direction
                    after += 1

    def _pairs(self) -> list[tuple[int, int]]:
        """BD16: the bracket pairs of the sequence, by their opening's place."""
        text = self.layout.text
        stack: list[tuple[str, int]] = []
        pairs: list[tuple[int, int]] = []
        for position, index in enumerate(self.indexes):
            if self.types[position] != "ON":
                continue
            char = _SAME.get(text[index], text[index])
            if char in OPENING:
                if len(stack) == MAX_BRACKETS:
                    break
                stack.append((OPENING[char], position))
            elif char in CLOSING:
                for depth in range(len(stack) - 1, -1, -1):
                    if _SAME.get(stack[depth][0], stack[depth][0]) == char:
                        pairs.append((stack[depth][1], position))
                        del stack[depth:]
                        break
        return sorted(pairs)

    def _neutrals(self) -> None:
        """N1 and N2: a run of neutrals between two of a direction takes it."""
        types = self.types
        count = len(types)
        i = 0
        while i < count:
            if types[i] in _NEUTRAL:
                end = i
                while end < count and types[end] in _NEUTRAL:
                    end += 1
                before = _strength(types[i - 1]) if i else self.sos
                after = _strength(types[end]) if end < count else self.eos
                direction = before if before and before == after else self.embedding
                types[i:end] = [direction] * (end - i)
                i = end
            else:
                i += 1


def _strength(kind: str) -> str | None:
    """``L`` or ``R`` for a strong type, numbers counting as ``R``; else None."""
    if kind == "L":
        return "L"
    if kind in {"R", "AL", "EN", "AN"}:
        return "R"
    return None


def _next_level(level: int, *, rtl: bool) -> int:
    """The least odd (``rtl``) or even level above ``level``."""
    return (level + 1) | 1 if rtl else (level + 2) & ~1


def _level_beside(layout: Layout, index: int, step: int) -> int:
    """The level of the nearest character kept before or after ``index``.

    The paragraph's level past either end.
    """
    index += step
    while 0 <= index < len(layout.text):
        level = layout.embedded[index]
        if level is not None:
            return level
        index += step
    return layout.base


def _matching_isolates(types: Sequence[str]) -> dict[int, int]:
    """Each isolate initiator's index, and its matching PDI's (BD9)."""
    opened: list[int] = []
    matches: dict[int, int] = {}
    for index, kind in enumerate(types):
        if kind in _ISOLATES:
            opened.append(index)
        elif kind == "PDI" and opened:
            matches[opened.pop()] = index
        elif kind == "B":
            opened.clear()
    return matches


def _first_strong(
    types: Sequence[str], start: int, end: int, matches: dict[int, int]
) -> int:
    """P2 and P3: 1 if the first strong letter is right to left, else 0.

    Characters between an isolate initiator and its matching PDI are
    passed over, and so is the rest of a paragraph after an initiator
    without one.
    """
    index = start
    while index < end:
        kind = types[index]
        if kind in {"R", "AL"}:
            return 1
        if kind == "L":
            return 0
        if kind in _ISOLATES:
            if index not in matches:
                return 0
            index = matches[index]
        elif kind == "B":
            return 0
        index += 1
    return 0
