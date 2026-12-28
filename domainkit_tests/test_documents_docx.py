"""``fill_docx``: placeholders Word split into runs, filled; archive and XML bounded.

The documents are built here, part by part, as Word writes them: a
placeholder spread over runs by a spelling mark, text boxes kept twice
(``mc:Choice`` and ``mc:Fallback``), headers, footers, and footnotes.
"""

import asyncio
import concurrent.futures
import contextlib
import io
import os
import random
import string
import struct
import sys
import threading
import time
import tracemalloc
import unicodedata
import warnings
import zipfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any, Final

import pytest
from lxml import etree

from domainkit.conf import override_settings
from domainkit.contrib.auth._bidi import Layout
from domainkit.documents import (
    ArchiveLimits,
    DocumentError,
    PlaceholderError,
    Placeholders,
    afill_docx,
    aplaceholders,
    clean_html,
    fill_docx,
    overlay_pdf,
    placeholders,
)
from domainkit.documents import docx as docx_module
from domainkit.exceptions import ImproperlyConfigured

W: Final = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NAMESPACES: Final = (
    f'xmlns:w="{W}" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
    'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'mc:Ignorable="w14 wp14"'
)
WORDML: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml"
MAIN: Final = f"{WORDML}.document.main+xml"
PNG: Final = bytes(range(256)) * 8
"""Bytes that hardly compress, as an image's."""


def part(root: str, body: str) -> str:
    """A part of WordprocessingML: ``body`` in ``root``, with Word's namespaces."""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f"<w:{root} {NAMESPACES}>{body}</w:{root}>"
    )


def docx(
    body: str,
    *,
    header: str | None = None,
    footer: str | None = None,
    footnotes: str | None = None,
    main: str = MAIN,
    styles: str = "",
    extra: Mapping[str, bytes] | None = None,
) -> bytes:
    """A Word document of ``body``'s paragraphs, and the other parts given."""
    parts = {"word/document.xml": part("document", f"<w:body>{body}</w:body>")}
    types = {"word/document.xml": main}
    for name, root, text in (
        ("word/header1.xml", "hdr", header),
        ("word/footer1.xml", "ftr", footer),
        ("word/footnotes.xml", "footnotes", footnotes),
    ):
        if text is not None:
            parts[name] = part(root, text)
            kind = {"hdr": "header", "ftr": "footer"}.get(root, root)
            types[name] = f"{WORDML}.{kind}+xml"
    overrides = "".join(
        f'<Override PartName="/{name}" ContentType="{kind}"/>'
        for name, kind in types.items()
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f"{overrides}</Types>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        for name, text in parts.items():
            archive.writestr(name, text)
        if "word/styles.xml" not in (extra or {}):
            archive.writestr("word/styles.xml", part("styles", styles))
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return out.getvalue()


def read(document: bytes, name: str = "word/document.xml") -> bytes:
    """One part of ``document``."""
    with zipfile.ZipFile(io.BytesIO(document)) as archive:
        return archive.read(name)


def paragraphs(document: bytes, name: str = "word/document.xml") -> list[str]:
    """Each paragraph's own text: a line break as a newline, a tab as a tab."""
    root = etree.fromstring(read(document, name))
    found = []
    for paragraph in root.iter(f"{{{W}}}p"):
        text = ""
        for node in paragraph.iter(f"{{{W}}}t", f"{{{W}}}br", f"{{{W}}}tab"):
            if next(node.iterancestors(f"{{{W}}}p")) is not paragraph:
                continue
            text += {"t": node.text or "", "br": "\n", "tab": "\t"}[
                etree.QName(node).localname
            ]
        found.append(text)
    return found


def runs(*texts: str, bold_first: bool = True) -> str:
    """A paragraph of one run per text; the first bold, a spelling mark between."""
    made = []
    for number, text in enumerate(texts):
        props = "<w:rPr><w:b/></w:rPr>" if bold_first and number == 0 else ""
        made.append(f'<w:r>{props}<w:t xml:space="preserve">{text}</w:t></w:r>')
    return "<w:p>" + '<w:proofErr w:type="spellStart"/>'.join(made) + "</w:p>"


# What is filled -----------------------------------------------------------------------


def test_a_placeholder_split_over_runs_takes_its_first_runs_formatting() -> None:
    """Word split ``{{client_name}}`` in three; the value goes to the bold run."""
    template = docx(runs("Dear {{cli", "ent_na", "me }}, welcome."))

    filled = fill_docx(template, {"client_name": "Salma"})

    assert paragraphs(filled) == ["Dear Salma, welcome."]
    root = etree.fromstring(read(filled))
    bold, plain, rest = root.iter(f"{{{W}}}r")
    assert bold.findtext(f"{{{W}}}t") == "Dear Salma"
    assert bold.find(f"{{{W}}}rPr/{{{W}}}b") is not None
    assert (plain.findtext(f"{{{W}}}t"), rest.findtext(f"{{{W}}}t")) == (
        "",
        ", welcome.",
    )


def test_prefixes_and_the_rest_of_the_archive_stay_as_they_were() -> None:
    """Word reads ``mc:Ignorable`` by prefix; other parts are not rewritten."""
    template = docx(runs("{{a}}"), extra={"word/media/image1.png": PNG})

    filled = fill_docx(template, {"a": "x"})

    xml = read(filled).decode()
    assert xml.startswith(
        "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>\n<w:document "
    )
    assert 'mc:Ignorable="w14 wp14"' in xml
    assert 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"' in xml
    assert "<w:b/>" in xml
    with (
        zipfile.ZipFile(io.BytesIO(template)) as before,
        zipfile.ZipFile(io.BytesIO(filled)) as after,
    ):
        assert after.namelist() == before.namelist()
        for name in before.namelist():
            if name != "word/document.xml":
                assert after.read(name) == before.read(name), name
        assert after.getinfo("word/styles.xml").date_time == (
            before.getinfo("word/styles.xml").date_time
        )


def test_several_placeholders_share_runs_and_repeat() -> None:
    """Replaced from the last, so each one's place holds; a name may come twice."""
    template = docx(
        runs("{{a}} and {{", "b}}{{a", "}} then {{ c.d }}.")
        + runs("{{b}}", bold_first=False)
    )

    filled = fill_docx(template, {"a": "1", "b": "22", "c.d": "333"})

    assert paragraphs(filled) == ["1 and 221 then 333.", "22"]


def test_tables_text_boxes_headers_footers_and_notes_are_filled() -> None:
    """A text box is two copies, Word's and the fallback; both are filled.

    A box's paragraphs are its own: the paragraph that holds the box reads
    its placeholder around it.
    """
    box = (
        "<w:r><mc:AlternateContent>"
        '<mc:Choice Requires="wps"><w:drawing><wps:wsp><wps:txbx><w:txbxContent>'
        + runs("in {{box}}")
        + "</w:txbxContent></wps:txbx></wps:wsp></w:drawing></mc:Choice>"
        "<mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>"
        + runs("in {{box}}")
        + "</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>"
        "</mc:AlternateContent></w:r>"
    )
    body = (
        f"<w:p><w:r><w:t>{{{{out</w:t></w:r>{box}<w:r><w:t>er}}}}</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc>" + runs("{{cell}}") + "</w:tc></w:tr></w:tbl>"
    )
    template = docx(
        body,
        header=runs("Ref. {{ref}}"),
        footer=runs("Page of {{client}}"),
        footnotes="<w:footnote>" + runs("{{note}}") + "</w:footnote>",
    )
    values = {
        "outer": "O",
        "box": "B",
        "cell": "C",
        "ref": "R-1",
        "client": "Salma",
        "note": "N",
    }

    filled = fill_docx(template, values)

    assert paragraphs(filled) == ["O", "in B", "in B", "C"]
    assert paragraphs(filled, "word/header1.xml") == ["Ref. R-1"]
    assert paragraphs(filled, "word/footer1.xml") == ["Page of Salma"]
    assert paragraphs(filled, "word/footnotes.xml") == ["N"]


def test_arabic_names_and_values_are_filled_as_they_are() -> None:
    """Arabic placeholders and values; the right-to-left run keeps its marks.

    Word shapes the letters when it lays the page out (or LibreOffice,
    through ``office_to_pdf``): the document holds the characters only.
    """
    rtl = (
        '<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:rPr><w:rtl/><w:lang w:bidi="ar-SA"/>'
        "</w:rPr><w:t>السيد {{ اسم_</w:t></w:r><w:r><w:rPr><w:rtl/></w:rPr>"
        "<w:t>العميل }} المحترم، رقم {{رقم.العقد}}</w:t></w:r></w:p>"
    )
    filled = fill_docx(docx(rtl), {"اسم_العميل": "سلمى الخطيب", "رقم.العقد": "٢٠٢٦/٤٥"})

    assert paragraphs(filled) == ["السيد سلمى الخطيب المحترم، رقم ٢٠٢٦/٤٥"]
    xml = read(filled).decode()
    assert (
        '<w:rtl/><w:lang w:bidi="ar-SA"/></w:rPr>'
        '<w:t xml:space="preserve">السيد سلمى الخطيب'
    ) in xml
    assert "<w:bidi/>" in xml


def test_values_may_be_isolated_in_their_direction() -> None:
    """Each line of a value between FSI and PDI, as ``<bdi>`` does (user report U7).

    An Arabic name in an English sentence never moves the words around
    it, nor does a direction mark it holds; an empty line stays empty.
    """
    filled = fill_docx(
        docx(runs("Dear {{name}}, of {{address}}{{empty}}.")),
        {"name": "سلمى\u202e", "address": "12 Nile St.\n\nCairo", "empty": ""},
        isolate=True,
    )
    plain = fill_docx(docx(runs("Dear {{name}}.")), {"name": "سلمى"})

    assert paragraphs(filled) == [
        "Dear \u2068سلمى\u202e\u2069, of \u206812 Nile St.\u2069\n\n\u2068Cairo\u2069."
    ]
    assert paragraphs(plain) == ["Dear سلمى."]


def test_a_value_s_own_pdi_never_closes_the_isolate_around_it() -> None:
    """Its isolates are balanced first: the isolate holds it all (user report U13).

    A ``PDI`` the value does not open is left out, so its override ends
    with it; an isolate it leaves open is closed before the value ends;
    its matched isolates and other marks are kept; a paragraph separator
    a line holds ends every isolate, so each piece is isolated alone. Laid
    out as UAX #9 lays out the paragraph, the words after the value keep
    their place.
    """
    filled = fill_docx(
        docx(runs("Dear {{name}}, welcome. {{open}}{{kept}}{{pieces}}")),
        {
            "name": "\u0633\u0644\u0645\u0649\u2069\u202eevil",
            "open": "a\u2067b",
            "kept": "a\u2067b\u2069c\u200f",
            "pieces": "x\u2029\u2069y",
        },
        isolate=True,
    )
    (paragraph,) = paragraphs(filled)

    assert paragraph == (
        "Dear \u2068\u0633\u0644\u0645\u0649\u202eevil\u2069, welcome. "
        "\u2068a\u2067b\u2069\u2069\u2068a\u2067b\u2069c\u200f\u2069"
        "\u2068x\u2069\u2029\u2068y\u2069"
    )
    layout = Layout(paragraph, 0)
    after = paragraph.index(", welcome.")
    assert layout.levels[after : after + len(", welcome.")] == [0] * 10


def test_values_are_text_never_markup() -> None:
    """``<``, ``&``, and quotes are escaped as written: no element is added."""
    value = '</w:t></w:r><w:r><w:t>"injected" & <b>'
    filled = fill_docx(docx(runs("{{x}}")), {"x": value})

    assert paragraphs(filled) == [value]
    root = etree.fromstring(read(filled))
    assert len(list(root.iter(f"{{{W}}}r"))) == 1


def test_line_breaks_and_tabs_become_words() -> None:
    """A value's lines are Word's line breaks; Windows line ends too."""
    filled = fill_docx(
        docx(runs(" To: {{address}}. ")),
        {"address": "12 Nile St.\r\nCairo\n\tEgypt\r"},
    )

    assert paragraphs(filled) == [" To: 12 Nile St.\nCairo\n\tEgypt\n. "]
    xml = read(filled).decode()
    assert (
        '<w:t xml:space="preserve"> To: 12 Nile St.</w:t><w:br/>'
        '<w:t xml:space="preserve">Cairo</w:t><w:br/><w:tab/>'
        '<w:t xml:space="preserve">Egypt</w:t><w:br/><w:t xml:space="preserve">. </w:t>'
    ) in xml


def test_a_document_without_placeholders_is_given_back_whole() -> None:
    """Nothing to fill, nothing given: every part as it was."""
    template = docx(runs("No placeholder here { } {x}."))

    filled = fill_docx(template, {})

    assert read(filled) == read(template)
    assert paragraphs(filled) == ["No placeholder here { } {x}."]


# What is refused ----------------------------------------------------------------------


def test_every_disagreement_is_refused_at_once() -> None:
    """No contract goes out with a placeholder left; nor a value lost to a typo."""
    template = docx(
        runs("{{client}} {{ client name }}")
        + runs("{{city")
        + runs("total }} {{amount}}")
        + runs("{{date}}", bold_first=False),
        header=runs("{{ref}}"),
    )

    with pytest.raises(PlaceholderError) as refused:
        fill_docx(template, {"client": "Salma", "amount": "10", "cleint": "x"})

    error = refused.value
    assert error.missing == ("date", "ref")
    assert error.unused == ("cleint",)
    assert error.malformed == ("{{ client name }}", "{{city", "total }}")
    assert str(error) == (
        "The placeholders and the values do not agree: no value for {{date}}, "
        "{{ref}}; no placeholder takes cleint; not a placeholder: "
        "'{{ client name }}', '{{city', 'total }}'."
    )
    assert isinstance(error, DocumentError)
    assert isinstance(error, ValueError)


def test_unused_values_may_be_allowed() -> None:
    """One set of values for several templates: those a template lacks are fine."""
    filled = fill_docx(docx(runs("{{a}}")), {"a": "1", "b": "2"}, allow_unused=True)

    assert paragraphs(filled) == ["1"]
    with pytest.raises(PlaceholderError) as refused:
        fill_docx(docx(runs("{{a}} {{c}}")), {"a": "1"}, allow_unused=True)
    assert (refused.value.missing, refused.value.unused) == (("c",), ())


def test_a_draft_leaves_what_has_no_value_or_makes_no_placeholder_as_written() -> None:
    """For a preview: what is left to fill or to fix shows where it is.

    Each ``allow_`` lets one kind through; the others are still refused.
    """
    template = docx(
        runs("Dear {{cli", "ent}}, of {{ city }}")
        + runs("{{ client name }} and {{", "date}}")
        + runs("total }}", bold_first=False),
    )
    values = {"client": "Salma"}

    draft = fill_docx(template, values, allow_missing=True, allow_malformed=True)

    assert paragraphs(draft) == [
        "Dear Salma, of {{ city }}",
        "{{ client name }} and {{date}}",
        "total }}",
    ]
    with pytest.raises(PlaceholderError) as missing:
        fill_docx(template, values, allow_malformed=True)
    with pytest.raises(PlaceholderError) as malformed:
        fill_docx(template, values, allow_missing=True)
    assert (missing.value.missing, missing.value.malformed) == (("city", "date"), ())
    assert (malformed.value.missing, malformed.value.malformed) == (
        (),
        ("{{ client name }} and {{date}}", "total }}"),
    )


def test_a_malformed_placeholder_is_quoted_briefly() -> None:
    """Forty characters from an opening brace, or up to a closing one."""
    with pytest.raises(PlaceholderError) as opened:
        fill_docx(docx(runs("x" * 100 + "{{" + "y" * 100)), {})
    with pytest.raises(PlaceholderError) as closed:
        fill_docx(docx(runs("{{a}}" + "x" * 100 + "}}" + "y" * 100)), {"a": "1"})

    assert opened.value.malformed == ("{{" + "y" * 38,)
    assert closed.value.malformed == ("x" * 38 + "}}",)


@pytest.mark.parametrize(
    ("value", "error"),
    [
        (12, TypeError),
        (None, TypeError),
        ("a\x00b", DocumentError),
        ("\x0b", DocumentError),
    ],
)
def test_a_value_is_text_xml_can_hold(value: Any, error: type[Exception]) -> None:  # noqa: ANN401 - any value.
    """Numbers and dates are formatted by the caller; control characters refused."""
    with pytest.raises(error, match="The value of 'x'"):
        fill_docx(docx(runs("{{x}}")), {"x": value})


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: b"%PDF-1.7", "is not a Word document"),
        (lambda: zip_of({"word/document.xml": b"<x/>"}), "is not a Word document"),
        (
            lambda: docx(
                "", main="application/vnd.ms-word.document.macroEnabled.main+xml"
            ),
            "not as a template or with macros",
        ),
        (
            lambda: docx("", main=f"{WORDML}.template.main+xml"),
            "not as a template or with macros",
        ),
    ],
)
def test_only_a_word_document_is_filled(
    make: Callable[[], bytes], message: str
) -> None:
    """Not a ZIP, no content types, a template's or a macro document's body."""
    with pytest.raises(DocumentError, match=message):
        fill_docx(make(), {})


class Pipe:
    """A named pipe nobody writes to: whatever opens it to read waits for good.

    So does a parse that opens it, as one of ``/dev/stdin`` would: its test
    then ends by its timeout, and fails. No thread watches it, so nothing
    else that opens the pipe meanwhile is taken for the parser.
    """

    def __init__(self, path: Path) -> None:
        """Make the pipe at ``path``."""
        self.path = path
        os.mkfifo(path)

    def close(self) -> None:
        """Free a reader that waits, if any, and remove the pipe.

        A pipe left behind would hold whatever reads the temporary files.
        """
        with contextlib.suppress(OSError):  # ENXIO: no reader waits.
            os.close(os.open(self.path, os.O_WRONLY | os.O_NONBLOCK))
        self.path.unlink()


@pytest.fixture
def pipe(tmp_path: Path) -> Iterator[Pipe]:
    """A named pipe that holds whatever opens it."""
    made = Pipe(tmp_path / "pipe")
    yield made
    made.close()


OUTSIDE: Final = (
    '<!DOCTYPE w:document [<!ENTITY % p SYSTEM "file://{pipe}"> %p;]>',
    '<!DOCTYPE w:document [<!ENTITY % p SYSTEM "{pipe}"> %p;]>',
    '<!DOCTYPE w:document SYSTEM "file://{pipe}">',
)
"""DTDs that name an outside file: a parameter entity, by URL and by path,
and an outside subset."""


@pytest.mark.parametrize(
    ("doctype", "text"),
    [
        ('<!DOCTYPE w:document [<!ENTITY x SYSTEM "file:///etc/passwd">]>', "&x;"),
        ('<!DOCTYPE w:document SYSTEM "https://attacker.example/w.dtd">', "{{a}}"),
        (
            '<!DOCTYPE w:document [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]>',
            "&b;&b;&b;",
        ),
        ("<!doctype w:document>", "{{a}}"),
        ('<!-- <!ENTITY x "y"> -->', "{{a}}"),
    ],
)
def test_a_part_with_a_dtd_is_refused_unread(doctype: str, text: str) -> None:
    """No entity is expanded and nothing is fetched: Word writes no DTD."""
    body = part("document", f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body>")
    xml = body.replace("?>\n", f"?>\n{doctype}\n", 1)
    template = replaced(docx(""), "word/document.xml", xml.encode())

    with pytest.raises(DocumentError, match="declares a DTD or an entity"):
        fill_docx(template, {"a": "1"})


@pytest.mark.timeout(10, method="signal")
@pytest.mark.parametrize("doctype", OUTSIDE)
@pytest.mark.parametrize("name", ["word/document.xml", "[Content_Types].xml"])
def test_a_dtd_naming_an_outside_file_is_refused_before_it_is_opened(
    pipe: Pipe, doctype: str, name: str
) -> None:
    """A parser without a DTD still opens an outside subset or parameter entity.

    A pipe that never ends (``/dev/stdin``, ``/proc/self/fd/1``) would hold
    the parse, and its thread, for good: the part is refused unread.
    """
    template = docx(runs("{{a}}"))
    original = read(template, name).decode()
    root = "w:document" if name == "word/document.xml" else "Types"
    declared = doctype.format(pipe=pipe.path).replace("w:document", root)
    xml = original.replace("?>\n", f"?>\n{declared}\n", 1)
    if not xml.startswith("<?xml"):
        xml = declared + xml

    with pytest.raises(DocumentError, match="declares a DTD or an entity"):
        fill_docx(replaced(template, name, xml.encode()), {"a": "1"})


@pytest.mark.timeout(10, method="signal")
@pytest.mark.parametrize("doctype", OUTSIDE)
def test_the_parser_resolves_an_outside_reference_to_nothing(
    pipe: Pipe, doctype: str
) -> None:
    """The second layer, under the check of the bytes: nothing is opened."""
    xml = doctype.format(pipe=pipe.path).replace("w:document", "r") + "<r/>"

    root = etree.fromstring(xml.encode(), docx_module._parser(etree))

    assert root.tag == "r"  # Parsed, the pipe not waited on.


@pytest.mark.timeout(10, method="signal")
@pytest.mark.parametrize("codec", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
def test_a_part_not_in_utf_8_is_not_read(pipe: Pipe, codec: str) -> None:
    """UTF-16 would hide a DTD from the check of the bytes: it is refused as such.

    With its byte order mark or without, the refusal says what it is.
    """
    xml = (
        f'<?xml version="1.0" encoding="{codec.upper()}"?>'
        f'<!DOCTYPE w:document SYSTEM "file://{pipe.path}">'
        f'<w:document xmlns:w="{W}"><w:body/></w:document>'
    )
    template = replaced(docx(""), "word/document.xml", xml.encode(codec))

    with pytest.raises(DocumentError, match="is in UTF-16 or UTF-32; it is read in"):
        fill_docx(template, {})


def test_a_part_in_utf_8_with_a_byte_order_mark_is_read() -> None:
    """Some tools write UTF-8's mark: the part is read all the same."""
    template = docx(runs("{{a}}"))
    marked = replaced(template, "word/document.xml", b"\xef\xbb\xbf" + read(template))

    assert paragraphs(fill_docx(marked, {"a": "1"})) == ["1"]


def test_an_entity_without_a_dtd_is_not_well_formed() -> None:
    """An undeclared entity stops the parse: nothing is guessed."""
    xml = part("document", "<w:body><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:body>")
    template = replaced(docx(""), "word/document.xml", xml.encode())

    with pytest.raises(DocumentError, match="is not well-formed XML"):
        fill_docx(template, {})


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (ArchiveLimits(max_bytes=100), "larger than 100 bytes"),
        (ArchiveLimits(max_parts=3), "more than 3 files"),
        (ArchiveLimits(max_part_bytes=1000), "inflates past 1,000 bytes in a file"),
        (ArchiveLimits(max_total_bytes=3000), "or 3,000 in all"),
    ],
)
def test_the_archive_is_read_within_its_limits(
    limits: ArchiveLimits, message: str
) -> None:
    """The stated sizes are checked before anything is inflated."""
    template = docx(runs("{{a}}"), extra={"word/media/image1.png": PNG})

    with pytest.raises(DocumentError, match=message):
        fill_docx(template, {"a": "1"}, limits=limits)


def test_a_zip_bomb_is_refused_by_its_ratio() -> None:
    """A part that inflates a thousandfold, past 100 KiB: Apache POI's rule."""
    bomb = docx(runs("{{a}}"), extra={"word/media/zeros.bin": bytes(2 * 1024 * 1024)})

    with pytest.raises(DocumentError, match="inflates more than 100 times"):
        fill_docx(bomb, {"a": "1"})
    fill_docx(bomb, {"a": "1"}, limits=ArchiveLimits(max_ratio=10_000))


def test_an_encrypted_or_twice_named_file_is_refused() -> None:
    """Which of two files of one name Word reads is not for us to guess."""
    template = docx(runs("{{a}}"))
    with zipfile.ZipFile(io.BytesIO(template)) as archive:
        files = [(info, archive.read(info)) for info in archive.infolist()]
    twice = io.BytesIO()
    with zipfile.ZipFile(twice, "w") as archive, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns of the duplicate.
        for info, data in files:
            archive.writestr(info.filename, data)
        archive.writestr("WORD/document.xml", b"<other/>")
    locked = bytearray(
        zip_of({**{i.filename: d for i, d in files}, "word/s.bin": b"x"})
    )
    central = locked.rindex(b"word/s.bin") - 46  # The central directory's entry.
    assert locked[central : central + 4] == b"PK\x01\x02"
    locked[central + 8] |= 0x1  # Its flags: encrypted.

    with pytest.raises(DocumentError, match="two files of one name"):
        fill_docx(twice.getvalue(), {"a": "1"})
    with pytest.raises(DocumentError, match="an encrypted file"):
        fill_docx(bytes(locked), {"a": "1"})


def test_a_damaged_archive_is_refused() -> None:
    """A file whose bytes no longer match its CRC-32."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
        archive.writestr("word/note.txt", b"original text")
    damaged = out.getvalue().replace(b"original text", b"ORIGINAL text")

    with pytest.raises(DocumentError, match="archive is damaged"):
        fill_docx(damaged, {})


@pytest.mark.parametrize(
    ("module", "call"),
    [
        ("lxml", lambda: fill_docx(b"", {})),
        ("pypdf", lambda: overlay_pdf(b"", b"")),
        ("nh3", lambda: clean_html("")),
    ],
)
def test_each_part_names_the_extra_it_needs(
    monkeypatch: pytest.MonkeyPatch, module: str, call: Callable[[], object]
) -> None:
    """Without ``domainkit[documents]``, the error says how to install it."""
    monkeypatch.setitem(sys.modules, module, None)

    with pytest.raises(ImportError) as missing:
        call()

    assert str(missing.value) == (
        f'domainkit.documents needs {module}: pip install "domainkit[documents]".'
    )


def stating(document: bytes, name: str, size: int) -> bytes:
    """``document`` whose central directory states ``size`` bytes for ``name``."""
    data = bytearray(document)
    entry = data.rindex(name.encode()) - 46
    assert data[entry : entry + 4] == b"PK\x01\x02"
    struct.pack_into("<I", data, entry + 24, size)
    return bytes(data)


def test_a_file_is_inflated_no_further_than_its_stated_size() -> None:
    """A bomb that states 10 bytes costs 10: ``ZipFile.read`` inflated it whole.

    The archive's own sizes pass every limit; the file then fails its
    checksum, and memory never held what it would have inflated to.
    """
    bomb = stating(
        docx(runs("{{a}}"), extra={"word/media/bomb.bin": bytes(32 * 1024 * 1024)}),
        "word/media/bomb.bin",
        10,
    )
    tracemalloc.start()
    try:
        with pytest.raises(DocumentError, match="archive is damaged"):
            fill_docx(bomb, {"a": "1"})
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert peak < 4 * 1024 * 1024


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_only_stored_and_deflated_files_are_read(method: int) -> None:
    """Word writes no other method; bzip2 and LZMA are refused uninflated."""
    template = docx(runs("{{a}}"))
    with zipfile.ZipFile(io.BytesIO(template)) as archive:
        files = {info.filename: archive.read(info) for info in archive.infolist()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("word/media/a.bin", b"x" * 100, compress_type=method)

    with pytest.raises(DocumentError, match="otherwise than stored or deflated"):
        fill_docx(out.getvalue(), {"a": "1"})


@pytest.mark.parametrize(
    "name",
    [
        "../../etc/cron.d/x",
        "/abs/x",
        "word\\..\\x.txt",
        "C:x",
        "word//x.xml",
        "./word/x.xml",
        "word/./x.xml",
        "word/\x01.xml",
        "",
    ],
)
def test_a_file_is_named_by_a_plain_relative_path(name: str) -> None:
    """What the archive is written back with is never a path that climbs or roots."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns of an odd name.
        template = replaced(docx(runs("{{a}}")), name, b"x")

    with pytest.raises(DocumentError, match="not a plain relative path"):
        fill_docx(template, {"a": "1"})


def test_folders_are_kept_and_names_compared_as_people_read_them() -> None:
    """A folder's entry is a plain path; two spellings of one name are refused."""
    with_folder = replaced(docx(runs("{{a}}")), "word/media/", b"")
    composed = unicodedata.normalize("NFC", "word/résumé.xml")
    decomposed = unicodedata.normalize("NFD", "word/résumé.xml")
    twice = replaced(replaced(docx(""), composed, b"<a/>"), decomposed, b"<b/>")

    with zipfile.ZipFile(io.BytesIO(fill_docx(with_folder, {"a": "1"}))) as archive:
        assert "word/media/" in archive.namelist()
    with pytest.raises(DocumentError, match="two files of one name"):
        fill_docx(twice, {})


@pytest.mark.timeout(20, method="signal")
def test_many_placeholders_in_one_text_cost_no_more_than_they_do() -> None:
    """Each text that changes is built once.

    Rebuilt for each placeholder, a text of 300,000 took a minute; built
    once, a fraction of a second. The work runs before the placeholders
    and values are compared, so a refused template would have cost it too.
    """
    count = 300_000
    body = "<w:p><w:r><w:t>" + "{{a}} " * count + "</w:t></w:r></w:p>"
    limits = ArchiveLimits(max_ratio=100_000)

    filled = fill_docx(docx(body), {"a": "x"}, limits=limits)

    assert paragraphs(filled) == ["x " * count]


@pytest.mark.timeout(20, method="signal")
def test_paragraphs_nested_deep_cost_no_more_than_flat_ones() -> None:
    """Each text is grouped with its paragraph in one walk.

    Read paragraph by paragraph, 250 nested paragraphs over 100,000 texts
    took minutes; in one walk, a fraction of a second.
    """
    depth, texts = 250, 100_000
    body = (
        "<w:p>" * depth + "<w:r>" + "<w:t>x</w:t>" * texts + "</w:r>" + "</w:p>" * depth
    )
    template = docx(body + runs("{{a}}"))

    filled = fill_docx(template, {"a": "1"}, limits=ArchiveLimits(max_ratio=10_000))

    body = etree.fromstring(read(filled))[0]
    assert "".join(body[-1].itertext()) == "1"
    assert len(body[0].findall(f".//{{{W}}}t")) == texts


def listed_only(count: int, *, stated: int | None = None, zip64: bool = False) -> bytes:
    """An archive whose central directory lists ``count`` empty files, and nothing else.

    Its end record states ``stated`` files (``count`` unless given); a
    ZIP64 one states them in its ZIP64 end record.
    """
    entries = b"".join(
        struct.pack(
            "<4s6H3I5H2I",
            b"PK\x01\x02",
            20,
            20,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            len(name),
            0,
            0,
            0,
            0,
            0,
            0,
        )
        + name
        for name in (f"{number:x}".encode() for number in range(count))
    )
    files = count if stated is None else stated
    ending = b""
    if zip64:
        ending = struct.pack(
            "<4sQ2H2I4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, files, files, len(entries), 0
        ) + struct.pack("<4sIQI", b"PK\x06\x07", 0, len(entries), 1)
        files = 0xFFFF
    end = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, files, files, len(entries), 0, 0)
    return entries + ending + end


@pytest.mark.parametrize(
    ("archive", "message"),
    [
        (lambda: listed_only(100_000, zip64=True), "holds more than 1,000 files"),
        (lambda: listed_only(30_000, stated=1), "list of files is larger than"),
    ],
)
def test_the_files_are_counted_before_zipfile_lists_them(
    archive: Callable[[], bytes], message: str
) -> None:
    """``zipfile`` reads every entry first: a long list is refused from the end record.

    A list that states one file but holds thousands is bounded by its size.
    """
    document = archive()
    tracemalloc.start()
    try:
        with pytest.raises(DocumentError, match=message):
            fill_docx(document, {})
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert peak < 1024 * 1024


def test_a_list_that_understates_its_files_is_counted_again() -> None:
    """A short list that states one file and holds 1,500 is counted once read."""
    with pytest.raises(DocumentError, match="holds more than 1,000 files"):
        fill_docx(listed_only(1500, stated=1), {})


@pytest.mark.parametrize(
    "ending",
    [
        b"PK\x05\x06\x00\x00",  # An end record cut short.
        b"PK\x06\x07"
        + bytes(16)
        + struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 1, 1, 0, 0, 0),
    ],
)
def test_an_archive_without_a_whole_end_record_is_no_document(ending: bytes) -> None:
    """No end record, or a ZIP64 locator pointing nowhere: ``zipfile`` refuses it."""
    with pytest.raises(DocumentError, match="is not a Word document"):
        fill_docx(b"%PDF-1.7 " + ending, {})


def zip_of(files: Mapping[str, bytes]) -> bytes:
    """A ZIP archive of ``files``."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


def replaced(document: bytes, name: str, data: bytes) -> bytes:
    """``document`` with the part ``name`` replaced by ``data``."""
    with zipfile.ZipFile(io.BytesIO(document)) as archive:
        files = {info.filename: archive.read(info) for info in archive.infolist()}
    return zip_of({**files, name: data})


# Listing the placeholders -------------------------------------------------------------


def test_placeholders_are_listed_as_fill_docx_reads_them() -> None:
    """Each name once, in the order written, across runs; the body first.

    The braces that make none are listed as ``PlaceholderError`` quotes
    them. The content types name the header before the body, as Word may.
    """
    template = docx(
        runs("{{ b }} {{cli", "ent.name}} {{ b }}")
        + runs("{{ client name }}")
        + "<w:tbl><w:tr><w:tc>"
        + runs("{{cell}}")
        + "</w:tc></w:tr></w:tbl>",
        header=runs("{{ref}} {{b}}"),
        footnotes="<w:footnote>" + runs("{{note}} }}") + "</w:footnote>",
    )
    types = read(template, "[Content_Types].xml").decode()
    body = f'<Override PartName="/word/document.xml" ContentType="{MAIN}"/>'
    header = types[types.index('<Override PartName="/word/header1.xml"') :]
    header = header[: header.index("/>") + 2]
    reordered = types.replace(body, "").replace(header, header + body)
    template = replaced(template, "[Content_Types].xml", reordered.encode())

    listed = placeholders(template)

    assert listed == Placeholders(
        names=("b", "client.name", "cell", "ref", "note"),
        malformed=("{{ client name }}", "{{note}} }}"),
    )
    with pytest.raises(PlaceholderError) as refused:
        fill_docx(template, {})
    assert refused.value.malformed == listed.malformed
    assert set(refused.value.missing) == set(listed.names)
    assert placeholders(docx(runs("No placeholder."))) == Placeholders(
        names=(), malformed=()
    )


RELATIONSHIPS: Final = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def relationships(*targets: tuple[str, str]) -> bytes:
    """A part of relationships, one per ``(type, target)``."""
    made = "".join(
        f'<Relationship Id="rId{number}" Type="{OFFICE}/{kind}" Target="{target}"'
        + (' TargetMode="External"/>' if target.startswith("https:") else "/>")
        for number, (kind, target) in enumerate(targets, 1)
    )
    return f'<Relationships xmlns="{RELATIONSHIPS}">{made}</Relationships>'.encode()


def alternate(choice: str, fallback: str) -> str:
    """A run of a text box kept twice: ``choice``'s paragraph, and ``fallback``'s."""
    return (
        "<w:r><mc:AlternateContent>"
        '<mc:Choice Requires="wps"><w:drawing><wps:wsp><wps:txbx><w:txbxContent>'
        + runs(choice)
        + "</w:txbxContent></wps:txbx></wps:wsp></w:drawing></mc:Choice>"
        "<mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>"
        + runs(fallback)
        + "</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>"
        "</mc:AlternateContent></w:r>"
    )


def test_placeholders_a_reader_may_never_show_are_reported() -> None:
    """Names in a part nothing relates, one branch, or an ignorable element.

    The body relates the header and footnotes, the package the body: the
    footer is filled, as Word's content types name it, but no reader
    shows it. A text box kept twice shows one copy: a name in only one is
    unseen, one in both is not. A run kept twice is read as the box is. A
    name is unseen once anywhere, though shown elsewhere (user report U10).
    """
    body = (
        "<w:p>"
        + alternate("{{box}}", "{{box}}")
        + alternate("{{choice}} {{both}}", "{{both}} {{fallback}}")
        + "</w:p><w:p><mc:AlternateContent>"
        '<mc:Choice Requires="w14"><w:r><w:t>{{run}}</w:t></w:r></mc:Choice>'
        "<mc:Fallback><w:r><w:t>{{run}} {{older}}</w:t></w:r></mc:Fallback>"
        "</mc:AlternateContent></w:p>"
        "<w14:customXmlConflict>"
        + runs("{{ignored}}")
        + "</w14:customXmlConflict>"
        + runs("{{plain}}")
    )
    template = docx(
        body,
        header=runs("{{ref}}"),
        footer=runs("{{ref}} {{footer}}"),
        footnotes="<w:footnote>" + runs("{{note}}") + "</w:footnote>",
        extra={
            "_rels/.rels": relationships(("officeDocument", "word/document.xml")),
            "word/_rels/document.xml.rels": relationships(
                ("header", "header1.xml"),
                ("footnotes", "/word/footnotes.xml"),
                ("styles", "styles.xml"),
                ("hyperlink", "https://example.com/footer1.xml"),
            ),
        },
    )

    listed = placeholders(template)

    assert listed.names == (
        "box", "choice", "both", "fallback", "run", "older", "ignored", "plain",
        "ref", "footer", "note",
    )  # fmt: skip
    assert listed.unseen == ("choice", "fallback", "older", "ignored", "ref", "footer")
    filled = fill_docx(template, dict.fromkeys(listed.names, "x"))
    assert paragraphs(filled, "word/footer1.xml") == ["x x"]


def test_without_the_packages_relationships_each_part_is_taken_as_shown() -> None:
    """Which parts a reader shows is not known: only branches are weighed.

    A package that names no main part is read the same way.
    """
    template = docx(runs("{{body}}"), footer=runs("{{footer}}"))
    unnamed = docx(
        runs("{{body}}"),
        footer=runs("{{footer}}"),
        extra={"_rels/.rels": relationships(("thumbnail", "docProps/a.jpeg"))},
    )

    assert placeholders(template).unseen == ()
    assert placeholders(unnamed).unseen == ()
    assert placeholders(docx("<w:p>" + alternate("{{a}}", "") + "</w:p>")).unseen == (
        "a",
    )


def test_branches_nested_deep_are_weighed_in_one_walk() -> None:
    """A box in a box: the inner branches are weighed as the outer ones.

    Each branch's names go to the one it sits in when it ends, so the walk
    stays linear however deep they nest.
    """
    inner = "<w:p>" + alternate("{{deep}}", "{{deep}} {{inner}}") + "</w:p>"
    outer = (
        "<w:p><w:r><mc:AlternateContent>"
        '<mc:Choice Requires="wps"><w:drawing><wps:wsp><wps:txbx><w:txbxContent>'
        + inner
        + "</w:txbxContent></wps:txbx></wps:wsp></w:drawing></mc:Choice>"
        "<mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>"
        + runs("{{deep}} {{inner}}")
        + "</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
    )

    assert placeholders(docx(outer)).unseen == ("inner",)


def test_a_choice_with_no_fallback_is_unseen() -> None:
    """A reader that does not know what a lone choice requires shows nothing.

    One branch, intersected with no other, was itself: 2.11 reported none
    of it (user report U10). Two choices and no fallback are unseen alike;
    a fallback, though empty, is a branch as before.
    """
    lone = (
        "<w:p><mc:AlternateContent>"
        '<mc:Choice Requires="w14"><w:r><w:t>{{lone}}</w:t></w:r></mc:Choice>'
        "</mc:AlternateContent></w:p>"
    )
    two = (
        "<w:p><mc:AlternateContent>"
        '<mc:Choice Requires="w14"><w:r><w:t>{{a}}</w:t></w:r></mc:Choice>'
        '<mc:Choice Requires="wps"><w:r><w:t>{{a}}</w:t></w:r></mc:Choice>'
        "</mc:AlternateContent></w:p>"
    )
    empty = (
        "<w:p><mc:AlternateContent>"
        '<mc:Choice Requires="w14"><w:r><w:t>{{b}}</w:t></w:r></mc:Choice>'
        "<mc:Fallback/></mc:AlternateContent></w:p>"
    )

    assert placeholders(docx(lone + runs("{{plain}}"))).unseen == ("lone",)
    assert placeholders(docx(two)).unseen == ("a",)
    assert placeholders(docx(empty)).unseen == ("b",)
    assert (
        placeholders(docx("<w:p>" + alternate("{{c}}", "{{c}}") + "</w:p>")).unseen
        == ()
    )


def test_an_ignorable_below_the_root_is_read_where_it_is_declared() -> None:
    """``mc:Ignorable`` on any element names namespaces for it and what it holds.

    2.11 read the part's root alone (user report U10). Outside the element
    that declares it, the namespace is read as the root says.
    """
    body = (
        '<w:sdt xmlns:x="urn:example:x" mc:Ignorable="x">'
        "<w:sdtContent><x:wrap>"
        + runs("{{hidden}}")
        + "</x:wrap></w:sdtContent></w:sdt>"
        '<x:wrap xmlns:x="urn:example:x">' + runs("{{shown}}") + "</x:wrap>"
        '<w:sdt xmlns:x="urn:example:x" mc:Ignorable="x"><w:sdtContent>'
        '<w:sdt mc:Ignorable="w14"><w:sdtContent><x:wrap>'
        + runs("{{outer}}")
        + "</x:wrap></w:sdtContent></w:sdt></w:sdtContent></w:sdt>"
        '<w:sdt mc:Ignorable="nothing"><w:sdtContent>'
        + runs("{{named}}")
        + "</w:sdtContent></w:sdt>"
    )

    assert placeholders(docx(body)).unseen == ("hidden", "outer")


STYLES: Final = (
    '<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="22"/></w:rPr>'
    "</w:rPrDefault></w:docDefaults>"
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"/>'
    '<w:style w:type="character" w:styleId="Secret"><w:rPr><w:vanish/></w:rPr>'
    "</w:style>"
    '<w:style w:type="character" w:styleId="Deeper"><w:basedOn w:val="Secret"/>'
    "</w:style>"
    '<w:style w:type="character" w:styleId="Shown"><w:basedOn w:val="Secret"/>'
    '<w:rPr><w:vanish w:val="false"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Web"><w:rPr><w:webHidden/></w:rPr>'
    "</w:style>"
    '<w:style w:type="character" w:styleId="Loop"><w:basedOn w:val="Loop"/>'
    "</w:style>"
    '<w:style w:type="character"><w:rPr><w:vanish/></w:rPr></w:style>'
)
"""Hiding styles: a character style, one based on it, one that turns it off,
a paragraph style hidden on the web, a style based on itself, one unnamed."""


def styled(text: str, props: str = "", paragraph: str = "") -> str:
    """A paragraph of one run of ``text``, with run and paragraph properties."""
    ppr = f'<w:pPr><w:pStyle w:val="{paragraph}"/></w:pPr>' if paragraph else ""
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f"<w:p>{ppr}<w:r>{rpr}<w:t>{text}</w:t></w:r></w:p>"


def test_text_hidden_by_its_formatting_is_unseen() -> None:
    """``w:vanish``, ``w:specVanish``, ``w:webHidden``: on the run, or by a style.

    2.11 read no formatting (user report U10). A run's own property decides
    what it sets; a style turns one on through its ``basedOn``; a
    paragraph's style hides its runs, as the document's defaults would.
    """
    body = (
        styled("{{vanish}}", "<w:vanish/>")
        + styled("{{spec}}", '<w:specVanish w:val="1"/>')
        + styled("{{web}}", '<w:webHidden w:val="on"/>')
        + styled("{{off}}", '<w:vanish w:val="0"/>')
        + styled("{{style}}", '<w:rStyle w:val="Secret"/>')
        + styled("{{based}}", '<w:rStyle w:val="Deeper"/>')
        + styled("{{undone}}", '<w:rStyle w:val="Shown"/>')
        + styled("{{direct}}", '<w:rStyle w:val="Secret"/><w:vanish w:val="off"/>')
        + styled("{{paragraph}}", paragraph="Web")
        + styled("{{loop}}", '<w:rStyle w:val="Loop"/>')
        + styled("{{unknown}}", '<w:rStyle w:val="Nothing"/>')
        + styled("{{plain}}", "<w:b/>")
    )

    listed = placeholders(docx(body, styles=STYLES))

    assert listed.unseen == ("vanish", "spec", "web", "style", "based", "paragraph")
    assert set(listed.names) - set(listed.unseen) == {
        "off", "undone", "direct", "loop", "unknown", "plain",
    }  # fmt: skip


def fld(kind: str) -> str:
    """A run holding a complex field's ``w:fldChar`` of ``kind``."""
    return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'


def test_a_placeholder_in_a_field_is_unseen() -> None:
    """In its code or its shown result, which a reader updating it replaces.

    Between ``begin`` and ``end`` (nested ones too, and across paragraphs),
    or in a ``w:fldSimple``; an ``end`` with none open is passed over, and
    a field never ended runs to the part's end (since 3.1, user report U14).
    """
    body = (
        "<w:p>"
        + fld("begin")
        + '<w:r><w:instrText xml:space="preserve"> DATE </w:instrText></w:r>'
        + fld("separate")
        + "<w:r><w:t>{{date}}</w:t></w:r>"
        + fld("end")
        + "<w:r><w:t>{{after}}</w:t></w:r>"
        + fld("end")
        + "<w:r><w:t>{{stray}}</w:t></w:r></w:p>"
        + '<w:p><w:fldSimple w:instr=" PAGE "><w:r><w:t>{{page}}</w:t></w:r>'
        + "</w:fldSimple><w:r><w:t>{{past}}</w:t></w:r></w:p>"
        + "<w:p>"
        + fld("begin")
        + fld("separate")
        + "<w:r><w:t>{{first}}</w:t></w:r></w:p><w:p>"
        + fld("begin")
        + fld("separate")
        + "<w:r><w:t>{{inner}}</w:t></w:r>"
        + fld("end")
        + "<w:r><w:t>{{spanned}}</w:t></w:r>"
        + fld("end")
        + "</w:p>"
        + runs("{{shown}}")
        + "<w:p>"
        + fld("begin")
        + "<w:r><w:t>{{code}}</w:t></w:r></w:p>"
        + runs("{{unended}}")
    )

    listed = placeholders(docx(body))

    assert set(listed.unseen) == {
        "date", "page", "first", "inner", "spanned", "code", "unended",
    }  # fmt: skip
    assert set(listed.names) - set(listed.unseen) == {"after", "stray", "past", "shown"}


def test_a_placeholder_is_unseen_where_its_value_is_written() -> None:
    """Its first run, where ``fill_docx`` writes the value (since 2.16, U10).

    2.12 named one with any run hidden: ``{{sp`` shown and ``lit}}``
    hidden shows its value, and was named all the same.
    """
    split = (
        "<w:p><w:r><w:t>{{sp</w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr>"
        "<w:t>lit}} and {{after}}</w:t></w:r><w:r><w:t> {{before}}</w:t></w:r></w:p>"
    )
    started = (
        "<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>{{na</w:t></w:r>"
        "<w:r><w:t>me}}</w:t></w:r></w:p>"
    )

    assert placeholders(docx(split)).unseen == ("after",)
    assert placeholders(docx(started)).unseen == ("name",)


def test_the_defaults_and_the_default_paragraph_style_hide_text() -> None:
    """The document's default run properties, or the default paragraph style."""
    defaults = (
        "<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr>"
        "</w:rPrDefault></w:docDefaults>"
    )
    normal = (
        '<w:style w:type="paragraph" w:default="true" w:styleId="Normal">'
        "<w:rPr><w:vanish/></w:rPr></w:style>"
        '<w:style w:type="paragraph" w:styleId="Body"/>'
    )

    assert placeholders(docx(styled("{{a}}"), styles=defaults)).unseen == ("a",)
    assert (
        placeholders(
            docx(styled("{{a}}", '<w:vanish w:val="false"/>'), styles=defaults)
        ).unseen
        == ()
    )
    assert placeholders(docx(styled("{{a}}"), styles=normal)).unseen == ("a",)
    assert (
        placeholders(docx(styled("{{a}}", paragraph="Body"), styles=normal)).unseen
        == ()
    )


def test_the_styles_are_the_part_the_body_relates() -> None:
    """A relationship names the styles, wherever they are; else Word's own place."""
    hidden = part("styles", '<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/>'
                  "</w:rPr></w:rPrDefault></w:docDefaults>").encode()  # fmt: skip
    package = relationships(("officeDocument", "word/document.xml"))
    elsewhere = docx(
        runs("{{a}}"),
        extra={
            "_rels/.rels": package,
            "word/_rels/document.xml.rels": relationships(
                ("styles", "/custom/looks.xml")
            ),
            "custom/looks.xml": hidden,
        },
    )
    unrelated = docx(
        runs("{{a}}"),
        extra={
            "_rels/.rels": package,
            "word/_rels/document.xml.rels": relationships(("styles", "looks.xml")),
            "word/styles.xml": hidden,
        },
    )

    assert placeholders(elsewhere).unseen == ("a",)
    # Since 2.16 Word's own place is read too: a reader may find them there.
    assert placeholders(unrelated).unseen == ("a",)
    assert placeholders(
        docx(runs("{{a}}"), extra={"word/styles.xml": hidden})
    ).unseen == ("a",)


HIDDEN_DEFAULTS: Final = (
    "<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr>"
    "</w:rPrDefault></w:docDefaults>"
)


def test_styles_any_reader_may_take_are_each_read() -> None:
    """Styles with effects, two relationships, two parts (since 2.16, U10).

    Word 2010 reads ``stylesWithEffects`` instead of the styles; 2.12 read
    the first relationship whose type ends ``/styles`` alone. Text any of
    them hides is unseen.
    """
    package = relationships(("officeDocument", "word/document.xml"))
    effects = docx(
        runs("{{a}}"),
        extra={
            "_rels/.rels": package,
            "word/_rels/document.xml.rels": relationships(
                ("styles", "styles.xml"), ("stylesWithEffects", "effects.xml")
            ),
            "word/effects.xml": part("styles", HIDDEN_DEFAULTS).encode(),
        },
    )
    twice = docx(
        runs("{{a}}"),
        extra={
            "_rels/.rels": package,
            "word/_rels/document.xml.rels": relationships(
                ("styles", "styles.xml"), ("styles", "other.xml")
            ),
            "word/other.xml": part("styles", HIDDEN_DEFAULTS).encode(),
        },
    )

    assert placeholders(effects).unseen == ("a",)
    assert placeholders(twice).unseen == ("a",)
    assert placeholders(docx(runs("{{a}}"))).unseen == ()


def test_the_styles_with_effects_are_read_though_nothing_relates_them() -> None:
    """``word/stylesWithEffects.xml``, where Word 2010 keeps them (since 2.16, U10).

    Read whatever the relationships say, as ``word/styles.xml`` is: its name
    has capitals, and the parts are found by their lower-case names.
    """
    effects = {"word/stylesWithEffects.xml": part("styles", HIDDEN_DEFAULTS).encode()}
    package = relationships(("officeDocument", "word/document.xml"))
    related = {
        "_rels/.rels": package,
        "word/_rels/document.xml.rels": relationships(("styles", "styles.xml")),
    }

    assert placeholders(docx(runs("{{a}}"), extra=effects)).unseen == ("a",)
    assert placeholders(docx(runs("{{a}}"), extra={**effects, **related})).unseen == (
        "a",
    )


def test_text_a_table_style_hides_is_unseen() -> None:
    """Its own run properties, or a conditional part's (``w:tblStylePr``).

    Since 2.16 (user report U10); a part's condition (the first row) is
    read as holding anywhere in the table.
    """
    styles = (
        '<w:style w:type="table" w:styleId="Quiet"><w:rPr><w:vanish/></w:rPr>'
        "</w:style>"
        '<w:style w:type="table" w:styleId="Banded"><w:tblStylePr w:type="firstRow">'
        "<w:rPr><w:vanish/></w:rPr></w:tblStylePr></w:style>"
        '<w:style w:type="table" w:styleId="Child"><w:basedOn w:val="Banded"/>'
        "</w:style>"
        '<w:style w:type="table" w:styleId="Plain"/>'
    )

    def table(style: str, text: str) -> str:
        return (
            f'<w:tbl><w:tblPr><w:tblStyle w:val="{style}"/></w:tblPr>'
            f"<w:tr><w:tc>{styled(text)}</w:tc></w:tr></w:tbl>"
        )

    body = (
        table("Quiet", "{{quiet}}")
        + table("Banded", "{{banded}}")
        + table("Child", "{{child}}")
        + table("Plain", "{{plain}}")
        + styled("{{outside}}")
        + table("Quiet", "{{shown}}").replace(
            "<w:r><w:t>", '<w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>'
        )
    )

    assert placeholders(docx(body, styles=styles)).unseen == (
        "quiet",
        "banded",
        "child",
    )


def test_the_styles_are_read_within_limits_of_their_own() -> None:
    """Past them, ``placeholders`` refuses; a document's parts count as ever."""
    big = "".join(
        f'<w:style w:type="character" w:styleId="s{each}"/>' for each in range(200)
    )
    template = docx(runs("{{a}}"), styles=big)

    with pytest.raises(DocumentError, match="elements, texts"):
        placeholders(template, limits=ArchiveLimits(max_nodes=300))
    assert fill_docx(template, {"a": "1"}, limits=ArchiveLimits(max_nodes=300))


def test_parts_are_read_in_a_stable_order_whatever_the_content_types_say() -> None:
    """The body, headers, footers, footnotes, endnotes; each kind by name.

    Word lists the notes before the headers; another writer lists anything
    anyhow. ``header2`` comes before ``header10``. The errors of
    ``fill_docx`` follow the same order.
    """
    parts = {
        "word/endnotes.xml": (
            "endnotes",
            "<w:endnote>" + runs("{{e}}") + "</w:endnote>",
        ),
        "word/footnotes.xml": (
            "footnotes",
            "<w:footnote>" + runs("{{f}} }}") + "</w:footnote>",
        ),
        "word/footer1.xml": ("ftr", runs("{{ft}}")),
        "word/header10.xml": ("hdr", runs("{{h10}}")),
        "word/header2.xml": ("hdr", runs("{{h2}} {{ x y }}")),
        "word/document.xml": (
            "document",
            "<w:body>" + runs("{{body}} {{ b c }}") + "</w:body>",
        ),
    }
    kinds = {"ftr": "footer", "hdr": "header", "document": "document.main"}
    overrides = "".join(
        f'<Override PartName="/{name}" '
        f'ContentType="{WORDML}.{kinds.get(root, root)}+xml"/>'
        for name, (root, _) in parts.items()
    )
    types = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        f"{overrides}</Types>"
    )
    template = zip_of(
        {
            "[Content_Types].xml": types.encode(),
            **{name: part(root, text).encode() for name, (root, text) in parts.items()},
        }
    )

    listed = placeholders(template)
    with pytest.raises(PlaceholderError) as refused:
        fill_docx(template, {})

    assert listed.names == ("body", "h2", "h10", "ft", "f", "e")
    assert listed.malformed == ("{{ b c }}", "{{ x y }}", "{{f}} }}")
    assert refused.value.malformed == listed.malformed


def test_placeholders_are_read_within_the_archives_limits() -> None:
    """What ``fill_docx`` refuses to read, ``placeholders`` refuses too."""
    template = docx(runs("{{a}}"), extra={"word/media/image1.png": PNG})

    with pytest.raises(DocumentError, match="more than 3 files"):
        placeholders(template, limits=ArchiveLimits(max_parts=3))
    with pytest.raises(DocumentError, match="not a Word document"):
        placeholders(b"not a zip")
    with pytest.raises(DocumentError, match="declares a DTD"):
        placeholders(
            replaced(
                template, "word/document.xml", b'<!DOCTYPE w [<!ENTITY a "b">]><w/>'
            )
        )


# The XML parsed, bounded in all (U7) --------------------------------------------------


def crafted(unit: str, size: int) -> bytes:
    """The report's kind of file: ``unit`` repeated to ``size`` bytes of body.

    A comment of random letters every 8 KiB keeps each part under the
    ratio ``OfficeCheck`` and ``ArchiveLimits`` allow: 2.7 took such files,
    whose XML lxml keeps at up to 90 times its bytes (a 340 KB file of 16
    MiB of ``<w:p/>`` took 546 MiB of memory in ``placeholders``).
    """
    noise = random.Random(0)  # noqa: S311 - noise to compress less, not a secret.
    pieces: list[str] = []
    written = 0
    block = unit * (8192 // len(unit))
    while written < size:
        letters = "".join(noise.choices(string.ascii_letters, k=180))
        pieces.append(f"{block}<!--{letters}-->")
        written += len(block) + 187
    return docx("".join(pieces))


def test_a_crafted_documents_xml_is_refused_before_it_is_parsed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Past the nodes its bytes may make: lxml is never called.

    16 MiB of empty paragraphs: 2.7 listed them, with 546 MiB of memory.
    """
    bomb = crafted("<w:p/>", 16 * 1024 * 1024)
    assert len(bomb) < 400_000
    parsed: list[str] = []
    real = docx_module._parse

    def parse(etree: Any, data: bytes, name: str) -> Any:  # noqa: ANN401 - lxml's.
        parsed.append(name)
        return real(etree, data, name)

    monkeypatch.setattr(docx_module, "_parse", parse)

    for call in (lambda: placeholders(bomb), lambda: fill_docx(bomb, {})):
        with pytest.raises(DocumentError, match=r"XML is larger than 12,582,912 bytes"):
            call()
    with pytest.raises(DocumentError, match=r"more than 1,000,000 elements, texts"):
        placeholders(bomb, limits=ArchiveLimits(max_xml_bytes=64 * 1024 * 1024))
    types, styles = "[Content_Types].xml", "word/styles.xml"
    assert parsed == [types, styles, types, types, styles]


@pytest.mark.parametrize(
    ("body", "nodes"),
    [
        ("<w:p/>" * 100, 2 * 100),
        ('<w:p w:a="" w:b="1"/>' * 100, 4 * 100),
        ("<!---->" * 100, 2 * 100),
        ("<w:p><w:r><w:t>x</w:t></w:r></w:p>" * 100, 12 * 100),
    ],
    ids=["paragraphs", "attributes", "comments", "runs"],
)
def test_the_nodes_are_counted_on_the_bytes_before_parsing(
    body: str, nodes: int
) -> None:
    """Each ``<`` twice, each ``=`` once: never fewer than lxml makes."""
    template = docx(body)
    taken = docx_module._nodes(read(template, "[Content_Types].xml")) + (
        docx_module._nodes(read(template))
    )
    document = etree.fromstring(read(template))
    made = sum(
        1 + len(node.attrib) + (node.text is not None) + (node.tail is not None)
        for node in document.iter()
    )

    assert nodes <= docx_module._nodes(read(template))
    assert made <= taken
    placeholders(template, limits=ArchiveLimits(max_nodes=taken))
    with pytest.raises(DocumentError, match="more than"):
        placeholders(template, limits=ArchiveLimits(max_nodes=taken - 1))


def test_the_bytes_are_counted_in_all_before_each_part_is_inflated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The body, then a header: each counted as stated, the header never inflated.

    The styles are read before the body, for the text they hide, within
    limits of their own (user report U10).
    """
    template = docx(runs("{{a}}" + "x" * 5_000), header=runs("x" * 5_000))
    sizes = {
        name: len(read(template, name))
        for name in ("[Content_Types].xml", "word/document.xml")
    }
    inflated: list[str] = []
    real = docx_module._inflated

    def inflate(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
        inflated.append(info.filename)
        return real(archive, info)

    monkeypatch.setattr(docx_module, "_inflated", inflate)
    limits = ArchiveLimits(max_xml_bytes=sum(sizes.values()) + 100)

    with pytest.raises(DocumentError, match="XML is larger than"):
        placeholders(template, limits=limits)
    assert inflated == ["[Content_Types].xml", "word/styles.xml", "word/document.xml"]


@pytest.mark.parametrize("brace", ["{{", "&#123;&#123;", "{&#123;"])
def test_placeholders_are_counted_before_they_are_read(brace: str) -> None:
    """Each ``{{`` of a paragraph's text, however the bytes wrote it."""
    text = (brace + "a}} ") * 1000
    template = docx(runs(text) + runs(text))
    nodes = docx_module._nodes(read(template, "[Content_Types].xml")) + (
        docx_module._nodes(read(template))
    )

    assert placeholders(
        template, limits=ArchiveLimits(max_nodes=nodes + 2000)
    ).names == ("a",)
    with pytest.raises(DocumentError, match="placeholders in all"):
        placeholders(template, limits=ArchiveLimits(max_nodes=nodes + 1999))
    with pytest.raises(DocumentError, match="placeholders in all"):
        fill_docx(template, {"a": "1"}, limits=ArchiveLimits(max_nodes=nodes + 1999))


def test_only_the_parts_read_are_inflated_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The others are checked a piece at a time, and inflated once, as written.

    2.7 held every part inflated, 256 MiB at most, for the whole call.
    ``placeholders`` reads the styles too, for the text they hide (user
    report U10).
    """
    template = docx(
        runs("{{a}}"),
        header=runs("h"),
        extra={"word/media/image1.png": PNG, "word/media/image2.png": PNG},
    )
    inflated: list[str] = []
    real = docx_module._inflated

    def inflate(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
        inflated.append(info.filename)
        return real(archive, info)

    monkeypatch.setattr(docx_module, "_inflated", inflate)
    read_parts = ["[Content_Types].xml", "word/document.xml", "word/header1.xml"]

    placeholders(template)
    assert inflated == [*read_parts[:1], "word/styles.xml", *read_parts[1:]]
    inflated.clear()
    filled = fill_docx(template, {"a": "1"})
    with zipfile.ZipFile(io.BytesIO(filled)) as archive:
        names = archive.namelist()

    assert inflated == [
        *read_parts,
        *(name for name in names if name != "word/document.xml"),
    ]
    assert read(filled, "word/media/image2.png") == PNG


def test_a_damaged_part_not_read_is_refused_by_placeholders_too() -> None:
    """Checked whole, a piece at a time, as ``fill_docx`` checks it."""
    template = docx(runs("{{a}}"), extra={"word/note.txt": b"original text"})
    stored = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(template)) as source,
        zipfile.ZipFile(stored, "w", zipfile.ZIP_STORED) as copy,
    ):
        for info in source.infolist():
            copy.writestr(info.filename, source.read(info))
    damaged = stored.getvalue().replace(b"original text", b"ORIGINAL text")

    for call in (lambda: placeholders(damaged), lambda: fill_docx(damaged, {"a": "1"})):
        with pytest.raises(DocumentError, match="archive is damaged"):
            call()


def test_a_part_inflated_a_piece_at_a_time_is_checked_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pieces of a few bytes: its checksum is still read at its end."""
    monkeypatch.setattr(docx_module, "CHUNK", 7)
    template = docx(runs("{{a}}"), extra={"word/note.txt": b"original text " * 50})
    bomb = stating(template, "word/note.txt", 10)

    assert placeholders(template).names == ("a",)
    with pytest.raises(DocumentError, match="archive is damaged"):
        placeholders(bomb)


def many(count: int, paragraphs: int) -> bytes:
    """A small template of ``count`` placeholders of one name, in ``paragraphs``.

    A comment of random letters every 1,000 placeholders keeps it under
    the ratio ``ArchiveLimits`` allows.
    """
    noise = random.Random(0)  # noqa: S311 - noise to compress less, not a secret.
    each = count // paragraphs
    every = max(1, 1000 // each)
    body = "".join(
        runs("{{a}}" * each)
        + (
            f"<!--{''.join(noise.choices(string.ascii_letters, k=120))}-->"
            if index % every == 0
            else ""
        )
        for index in range(paragraphs)
    )
    return docx(body)


ADDRESS: Final = "12 Rue X\nApt 4\n75011 Paris\nFrance"


@pytest.mark.timeout(60, method="signal")
@pytest.mark.parametrize("paragraphs", [480, 14_000])
def test_what_the_values_add_is_bounded_before_it_is_written(paragraphs: int) -> None:
    """A template sets how many times a value is written: it counts.

    480,000 placeholders of one name, 50 KB that ``OfficeCheck`` and
    ``placeholders`` take, filled with a four-line address: 2.8.0's first
    cut wrote 16 MB of text and 1.4 million elements, and took 1,075 MiB
    (637 MiB over 14,000 paragraphs).
    """
    template = many(480_000, paragraphs)
    assert len(template) < 600_000

    assert placeholders(template).names == ("a",)
    with pytest.raises(DocumentError, match="with its values"):
        fill_docx(template, {"a": ADDRESS})
    with pytest.raises(DocumentError, match=r"XML, with its values, is larger than"):
        fill_docx(template, {"a": "x" * 40})
    with pytest.raises(DocumentError, match="placeholders in all, with its values"):
        fill_docx(template, {"a": "a\nb\tc"})


def test_each_value_written_counts_its_bytes_and_breaks() -> None:
    """Its bytes in UTF-8; each line break or tab, a break, a text, and its space."""
    template = docx(runs("{{a}} {{a}}") + runs("{{b}}"))
    values = {"a": "عقد\nx", "b": "y\tz"}
    taken = ArchiveLimits(max_xml_bytes=10**9, max_nodes=10**9)
    nodes = docx_module._nodes(read(template, "[Content_Types].xml")) + (
        docx_module._nodes(read(template))
    )
    sizes = sum(
        len(read(template, name))
        for name in ("[Content_Types].xml", "word/document.xml")
    )
    written = 2 * len("عقد\nx".encode()) + len(b"y\tz")
    breaks = 3 * (2 + 1)

    def limits(extra_bytes: int, extra_nodes: int) -> ArchiveLimits:
        return ArchiveLimits(
            max_xml_bytes=sizes + extra_bytes, max_nodes=nodes + 3 + extra_nodes
        )

    assert fill_docx(template, values, limits=taken) == fill_docx(
        template, values, limits=limits(written, breaks)
    )
    with pytest.raises(DocumentError, match="with its values"):
        fill_docx(template, values, limits=limits(written - 1, breaks))
    with pytest.raises(DocumentError, match="with its values"):
        fill_docx(template, values, limits=limits(written, breaks - 1))
    placeholders(template, limits=limits(0, 0))


@pytest.mark.parametrize("unit", ["\tx", "\nx", "x\n"])
def test_a_value_of_many_lines_counts_what_each_line_writes(unit: str) -> None:
    """A break, a ``w:t`` after it, and that text's ``xml:space``: three nodes.

    One value of 499,000 lines took 375 MiB in the second cut of 2.8,
    which counted two nodes a line; at three, it is refused.
    """
    template = docx(runs("{{a}}"))

    with pytest.raises(DocumentError, match="placeholders in all, with its values"):
        fill_docx(template, {"a": unit * 499_000})
    filled = fill_docx(template, {"a": unit * 330_000})

    assert len(filled) > len(template)


def test_each_call_parses_in_a_thread_of_its_own() -> None:
    """The names lxml keeps for the caller's thread are left as they were.

    lxml keeps every name a thread parses, in a dictionary of the thread's.

    2.8.0's first cut parsed in the caller's thread: a pool's thread that
    read documents of 250,000 names each grew from 78 to 787 MiB over 80
    of them.
    """
    names = "".join(f"<w:e{index:x}/>" for index in range(20_000))
    before = etree.memory_debugger.dict_size()

    placeholders(docx(runs("{{a}}") + names))
    fill_docx(docx(runs("{{a}}") + names), {"a": "1"})

    assert etree.memory_debugger.dict_size() == before


def test_a_failure_in_the_calls_thread_is_raised_in_the_caller() -> None:
    """As it would be in the caller's own: its type, message, and cause."""
    with pytest.raises(PlaceholderError) as refused:
        fill_docx(docx(runs("{{a}}")), {})
    with pytest.raises(DocumentError, match="not a Word document"):
        placeholders(b"not a zip")

    assert refused.value.missing == ("a",)


def test_calls_from_threads_at_once_read_and_fill_their_own() -> None:
    """Each call's thread parses its own document: no tree crosses a thread.

    Sixteen callers at once, each its own names and values, from a pool
    as ``asyncio.to_thread`` calls them; a barrier starts them together.
    """
    callers = 16
    start = threading.Barrier(callers)

    def call(number: int) -> tuple[Placeholders, list[str]]:
        names = [f"n{number}_{index}" for index in range(50)]
        template = docx("".join(runs(f"{{{{{name}}}}}") for name in names))
        start.wait()
        found = placeholders(template)
        filled = fill_docx(template, dict.fromkeys(names, f"v{number}"))
        return found, paragraphs(filled)

    with concurrent.futures.ThreadPoolExecutor(callers) as pool:
        results = list(pool.map(call, range(callers)))

    for number, (found, written) in enumerate(results):
        assert found.names == tuple(f"n{number}_{index}" for index in range(50))
        assert written == [f"v{number}"] * 50


# Calls at once ------------------------------------------------------------------------


@pytest.mark.anyio
async def test_the_async_forms_read_and_refuse_as_the_sync_ones() -> None:
    """``afill_docx`` and ``aplaceholders`` give back, and raise, what they would."""
    template = docx(runs("{{ tenant }}") + runs("{{ rent"))

    found = await aplaceholders(template)
    filled = await afill_docx(template, {"tenant": "Salma"}, allow_malformed=True)

    assert found == placeholders(template)
    assert filled == fill_docx(template, {"tenant": "Salma"}, allow_malformed=True)
    isolated = await afill_docx(
        template, {"tenant": "سلمى"}, allow_malformed=True, isolate=True
    )
    assert isolated == fill_docx(
        template, {"tenant": "سلمى"}, allow_malformed=True, isolate=True
    )
    with pytest.raises(PlaceholderError) as refused:
        await afill_docx(template, {})
    with pytest.raises(DocumentError, match="more than 1 files"):
        await aplaceholders(template, limits=ArchiveLimits(max_parts=1))
    assert refused.value.missing == ("tenant",)


@pytest.fixture
def counted(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the documents read at once: the most, then how many in all."""
    real = docx_module._filled
    lock = threading.Lock()
    running = [0]
    seen = [0, 0]

    def reading(*args: Any, **kwargs: Any) -> dict[str, bytes]:  # noqa: ANN401
        with lock:
            running[0] += 1
            seen[0] = max(seen[0], running[0])
            seen[1] += 1
        try:
            time.sleep(0.02)
            return real(*args, **kwargs)
        finally:
            with lock:
                running[0] -= 1

    monkeypatch.setattr(docx_module, "_filled", reading)
    return seen


@pytest.mark.parametrize("at_once", [1, 2, 3])
def test_documents_read_at_once_are_bounded_on_every_loop(
    counted: list[int], at_once: int
) -> None:
    """Four threads, each its own event loop and three calls: ``at_once`` at most.

    The bound is the process's, which every loop of it shares.
    """
    names = [f"n{index}" for index in range(5)]
    template = docx("".join(runs(f"{{{{{name}}}}}") for name in names))
    start = threading.Barrier(4)

    async def calls() -> tuple[bytes, Placeholders, bytes]:
        return await asyncio.gather(
            afill_docx(template, dict.fromkeys(names, "v")),
            aplaceholders(template),
            afill_docx(template, dict.fromkeys(names, "w")),
        )

    def loop() -> tuple[bytes, Placeholders, bytes]:
        start.wait(10)
        return asyncio.run(calls())

    with (
        override_settings(DOCUMENTS={"DOCX_AT_ONCE": at_once}),
        concurrent.futures.ThreadPoolExecutor(4) as threads,
    ):
        results = list(threads.map(lambda _: loop(), range(4)))

    assert counted == [at_once, 12]
    for filled, found, other in results:
        assert paragraphs(filled) == ["v"] * 5
        assert found == Placeholders(names=tuple(names), malformed=())
        assert paragraphs(other) == ["w"] * 5


@pytest.mark.anyio
async def test_a_call_cancelled_while_it_waits_never_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It leaves the queue; one that runs keeps its place until it ends."""
    real = docx_module._filled
    began = threading.Event()
    release = threading.Event()
    read: list[None] = []

    def held(*args: Any, **kwargs: Any) -> dict[str, bytes]:  # noqa: ANN401
        read.append(None)
        began.set()
        release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(docx_module, "_filled", held)
    template = docx(runs("{{a}}"))
    with override_settings(DOCUMENTS={"DOCX_AT_ONCE": 1}):
        first = asyncio.create_task(aplaceholders(template))
        await asyncio.to_thread(began.wait, 10)
        waiting = asyncio.create_task(aplaceholders(template))
        await asyncio.sleep(0.05)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        release.set()
        assert (await first).names == ("a",)
        assert (await aplaceholders(template)).names == ("a",)

    assert len(read) == 2


@pytest.mark.parametrize("at_once", [0, 65])
def test_documents_at_once_is_bounded(at_once: int) -> None:
    """At least one, and at most 64."""
    with (
        pytest.raises(ImproperlyConfigured, match="DOCX_AT_ONCE"),
        override_settings(DOCUMENTS={"DOCX_AT_ONCE": at_once}),
    ):
        pass  # pragma: no cover - refused as it is entered.


# Values written as links (user report U20) ------------------------------------------

SPOT: Final = "https://spot.invalid/n1/"


def linked_runs(document: bytes) -> list[tuple[str | None, str]]:
    """Each run of the first paragraph: its link's field code, if any, and its text."""
    root = etree.fromstring(read(document))
    found = []
    for run in next(root.iter(f"{{{W}}}p")).iter(f"{{{W}}}r"):
        field = run.getparent()
        instruction = (
            field.get(f"{{{W}}}instr") if field.tag == f"{{{W}}}fldSimple" else None
        )
        text = "".join(
            {"t": node.text or "", "br": "\n", "tab": "\t"}[etree.QName(node).localname]
            for node in run
            if etree.QName(node).localname in {"t", "br", "tab"}
        )
        found.append((instruction, text))
    return found


def test_a_linked_value_is_the_shown_text_of_a_link_of_its_own() -> None:
    """The done-when test: the value alone, in a HYPERLINK field, between its text."""
    template = docx(runs("Signed: {{ first }} on the day."))
    filled = fill_docx(template, {"first": "Salma"}, linked={"first": f"{SPOT}a"})
    assert linked_runs(filled) == [
        (None, "Signed: "),
        (f' HYPERLINK "{SPOT}a" ', "Salma"),
        (None, " on the day."),
    ]
    assert paragraphs(filled) == ["Signed: Salma on the day."]


def test_each_run_of_a_link_keeps_its_placeholder_s_formatting() -> None:
    """The bold, right-to-left run is cut in three, each a copy of its properties."""
    template = docx(
        '<w:p><w:r><w:rPr><w:b/><w:rtl/></w:rPr><w:t xml:space="preserve">'
        "التوقيع: {{ second }} انتهى</w:t><w:tab/><w:t>بعد</w:t></w:r></w:p>"
    )
    filled = fill_docx(template, {"second": "سلمى"}, linked={"second": f"{SPOT}b"})
    root = etree.fromstring(read(filled))
    made = list(root.iter(f"{{{W}}}r"))
    assert len(made) == 3
    assert all(
        [etree.QName(each).localname for each in run.find(f"{{{W}}}rPr")]
        == ["b", "rtl"]
        for run in made
    )
    assert linked_runs(filled) == [
        (None, "التوقيع: "),
        (f' HYPERLINK "{SPOT}b" ', "سلمى"),
        (None, " انتهى\tبعد"),  # What followed in its run follows it still.
    ]


def test_what_follows_a_link_at_its_run_s_end_gets_a_run_of_its_own() -> None:
    """A tab after the value, in its run, follows the link in a new run."""
    template = docx(
        "<w:p><w:r><w:rPr><w:i/></w:rPr><w:t>{{ a }}</w:t><w:tab/><w:t>x</w:t>"
        "</w:r></w:p><w:p><w:r><w:t>and {{ a }}</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>{{ a }}</w:t><w:br/></w:r></w:p>"
    )
    filled = fill_docx(template, {"a": "A"}, linked={"a": f"{SPOT}a"})
    assert linked_runs(filled) == [
        (None, ""),
        (f' HYPERLINK "{SPOT}a" ', "A"),
        (None, "\tx"),
    ]
    root = etree.fromstring(read(filled))
    italic = [run.find(f"{{{W}}}rPr") is not None for run in root.iter(f"{{{W}}}r")]
    assert italic == [True, True, True] + [False] * 5
    assert paragraphs(filled) == ["A\tx", "and A", "A\n"]  # Each one linked.


def test_links_and_plain_values_share_a_paragraph() -> None:
    """Two linked values, one plain, a split placeholder: each where it was."""
    template = docx(
        runs("{{ a }} and {{ plain }}, then {{ b", " }} end", bold_first=False)
    )
    filled = fill_docx(
        template,
        {"a": "A", "plain": "P", "b": "B\nB2"},
        linked={"a": f"{SPOT}a", "b": f"{SPOT}b"},
    )
    assert linked_runs(filled) == [
        (None, ""),
        (f' HYPERLINK "{SPOT}a" ', "A"),
        (None, " and P, then "),
        (f' HYPERLINK "{SPOT}b" ', "B\nB2"),
        (None, " end"),
    ]
    assert paragraphs(filled) == ["A and P, then B\nB2 end"]


def test_a_linked_value_is_isolated_inside_its_link() -> None:
    """``isolate`` holds the value's direction within the link's text."""
    template = docx(runs("x {{ a }} y"))
    filled = fill_docx(template, {"a": "سلمى"}, linked={"a": f"{SPOT}a"}, isolate=True)
    assert linked_runs(filled)[1] == (f' HYPERLINK "{SPOT}a" ', "\u2068سلمى\u2069")


@pytest.mark.anyio
async def test_afill_docx_links_too() -> None:
    """The async form passes ``linked`` on."""
    filled = await afill_docx(
        docx(runs("{{ a }}")), {"a": "A"}, linked={"a": f"{SPOT}a"}
    )
    assert linked_runs(filled)[1] == (f' HYPERLINK "{SPOT}a" ', "A")


@pytest.mark.parametrize(
    "body",
    [
        (
            '<w:p><w:hyperlink w:anchor="x"><w:r><w:t>{{ a }}</w:t></w:r>'
            "</w:hyperlink></w:p>"
        ),
        (
            '<w:p><w:fldSimple w:instr=" REF x "><w:r><w:t>{{ a }}</w:t></w:r>'
            "</w:fldSimple></w:p>"
        ),
        (
            '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve"> REF x </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>{{ a }}</w:t></w:r></w:p>"
            '<w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        ),
        '<w:p><w:ins w:id="1" w:author="x"><w:r><w:t>{{ a }}</w:t></w:r></w:ins></w:p>',
    ],
    ids=["hyperlink", "simple-field", "field-over-paragraphs", "tracked-insert"],
)
def test_a_linked_placeholder_where_no_link_can_be_laid_is_refused(body: str) -> None:
    """In a link, a field's result (spanning paragraphs too), or a tracked change."""
    template = docx(body)
    with pytest.raises(DocumentError, match=r"\{\{ a \}\} is to be linked"):
        fill_docx(template, {"a": "A"}, linked={"a": f"{SPOT}a"})
    assert "A" in paragraphs(fill_docx(template, {"a": "A"}))[0]  # Plain: as before.


@pytest.mark.parametrize(
    ("linked", "message"),
    [
        ({"b": f"{SPOT}b"}, "not b"),
        ({"a": 'https://x.invalid/"'}, "without spaces, quotes"),
        ({"a": "https://x.invalid/ a"}, "without spaces, quotes"),
        ({"a": "https://x.invalid/\\"}, "without spaces, quotes"),
        ({"a": ""}, "without spaces, quotes"),
        ({"a": "x" * 2049}, "up to 2048"),
        ({"a": "https://x.invalid/\u00e9"}, "printable ASCII"),
    ],
)
def test_a_link_that_is_not_plain_is_refused(
    linked: dict[str, str], message: str
) -> None:
    """A link names a value given, and a URL a field's code holds as it is."""
    with pytest.raises(ValueError, match=message):
        fill_docx(docx(runs("{{ a }}")), {"a": "A"}, linked=linked)


def test_the_nodes_a_link_adds_are_bounded() -> None:
    """A template that repeats a linked placeholder is counted before it is written."""
    template = docx(runs("{{ a }}" * 200))
    limits = ArchiveLimits(max_nodes=1000)
    assert fill_docx(template, {"a": "A"}, limits=limits)
    with pytest.raises(DocumentError, match="more than 1,000"):
        fill_docx(template, {"a": "A"}, linked={"a": f"{SPOT}a"}, limits=limits)
