"""What an uploaded document holds, checked before it is kept (``documents`` extra).

A file's first bytes say which type it claims to be; only its whole
content says what it does when it is opened. ``PdfCheck`` and
``OfficeCheck`` open a PDF or an Office document (Word, Excel, PowerPoint)
and refuse what runs, fetches, or hides something when it is opened or
converted::

    from domainkit.http.uploads import DOCX, PDF, save_upload

    stored = await save_upload(file, types=(PDF, DOCX), max_size=10_000_000)

They are the ``inspect`` hooks of the types ``domainkit.http.uploads``
ships (``PDF``, ``DOCX``, ``XLSX``, ``PPTX``); ``save_upload`` runs
the hook in a process of its own, on the whole file, before it stores it. A
hook raises ``FileRefused`` (422 ``unsafe_file``, or ``unreadable_file``)
for a file it will not accept, and ``NotOfType`` for one that is not its
type after all (a spreadsheet where a Word document was asked for).

A PDF is read by pypdf in strict mode, and only as its cross-reference
table says: a file whose table names an object at an offset that holds
another, or that refers to an object the table does not declare, is
refused (``unreadable_file``) before pypdf would search the file for it.
So every reader that does not repair the file sees what the check saw.
Every object the table declares is read, every reference from the
trailer followed, and every ``N G obj`` written in the file (an earlier
revision, an object no table lists) parsed too. A PDF is refused when it
is encrypted, has more than ``max_pages`` pages, pages whose contents
decode to more than ``max_content`` bytes in all, a page whose
``/Contents`` is neither a stream nor an array of streams or whose
``/Resources`` is not a dictionary (since 2.16: readers draw such a page
each its own way, and ``overlay_pdf`` with pypdf 7 drops what it cannot
read), or holds JavaScript (in
an action, a name tree, a 3D annotation's ``/OnInstantiate``), an action
run on opening or on an event (``/OpenAction`` with an action, ``/AA``),
an action that launches, opens another file or sends data (``/Launch``,
``/GoToR``, ``/GoToE``, ``/Thread`` with a file, ``/SubmitForm``,
``/ImportData``), a link to anything but ``http``, ``https`` or
``mailto``, media from a URL, an embedded file, rich media, or an XFA
form. Names are compared decoded (``/J#61vaScript`` is ``/JavaScript``).

An Office document is refused when its ZIP holds more than ``max_parts``
parts, inflates past ``max_expansion`` times its own size (or
``max_size``) in all, or a part more than ``max_ratio`` times; when a
part is encrypted, compressed but by deflate, or named differently in
its header; when a part's name, or a relationship's target inside the
package, is not one Office writes (ASCII letters, digits and
``-._~!$&'()*+,;=@``, no empty segment, and no ``.`` or ``..`` segment
in a name; a target that is a fragment alone passes, and so do the items
of Office's trash, ``[trash]/0000.dat``), as readers resolve any other
each their own way; when its main part is macro-enabled (a ``.docm``
named ``.docx``) or not of the type asked; when it holds macros
(``vbaProject.bin``, Excel 4.0 macro sheets), OLE objects, ActiveX
controls, or a chunk imported from another document (``w:altChunk``,
whatever its relationship's type); when a relationship points outside
the package but for a hyperlink to ``http``, ``https`` or ``mailto`` (a
remote template, a linked image or object: CVE-2022-30190 opened one),
whatever its ``TargetMode`` says; when a Word field pulls content in or
runs a program (``INCLUDEPICTURE``, ``INCLUDETEXT``, ``INCLUDE``,
``IMPORT``, ``LINK``, ``DATABASE``, ``DDE``, ``DDEAUTO``), with or
without its tracked deletions (``w:delInstrText``), ended or not, its
name read in any case past white space, invisible marks, backslashes and
quotes, as Word and LibreOffice read it, or its instruction starts with
another field, which hides its name, or instruction text stands outside
a field's instruction (in its result, or in no field); when a mail merge
names its data source or a connection to one (``w:connectString``,
``w:query``, ``w:dataSource``); when an Excel workbook links to another
workbook, holds a data connection or a query table, or a formula
anywhere in a sheet calls a web service (``WEBSERVICE``, ``RTD``), a
picture from a URL (``IMAGE``) or DDE (``cmd|'...'!A0``); when its XML
writes an OLE object or a control (``w:object``, ``o:OLEObject``,
``w:control``), a picture names a hyperlink's relationship (``r:id``,
VML's ``o:relid``), or a VML picture or fill names a source of its own
(``src``, a picture's ``o:href``); when an SVG picture (a part SVG by
its name, its type or its bytes, gzip or not) loads anything but a
fragment of itself or a ``data:`` URL (an ``href``, CSS's ``url()`` or
``@import``), or holds a ``data:`` URL of an SVG that does; or when an
XML part declares a DTD or an entity, which the Open Packaging
Conventions forbid, or is in an encoding but UTF-8 and UTF-16. A part is
XML by its name or its content type, or by its first bytes whatever
names it, and is read whole; a DTD is refused in its bytes, before lxml
parses them, so nothing outside the file is ever opened. An embedded
workbook, document or presentation (a chart's data) is checked the same
way, one level deep, from a temporary file.

``save_upload`` runs the checks in a process of their own
(``run_checks``): the system holds it to an address space and CPU time,
and it is killed past its wall clock. It gets none of the application's
settings or environment; it is not a sandbox, and runs as the same user,
with the same files and network. pypdf cannot be bounded from inside
the process that runs it: its constructor decodes a chain of tables
before any check starts, and one of its calls can run a minute (ADR
0167). The checks keep bounds of their own as a second layer: a
deadline (``max_seconds``) looked at per object or part; a PDF's object
streams decode to ``max_decoded`` bytes in all, each stream to
``PDF_STREAM_LIMIT`` (``PDF_LIMITS``), and its pages' contents to
``max_content`` in all (a program that lays something over a page
decodes them whole: ADR 0175). A PDF is opened and decoded by the policy
``overlay_pdf`` decodes with (ADR 0176): ``bounded_reader`` counts the
cross-reference sections pypdf reads and its searches, and refuses a
rebuilt table, an object stream in another, and an object from a stream
not decoded; ``DecodeBudget`` decodes each stream once
``filters_refused`` let it (no predictor, no image's filter, a filter
pypdf runs in Python first and within its share), each no further than
what is left, the deadline read after it; the check reads at most
``PDF_NODES`` values, and refuses a PDF pypdf read only in part; a ZIP's
sizes are read from its directory before a byte is inflated. The checks
do not make a file harmless; they refuse what is known to be used
against readers and converters. Keep the virus scan (``UPLOAD_SCANNER``)
too.
"""

import asyncio
import base64
import codecs
import contextlib
import io
import itertools
import json
import logging
import math
import os
import pickle
import re
import shutil
import signal
import struct
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cache
from posixpath import dirname, join, normpath
from typing import IO, TYPE_CHECKING, Any, Final, Literal, Self
from urllib.parse import unquote_to_bytes, urlsplit

from domainkit.exceptions import DomainkitError, ImproperlyConfigured, ServiceBusy
from domainkit.i18n.lazy import LazyString, gettext_lazy, ngettext_lazy, pgettext_lazy
from domainkit.utils.text import IGNORABLE

if TYPE_CHECKING:
    from pypdf import PdfReader
    from pypdf.generic import IndirectObject

__all__ = [
    "DecodeBudget",
    "FileRefused",
    "NotOfType",
    "OfficeCheck",
    "PdfCheck",
    "Tally",
    "bounded_reader",
    "decoded_in_python",
    "filters_refused",
    "run_checks",
]

type Kind = Literal["docx", "xlsx", "pptx"]
"""The Office documents checked: Word, Excel, PowerPoint."""

UNSAFE: Final = "unsafe_file"
"""The code of a file that holds what is not accepted."""
UNREADABLE: Final = "unreadable_file"
"""The code of a file its type's reader cannot read."""
SCRIPTS: Final = "Files with scripts are not accepted."
MACROS: Final = "Files with macros are not accepted."
ACTIONS: Final = (
    "Files with actions that run by themselves, open other files, or send data "
    "are not accepted."
)
EMBEDDED: Final = "Files with embedded files or objects are not accepted."
EXTERNAL: Final = "Files that load content from elsewhere are not accepted."
FORMS: Final = "PDF files with XFA forms are not accepted."
DTD: Final = "Files with a document type declaration are not accepted."
ENCRYPTED: Final = "Files protected by a password are not accepted."
PAGES: Final = "The file has too many pages."
COMPLEX: Final = "The file is too large or too complex to check."
DAMAGED: Final = "The file could not be read."
LINK_SCHEMES: Final = frozenset({"http", "https", "mailto"})
"""What a link may open: web pages and mail, never a file or a program."""
CHUNK: Final = 64 * 1024
"""Bytes copied at a time."""

PDF_STREAM_LIMIT: Final = 16 * 1024 * 1024
"""What one stream a PDF check decodes may inflate to."""
PDF_LIMITS: Final = {
    "zlib_maximum_output_length": PDF_STREAM_LIMIT,
    "lzw_maximum_output_length": PDF_STREAM_LIMIT,
    "run_length_maximum_output_length": PDF_STREAM_LIMIT,
    "brotli_maximum_output_length": PDF_STREAM_LIMIT,
    "jbig2_maximum_output_length": PDF_STREAM_LIMIT,
    "array_based_stream_maximum_output_length": PDF_STREAM_LIMIT,
    "array_maximum_element_count": 50_000,
    "dictionary_maximum_element_count": 10_000,
}
"""pypdf's limits while a PDF is checked: each stream, not all of them."""
PDF_SKIPPED: Final = (
    "Previous trailer cannot be read",
    "XRef object at",
    "Circular xref chain",
    "Invalid/Truncated xref table",
    "Invalid parent xref",
    "Ignoring wrong pointing object",
    "Invalid stream (index",
    "Invalid object number",
    "CAUTION: startxref found",
    "Clamping XRef count",
    "Negative XRef count",
)
"""What pypdf logs when it reads a file only in part, or elsewhere than its tables
say, even in strict mode: the start of its messages."""
PDF_NODES: Final = 1_000_000
"""Objects, entries and items a PDF check reads at most."""
DEADLINE_EVERY: Final = 1024
"""Values read between two looks at the clock."""
PDF_SPACE: Final = rb"[ \t\r\n\f\x00]"
"""What a PDF counts as white space."""
PDF_OBJECT: Final = re.compile(
    rb"(?<![0-9])([0-9]{1,10})"
    + PDF_SPACE
    + rb"+([0-9]{1,5})"
    + PDF_SPACE
    + rb"+obj(?![A-Za-z])"
)
"""An object's header, as written: ``12 0 obj``."""
PDF_HEADER: Final = re.compile(
    PDF_SPACE
    + rb"*([0-9]{1,10})"
    + PDF_SPACE
    + rb"+([0-9]{1,5})"
    + PDF_SPACE
    + rb"+obj"
)
"""The header a table's offset points at, after any white space."""
PDF_BLANKS: Final = b" \t\r\n\f\x00"
"""The bytes a PDF counts as white space."""
PDF_REFUSED_NAMES: Final = {
    "/JavaScript": SCRIPTS,
    "/Launch": ACTIONS,
    "/GoToR": ACTIONS,
    "/GoToE": ACTIONS,
    "/SubmitForm": ACTIONS,
    "/ImportData": ACTIONS,
    "/RichMediaExecute": ACTIONS,
    "/EmbeddedFile": EMBEDDED,
    "/FileAttachment": EMBEDDED,
    "/RichMedia": EMBEDDED,
}
"""Names refused wherever they are a value: action types, file and media types."""
PDF_REFUSED_KEYS: Final = {
    "/JS": SCRIPTS,
    "/JavaScript": SCRIPTS,
    "/OnInstantiate": SCRIPTS,
    "/AA": ACTIONS,
    "/EmbeddedFiles": EMBEDDED,
    "/EF": EMBEDDED,
    "/XFA": FORMS,
}
"""Keys refused in any dictionary: scripts, actions on events, files, XFA."""

OOXML: Final = "application/vnd.openxmlformats-officedocument."
OFFICE_MAIN: Final = {
    "docx": f"{OOXML}wordprocessingml.document.main+xml",
    "xlsx": f"{OOXML}spreadsheetml.sheet.main+xml",
    "pptx": f"{OOXML}presentationml.presentation.main+xml",
}
"""The main part's content type of each document: not a template, nor macro-enabled."""
OFFICE_PACKAGES: Final[dict[str, Kind]] = {
    f"{OOXML}wordprocessingml.document": "docx",
    f"{OOXML}spreadsheetml.sheet": "xlsx",
    f"{OOXML}presentationml.presentation": "pptx",
}
"""Packages a document may embed (a chart's workbook), each checked as its type."""
OFFICE_REFUSED_TYPES: Final = (
    ("macroenabled", MACROS),
    ("vbaproject", MACROS),
    ("vbadata", MACROS),
    ("macrosheet", MACROS),
    ("keymapcustomizations", MACROS),
    ("activex", EMBEDDED),
    ("oleobject", EMBEDDED),
    ("spreadsheetml.externallink", EXTERNAL),
    ("spreadsheetml.connections", EXTERNAL),
    ("spreadsheetml.querytable", EXTERNAL),
)
"""Parts refused by what their content type holds, in lower case."""
OFFICE_REFUSED_RELATIONSHIPS: Final = {
    "vbaproject": MACROS,
    "vbaprojectsignature": MACROS,
    "wordvbadata": MACROS,
    "xlmacrosheet": MACROS,
    "xlintlmacrosheet": MACROS,
    "keymapcustomizations": MACROS,
    "oleobject": EMBEDDED,
    "control": EMBEDDED,
    "activexcontrolbinary": EMBEDDED,
    "afchunk": EMBEDDED,
    "externallinkpath": EXTERNAL,
    "connections": EXTERNAL,
    "querytable": EXTERNAL,
}
"""Relationships refused by the last segment of their type, in lower case."""
OFFICE_FIELDS: Final = {
    "DDE": ACTIONS,
    "DDEAUTO": ACTIONS,
    "INCLUDEPICTURE": EXTERNAL,
    "INCLUDETEXT": EXTERNAL,
    "INCLUDE": EXTERNAL,
    "IMPORT": EXTERNAL,
    "LINK": EXTERNAL,
    "DATABASE": EXTERNAL,
}
"""Word fields that run a program or pull content in when they are updated."""
RESULT: Final = "\x00"
"""Stands for a field's result, whose own fields are not its instruction, and
which holds no instruction text."""
FIELD_QUOTES: Final = "\"'\u201c\u201d\u201e\u201f\u2018\u2019\u201a\u201b\u00ab\u00bb"
"""Quotes a field's name may be written in: straight, curly, low, and guillemets."""
IGNORED: Final = re.compile(f"[{IGNORABLE}]")
FIELD_NAME: Final = re.compile(
    rf"([\s\\{FIELD_QUOTES}{IGNORABLE}]*)((?:[A-Za-z][{IGNORABLE}]*)+)"
)
r"""A field instruction's name, as Word and LibreOffice read it: the letters it
starts with once white space, invisible marks, backslashes (``\INCLUDETEXT``)
and quotes (``"INCLUDETEXT"``) are passed over, invisible marks between them
left out, whatever follows."""
FIELD_ARGUMENT: Final = re.compile(r'"((?:[^"\\]|\\.)*)"?|(\S+)')
"""A field's argument: quoted (to the closing quote, or the end), or a word."""
FIELD_SWITCH: Final = re.compile(r"\\[^\\\s]")
r"""A field's switch: a backslash and one character (``\o``, ``\*``)."""
HYPERLINK_SWITCHES: Final = frozenset({"l", "o", "t", "*"})
"""Switches of ``HYPERLINK`` that take an argument: an anchor, a tip, a frame, a
format."""
FORMULA_CALLS: Final = re.compile(r"\b(?:WEBSERVICE|RTD|IMAGE)\s*\(", re.IGNORECASE)
"""Excel functions that reach outside the workbook when the sheet calculates."""
FORMULA_QUOTED: Final = re.compile(r""""(?:[^"]|"")*"|'(?:[^']|'')*'""")
"""A formula's text literals and quoted sheet names (``'Q1|Q2'!B1``), each from
its first quote to its last (a quote inside is doubled), left out before it is
read for DDE."""
WORDML: Final = (
    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}",
    "{http://purl.oclc.org/ooxml/wordprocessingml/main}",
)
"""WordprocessingML's namespaces: transitional and strict."""
SHEETML: Final = (
    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}",
    "{http://purl.oclc.org/ooxml/spreadsheetml/main}",
)
"""SpreadsheetML's namespaces: transitional and strict."""
OBJECTS: Final = frozenset(
    {
        *(
            f"{namespace}{name}"
            for namespace in WORDML
            for name in ("object", "control", "altChunk")
        ),
        "{urn:schemas-microsoft-com:office:office}OLEObject",
    }
)
"""Elements of an OLE object, an ActiveX control, or a chunk imported from another
document (``w:altChunk``, whatever its relationship's type), refused wherever
they are."""
RELATIONSHIP_NAMESPACES: Final = (
    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}",
    "{http://purl.oclc.org/ooxml/officeDocument/relationships}",
)
"""Where an attribute that names a relationship (``r:id``) lives."""
OFFICE_NAMESPACE: Final = "{urn:schemas-microsoft-com:office:office}"
VML_NAMESPACE: Final = "{urn:schemas-microsoft-com:vml}"
RELID: Final = f"{OFFICE_NAMESPACE}relid"
"""``o:relid``: VML's own way to name a relationship (a picture's, a fill's)."""
VML_PICTURES: Final = frozenset(
    f"{VML_NAMESPACE}{name}" for name in ("imagedata", "fill", "stroke")
)
"""VML's elements that draw an image: a picture, a fill, a stroke."""
VML_SOURCES: Final = (f"{OFFICE_NAMESPACE}href", f"{OFFICE_NAMESPACE}althref")
"""Where a VML picture, fill or stroke names its image's URL, besides the ``src``
any VML element may name one in."""
INSTRUCTIONS: Final = frozenset({"instrText", "delInstrText"})
"""What holds a field's instruction: as written, and as a tracked deletion left it."""
HYPERLINK_ELEMENTS: Final = frozenset(
    {"hyperlink", "hlinkClick", "hlinkHover", "hlinkMouseOver"}
)
"""Elements that may name a hyperlink to outside the package."""
FORMULA_NAMESPACES: Final = (
    *SHEETML,
    "{http://schemas.microsoft.com/office/excel/2006/main}",
    "{http://schemas.openxmlformats.org/drawingml/2006/chart}",
)
"""Where a formula's element lives: SpreadsheetML, Excel 2010's, a chart's."""
FORMULA_ELEMENTS: Final = frozenset(
    {
        "f",
        "definedName",
        "formula",
        "formula1",
        "formula2",
        "calculatedColumnFormula",
        "totalsRowFormula",
    }
)
"""Elements that hold a formula."""
LINKS: Final = (
    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}link",
    "{http://purl.oclc.org/ooxml/officeDocument/relationships}link",
)
"""``r:link``: a picture or an object fetched from where a relationship points."""
RELATIONSHIPS: Final = (
    "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
)
PLAIN_SEGMENT: Final = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=@-]+")
"""A segment of a part's name, or of a target in the package, as Office writes
them: ASCII letters, digits, and what RFC 3986 lets a path's segment hold but
``%`` and ``:``. Readers resolve anything else each their own way."""
CONTENT_TYPES_PART: Final = "[content_types].xml"
"""The package's content types, in lower case: a ZIP item, not a part."""
TRASH: Final = re.compile(r"\[trash\]/[0-9a-f]{4}\.dat", re.IGNORECASE)
"""An item of a package's trash (``[trash]/0000.dat``), which Office 2007 and
later leave of a part discarded: no part, and no target can name one."""
CONTENT_TYPES: Final = "{http://schemas.openxmlformats.org/package/2006/content-types}"
RATIO_FLOOR: Final = 1024 * 1024
"""A part inflating to less than this is not held to ``max_ratio``."""
XML_DECLARED: Final = re.compile(r"""encoding\s*=\s*["']([^"']*)["']""")
"""The encoding an XML declaration names."""
MARKS: Final = {
    codecs.BOM_UTF8: "utf-8",
    codecs.BOM_UTF16_LE: "utf-16-le",
    codecs.BOM_UTF16_BE: "utf-16-be",
}
"""The byte order marks an XML part may start with, and their encodings."""
BINARY_PREFIX: Final = 64
"""The characters within which a part read as XML by its first bytes must stop,
no element begun, to be binary data, not a document."""
UNMARKED: Final = {"utf-16-le": "UTF-16LE", "utf-16-be": "UTF-16BE"}
"""lxml's names of the encodings ``_xml_encoding`` reads from a part's zero bytes."""
XML_MARKS: Final = (
    codecs.BOM_UTF8,
    codecs.BOM_UTF16_LE,
    codecs.BOM_UTF16_BE,
    codecs.BOM_UTF32_LE,
    codecs.BOM_UTF32_BE,
    b"\x4c\x6f\xa7\x94",
)
"""How XML may start, but for ``<``: a byte order mark, or EBCDIC's ``<?xm``."""
XML_BLANKS: Final = b" \t\r\n\x00"
"""What may come before an XML part's ``<``: white space, and the zero bytes of
UTF-16 and UTF-32."""
XML_EXTENSIONS: Final = frozenset({"xml", "rels", "vml"})
"""Parts XML by their name."""
XML_TYPES: Final = frozenset({"application/xml", "text/xml"})
"""Parts XML by their content type, besides those ending in ``+xml``."""
XML_ENCODINGS: Final = frozenset({"utf8", "utf16"})
"""What an XML part of a package may be in (ECMA-376 Part 2)."""
DECLARATIONS: Final = ("<!DOCTYPE", "<!ENTITY")
"""What declares a DTD or an entity: refused before lxml reads the part."""
XML_START: Final = re.compile(rb"[ \t\r\n\x00]*<")
"""How XML starts but for a byte order mark: ``<`` after any white space."""
GZIP: Final = b"\x1f\x8b"
"""How a gzip stream starts: an SVG's, compressed (``.svgz``)."""
GZIP_FLAGS: Final = {"extra": 0x04, "name": 0x08, "comment": 0x10, "crc": 0x02}
"""A gzip header's flags: what follows its first ten bytes (RFC 1952)."""
GZIP_RESERVED: Final = 0xE0
"""A gzip header's flags no stream sets."""
SVG_TYPE: Final = "image/svg"
"""How an SVG part's content type starts (``image/svg+xml``)."""
SVG_EXTENSIONS: Final = frozenset({"svg", "svgz"})
"""Parts that are SVG by their name."""
SVG_LINKS: Final = frozenset({"href", "src"})
"""Attributes an SVG element loads what they name from, whatever their namespace:
``href``, ``xlink:href`` (LibreOffice reads it by its prefix, whatever the
namespace), HTML's ``src`` in a ``foreignObject``."""
SVG_ANIMATIONS: Final = frozenset({"animate", "set"})
"""Elements that set another attribute's value as time goes, ``href`` too."""
SVG_ANIMATED: Final = ("from", "to", "by", "values")
"""The values an animation sets: ``values`` lists them, apart by semicolons."""
SVG_STYLESHEET: Final = "<?xml-stylesheet"
"""An XML stylesheet's instruction, which loads what it names."""
SVG_DEPTH: Final = 4
"""How deep an SVG in a ``data:`` URL of an SVG is checked; deeper is refused."""
CSS_COMMENT: Final = re.compile(r"/\*.*?(?:\*/|\Z)", re.DOTALL)
CSS_ESCAPE: Final = re.compile(
    r"\\(?:([0-9A-Fa-f]{1,6})(?:\r\n|[ \t\r\n\f])?|(\r\n|.))", re.DOTALL
)
"""A CSS escape: a code point in hexadecimal (``\\75``) and one white space, or a
character; a line's end escaped is left out."""
CSS_HINTS: Final = re.compile(
    r"url\(|src\(|image(?:-set)?\(|@import|\\|/\*", re.IGNORECASE
)
"""What CSS that may load holds: looked for before it is read (an escape or a
comment may hide the rest)."""
CSS_IMPORT: Final = re.compile(r"@import", re.IGNORECASE)
CSS_IMAGES: Final = re.compile(
    r"(?<![\w-])(?:-[A-Za-z]+-)?image(?:-set)?\(", re.IGNORECASE
)
"""CSS's ``image()`` and ``image-set()``, which take a URL as a string."""
CSS_URL: Final = re.compile(
    r"""(?<![\w-])(?:url|src)\(\s*(?:"([^"]*)"?|'([^']*)'?|([^)\s]*))""",
    re.IGNORECASE,
)
"""CSS's ``url()`` and ``src()``, and what they name: quoted, or not."""
BASE64_DATA: Final = re.compile(r"[A-Za-z0-9+/\s]*(?:=\s*){0,2}")
"""A ``data:`` URL's base64, white space anywhere, its padding at its end alone:
what every reader decodes alike (LibreOffice reads on past a ``=``)."""
BASE64_OTHERS: Final = re.compile(r"[^A-Za-z0-9+/=]")
"""What LibreOffice leaves out of base64 before it decodes it."""
MAIL_MERGE: Final = "mailMerge"
MAIL_MERGE_SOURCES: Final = frozenset(
    {"connectString", "query", "dataSource", "headerSource", "udl", "src"}
)
"""What names a mail merge's data source, or a connection to one, in
``w:mailMerge`` and its ``w:odso``."""


class FileRefused(DomainkitError):
    """The file is of its type, but holds what is not accepted.

    ``message`` is safe to show: text, in English, which the HTTP layer
    translates, or a lazy string (``gettext_lazy``, ``ngettext_lazy``,
    ``pgettext_lazy``), made text in the caller's language. ``code`` is
    the problem's: ``unsafe_file`` by default, or ``unreadable_file``.
    ``save_upload`` answers it 422.
    """

    message: str
    """Kept as given, and declared text, as ``DomainError.message`` is: a
    lazy one compares and formats as its text, and ``str()`` makes it text."""

    def __init__(self, message: str | LazyString, *, code: str = "unsafe_file") -> None:
        """Say why, and with which code."""
        super().__init__(message)
        self.message = message  # type: ignore[assignment]  # Kept lazy: see above.
        self.code = code


class NotOfType(DomainkitError):
    """The file is not of the type its first bytes suggested.

    ``save_upload`` tries the next type the route takes, and answers 415
    ``unsupported_file_type`` when none is left.
    """


@dataclass(slots=True)
class _Clock:
    """A check's deadline, and the values it may still read."""

    deadline: float
    values: int = 0
    """What a PDF check may still read; an Office check counts none."""

    def tick(self, values: int = 1) -> None:
        """Count ``values`` values (one by default); look at the clock now and then.

        Raises:
            FileRefused: The budget or the time ran out.
        """
        self.values -= values
        if self.values < 0:
            raise FileRefused(COMPLEX)
        if values > 1 or self.values % DEADLINE_EVERY == 0:
            self.check()

    def check(self) -> None:
        """Refuse a check past its deadline.

        Raises:
            FileRefused: It is.
        """
        if time.monotonic() > self.deadline:
            raise FileRefused(COMPLEX)


def _positive(owner: object, *names: str) -> None:
    """Refuse a bound of ``owner`` that is not a positive number.

    Raises:
        ValueError: One is not.
    """
    for name in names:
        value = getattr(owner, name)
        if not value > 0:
            raise ValueError(f"{name} is more than 0, not {value!r}.")


@dataclass(frozen=True, slots=True)
class PdfCheck:
    """Refuse a PDF that runs, sends, or hides something; or is too long.

    See the module for what is refused. ``max_pages`` bounds the pages,
    ``max_objects`` the objects its tables declare, ``max_decoded`` the
    bytes its object streams decode to in all, ``max_content`` the bytes
    its pages' contents decode to in all (New in 2.7), and ``max_seconds``
    the time the check takes.
    """

    max_pages: int = 1000
    max_objects: int = 200_000
    max_decoded: int = 64 * 1024 * 1024
    max_seconds: float = 10.0
    max_content: int = 64 * 1024 * 1024

    def __post_init__(self) -> None:
        """Refuse a bound that is not a positive number.

        Raises:
            ValueError: One is not.
        """
        _positive(
            self,
            "max_pages",
            "max_objects",
            "max_decoded",
            "max_seconds",
            "max_content",
        )

    def __call__(self, file: IO[bytes]) -> None:
        """Check the PDF ``file`` holds, read from its start.

        Raises:
            FileRefused: It holds what is not accepted, or cannot be read.
            ImproperlyConfigured: pypdf is not installed.
        """
        pypdf = _extra("pypdf")
        clock = _Clock(time.monotonic() + self.max_seconds, PDF_NODES)
        data = file.read()
        objects = DecodeBudget(
            pypdf,
            self.max_decoded,
            "The file's object streams decode",
            refuse=_too_complex,
            xref_entries=self.max_objects,
            after_each=clock.check,
        )
        tally = Tally(what="The file")
        objects.tallies.append(tally)
        with pypdf.apply_configuration(**PDF_LIMITS), _Skipped() as skipped:
            try:
                with objects.limited(objects.xref_entries * XREF_ENTRY_BYTES):
                    reader = bounded_reader(pypdf)(
                        data,
                        tally=tally,
                        strict=True,
                        xref_stream_maximum_entries=objects.xref_entries,
                    )
                objects.refuse_tallied()
                skipped.check()
                if reader.is_encrypted:
                    raise FileRefused(ENCRYPTED)
                _Pdf(self, reader, data, clock, objects).check()
                objects.refuse_tallied()
                skipped.check()
            except FileRefused:
                raise
            except Exception as exc:  # pypdf raises anything on a malformed file.
                objects.refuse_tallied()  # What stopped pypdf, if it was.
                limit = pypdf.errors.LimitReachedError
                if isinstance(exc, limit) or isinstance(exc.__cause__, limit):
                    raise FileRefused(COMPLEX) from exc  # Past a bound it is read in.
                short = isinstance(exc, MemoryError) or "allocate" in str(exc)
                raise FileRefused(
                    TOO_MUCH if short else DAMAGED, code=UNREADABLE
                ) from exc


def _too_complex(reason: str) -> FileRefused:
    """The refusal of a PDF the decoding policy stops, whatever ``reason`` says.

    The reason is the policy's own, in English; the person is told the
    file is too large or too complex to check, in their language.
    """
    return FileRefused(COMPLEX)


class _Heard:
    """pypdf's warnings let through while a PDF is checked, however logging is set.

    A check reads what pypdf skipped from its warnings, which a logger set
    above ``WARNING``, a disabled one, or ``logging.disable`` would drop.
    The first check to start saves how pypdf's loggers and
    ``logging.disable`` are set and lets ``WARNING`` through; the last to
    end puts them back. Meanwhile, in this process, ``logging.disable``
    lets every logger's warnings through, as it does in a check's process
    of its own, where nothing else runs.
    """

    def __init__(self) -> None:
        """Nothing saved yet."""
        self.lock = threading.Lock()
        self.checks = 0
        self.disabled = logging.NOTSET
        self.saved: list[tuple[logging.Logger, int, bool, bool]] = []

    def __enter__(self) -> None:
        """Let pypdf's warnings through, if no other check does already."""
        with self.lock:
            self.checks += 1
            if self.checks > 1:
                return
            top = logging.getLogger("pypdf")
            loggers = [
                top,
                *(
                    each
                    for name, each in list(logging.Logger.manager.loggerDict.items())
                    if name.startswith("pypdf.") and isinstance(each, logging.Logger)
                ),
            ]
            self.saved = [
                (each, each.level, each.disabled, each.propagate) for each in loggers
            ]
            self.disabled = logging.Logger.manager.disable
            for each in loggers:  # Below "pypdf", each passes its records up.
                level = each.getEffectiveLevel() if each is top else each.level
                if level > logging.WARNING:
                    each.setLevel(logging.WARNING)
                each.disabled = False
                each.propagate = True if each is not top else each.propagate
            if self.disabled >= logging.WARNING:
                logging.disable(logging.INFO)

    def __exit__(self, *exc: object) -> None:
        """Put logging back as it was, once the last check has ended."""
        with self.lock:
            self.checks -= 1
            if self.checks:
                return
            for each, level, disabled, propagate in self.saved:
                each.setLevel(level)
                each.disabled = disabled
                each.propagate = propagate
            if self.disabled >= logging.WARNING:
                logging.disable(self.disabled)


_heard = _Heard()


class _Skipped(logging.Handler):
    """What pypdf says it skipped or repaired, in this thread, while a check runs.

    Even in strict mode pypdf passes over an earlier table it cannot read
    (out of memory, a loop), or finds an object elsewhere than its table
    says, and only logs it: what it skipped, the check never read. Its
    warnings are heard however logging is set (``_Heard``).
    """

    def __init__(self) -> None:
        """Note nothing yet; only this thread's records."""
        super().__init__(logging.WARNING)
        self.thread = threading.get_ident()
        self.said: list[str] = []
        self.logger = logging.getLogger("pypdf")

    def emit(self, record: logging.LogRecord) -> None:
        """Keep what this thread's pypdf said."""
        if record.thread == self.thread:
            self.said.append(record.getMessage())

    def __enter__(self) -> Self:
        """Listen to pypdf until the block ends."""
        _heard.__enter__()
        self.logger.addHandler(self)
        return self

    def __exit__(self, *exc: object) -> None:
        """Stop listening."""
        self.logger.removeHandler(self)
        _heard.__exit__()

    def check(self) -> None:
        """Refuse a file pypdf read only in part.

        Raises:
            FileRefused: pypdf skipped or repaired something
                (``unreadable_file``): out of memory, or damaged.
        """
        for said in self.said:
            if said.startswith(PDF_SKIPPED):
                short = "allocate" in said
                raise FileRefused(TOO_MUCH if short else DAMAGED, code=UNREADABLE)


@dataclass(frozen=True, slots=True)
class OfficeCheck:
    """Refuse an Office document with macros, objects, or outside links.

    ``kind`` is the document taken: ``docx``, ``xlsx`` or ``pptx``. A ZIP
    holds at most ``max_parts`` parts and inflates to ``max_expansion``
    times its own size in all, and never past ``max_size`` bytes; no part
    above 1 MiB inflates more than ``max_ratio`` times. ``max_seconds``
    bounds the time the check takes. See the module for what is refused.
    """

    kind: Kind
    max_parts: int = 2000
    max_size: int = 200 * 1024 * 1024
    max_ratio: int = 200
    max_expansion: int = 50
    max_seconds: float = 10.0

    def __post_init__(self) -> None:
        """Refuse a kind not known, or a bound that is not a positive number.

        Raises:
            ValueError: One of them is.
        """
        if self.kind not in OFFICE_MAIN:
            raise ValueError(f"An Office check takes {sorted(OFFICE_MAIN)}.")
        _positive(
            self, "max_parts", "max_size", "max_ratio", "max_expansion", "max_seconds"
        )

    def __call__(self, file: IO[bytes]) -> None:
        """Check the Office document ``file`` holds, read from its start.

        Raises:
            FileRefused: It holds what is not accepted, or cannot be read.
            NotOfType: It is no Office document, or not of ``kind``.
            ImproperlyConfigured: lxml is not installed.
        """
        etree = _extra("lxml.etree")
        size = file.seek(0, io.SEEK_END)
        file.seek(0)
        budget = _Budget(
            self.max_parts,
            min(self.max_size, self.max_expansion * max(size, 1)),
            _Clock(time.monotonic() + self.max_seconds),
        )
        _Package(self, etree, budget).check(file, self.kind, nested=False)


def _extra(module: str) -> Any:  # noqa: ANN401 - pypdf, or lxml's etree.
    """The module ``module``: pypdf (the ``uploads`` extra), or lxml (``documents``).

    Raises:
        ImproperlyConfigured: It is not installed.
    """
    import importlib

    package = module.partition(".")[0]
    try:
        return importlib.import_module(module)
    except ImportError:
        if package == "pypdf":
            raise ImproperlyConfigured(
                "Checking PDF uploads needs pypdf: install the uploads extra, "
                'pip install "domainkit[uploads]" (since 3.0), or take '
                "UNCHECKED_PDF, which reads the first bytes only."
            ) from None
        raise ImproperlyConfigured(
            f"Checking Office uploads needs {package}: "
            'install the documents extra, pip install "domainkit[documents]".'
        ) from None


def _check_link(target: str) -> None:
    """Refuse a link to anything but a web page or a mail address.

    Raises:
        FileRefused: It names a file, a share, or a program's scheme.
    """
    scheme = urlsplit(target.strip()).scheme.lower()
    if scheme not in LINK_SCHEMES:
        raise FileRefused(EXTERNAL)


# Decoding a PDF: one policy for the checks and for domainkit.documents --------------


DECODED: Final = (
    "zlib_maximum_output_length",
    "lzw_maximum_output_length",
    "run_length_maximum_output_length",
    "brotli_maximum_output_length",
    "jbig2_maximum_output_length",
)
"""pypdf's limits on what one stream decodes to, by filter (``pypdf.Configuration``)."""
FILTERS: Final[Mapping[str, str]] = {
    "/FlateDecode": "/FlateDecode",
    "/Fl": "/FlateDecode",
    "/BrotliDecode": "/BrotliDecode",
    "/LZWDecode": "/LZWDecode",
    "/LZW": "/LZWDecode",
    "/RunLengthDecode": "/RunLengthDecode",
    "/RL": "/RunLengthDecode",
    "/ASCIIHexDecode": "/ASCIIHexDecode",
    "/AHx": "/ASCIIHexDecode",
    "/ASCII85Decode": "/ASCII85Decode",
    "/A85": "/ASCII85Decode",
}
"""The filters a page's content and a PDF's objects are decoded with, by each
name pypdf reads; an image's (DCT, JPX, CCITT, JBIG2) or ``/Crypt`` is refused."""
IN_PYTHON: Final = frozenset(
    {"/LZWDecode", "/RunLengthDecode", "/ASCIIHexDecode", "/ASCII85Decode"}
)
"""Filters pypdf decodes in Python: per MiB read, ASCII85's ``z`` costs it 94 MiB
of memory, ASCII85 0.15 s, run-length up to 0.3 s, LZW 0.6 s, and 11 s of
nothing but clear codes."""
IN_PYTHON_SHARE: Final = 32
"""The streams a call decodes in Python store ``max_decoded`` / 32 bytes in all:
at the default, 1 MiB: about 1 s and 100 MiB at worst, LZW's share included."""
LZW_SHARE: Final = 512
"""The streams a call decodes with LZW store ``max_decoded`` / 512 bytes in all,
counted in ``IN_PYTHON_SHARE`` too: at the default, 64 KiB, 0.7 s of clear codes."""
XREF_ENTRIES: Final = 65_536
"""Entries a PDF's cross-reference streams list in all, at least: pypdf takes
up to about 200 bytes and 13 µs for each. One for each 512 bytes of ``max_decoded``
where that is more."""
XREF_ENTRY_BYTES: Final = 8
"""Bytes a cross-reference stream decodes to for each entry it may list: an
entry of a file under 4 GB (``/W [1 4 2]``) and its predictor's byte."""
XREF_SECTIONS: Final = 32
"""Cross-reference sections a PDF may chain by ``/Prev`` and ``/XRefStm``: one
for the file and one for each save added to it (two, in a hybrid file: a form
filled or signed in Acrobat). pypdf follows any number, and runs a stream's
predictor in Python: 32 of 512 KiB took 3.8 s at worst."""
SEARCHES: Final = 32
"""Searches of the whole file pypdf may make for an object its table lacks or
misplaces: each copies the file and reads it, 20 ms for 5 MB."""


class DecodeBudget:
    """What a call may still decode, and pypdf's limits within it: one per call.

    ``limited`` lowers pypdf's limits for the call; ``spend`` decodes a
    stream, once ``check`` let it, counting what it decodes to against
    ``max_decoded``, and what the streams decoded in Python store against
    ``max_decoded / IN_PYTHON_SHARE``, both in all.
    """

    def __init__(
        self,
        pypdf: Any,  # noqa: ANN401 - the module.
        max_decoded: int,
        what: str,
        *,
        refuse: Callable[[str], Exception],
        xref_entries: int = XREF_ENTRIES,
        after_each: Callable[[], None] | None = None,
    ) -> None:
        """Allow ``max_decoded`` bytes; ``what`` names the PDFs and a verb, to refuse.

        ``refuse`` makes the error a refusal raises, from its reason:
        ``DocumentError`` for ``overlay_pdf``, ``FileRefused`` for
        ``PdfCheck``. The cross-reference streams list ``xref_entries``
        entries at least, one for each 512 bytes of ``max_decoded`` where
        that is more. ``after_each`` runs once each stream is decoded: a
        check's clock, as pypdf looks at none.

        Raises:
            ValueError: ``max_decoded`` is not more than 0.
        """
        if not max_decoded > 0:
            raise ValueError(f"max_decoded is more than 0, not {max_decoded!r}.")
        self.pypdf = pypdf
        self.max_decoded = max_decoded
        self.left = max_decoded
        self.what = what
        self.refuse = refuse
        self.after_each = after_each
        self.xref_entries = max(xref_entries, max_decoded // 512)
        self.in_python = max_decoded // IN_PYTHON_SHARE
        """What the streams decoded in Python may still store."""
        self.lzw = max_decoded // LZW_SHARE
        """What the streams decoded with LZW may still store."""
        self.tallies: list[Tally] = []
        """What the readers of the call read, each."""

    @contextmanager
    def limited(self, most: int | None = None) -> Iterator[None]:
        """Lower pypdf's limits in this context only: no stream decodes past ``most``.

        ``most`` is ``max_decoded`` unless given. A limit pypdf already holds
        lower stays; one it does not hold (0) becomes ``most``.
        """
        most = self.max_decoded if most is None else most
        held = self.pypdf.get_configuration()
        lowered = {}
        for name in DECODED:
            limit = getattr(held, name)
            lowered[name] = most if limit <= 0 else min(limit, most)
        with self.pypdf.apply_configuration(**lowered):
            yield

    def spend(self, stream: Any) -> None:  # noqa: ANN401 - pypdf's types.
        """Decode ``stream``, which pypdf then keeps, out of what is left.

        Its filters are checked first (``check``). It decodes no further
        than what is left (a byte at least): one that would go further
        stops there, and is refused, as one pypdf cannot decode is.

        Raises:
            Exception: Made by ``refuse``: its filters are refused, it
                cannot be decoded, or what is decoded passes ``max_decoded``.
        """
        self.check(stream)
        try:
            with self.limited(max(self.left, 1)):
                self.left -= len(stream.get_data())
        except self.pypdf.errors.LimitReachedError:
            self.left = -1
        except Exception as exc:  # noqa: BLE001 - pypdf raises many kinds on a bad stream.
            raise self.refuse(
                f"A stream cannot be decoded ({type(exc).__name__})."
            ) from None
        if self.left < 0:
            raise self.refuse(
                f"{self.what} to more than {self.max_decoded:,} bytes "
                "(max_decoded), or past pypdf's limit on a stream."
            )
        if self.after_each is not None:
            self.after_each()

    def count(self, decoded: int) -> None:
        """Count ``decoded`` bytes again: a stream ``spend`` decoded, drawn once more.

        Raises:
            Exception: Made by ``refuse``: what is decoded passes ``max_decoded``.
        """
        self.left -= decoded
        if self.left < 0:
            raise self.refuse(
                f"{self.what} to more than {self.max_decoded:,} bytes "
                "(max_decoded), or past pypdf's limit on a stream."
            )

    def check(self, stream: Any) -> None:  # noqa: ANN401 - pypdf's types.
        """Refuse ``stream`` before it is decoded: its filters, or what is left.

        Its filters must pass ``filters_refused``, and what the streams
        decoded in Python store must stay within ``max_decoded`` /
        ``IN_PYTHON_SHARE`` in all, and with LZW within ``max_decoded`` /
        ``LZW_SHARE``, this one counted.

        Raises:
            Exception: Made by ``refuse``: the stream would be decoded otherwise.
        """
        refused = filters_refused(stream)
        if refused is not None:
            raise self.refuse(refused)
        kind, stored = decoded_in_python(stream)
        self.in_python -= stored
        if kind == "/LZWDecode":
            self.lzw -= stored
        if self.lzw < 0:
            raise self.refuse(
                "The streams pypdf decodes with LZW store more than "
                f"{self.max_decoded // LZW_SHARE:,} bytes in all "
                f"(max_decoded / {LZW_SHARE})."
            )
        if self.in_python < 0:
            raise self.refuse(
                "The streams pypdf decodes in Python (LZW, run-length, ASCIIHex, "
                f"ASCII85) store more than {self.max_decoded // IN_PYTHON_SHARE:,} "
                f"bytes in all (max_decoded / {IN_PYTHON_SHARE})."
            )

    def spend_objects(self, reader: Any) -> None:  # noqa: ANN401 - pypdf's types.
        """Decode the object streams of ``reader``, every one, out of what is left.

        Every one: which a call will use is known only as pypdf resolves
        its objects, and cloning the document resolves nearly all. An entry
        whose object stream is no stream decodes nothing. ``reader`` is a
        ``bounded_reader``'s: it decodes no object stream but these.

        Raises:
            Exception: Made by ``refuse``: an object stream is refused, is
                held in another, cannot be decoded, or what is decoded passes
                ``max_decoded``.
        """
        held = reader.xref_objStm
        numbers = {stream for stream, _ in held.values()}
        if numbers & held.keys():
            raise self.refuse(
                "An object stream is held in another object stream, which PDF "
                "does not allow: pypdf would decode the other unchecked."
            )
        for number in sorted(numbers):
            stream = reader.get_object(number)
            if hasattr(stream, "get_data"):
                self.spend(stream)
                reader.tally.decoded.add(number)

    def refuse_tallied(self) -> None:
        """Refuse what a reader of the call read past its bounds, though pypdf went on.

        Raises:
            Exception: Made by ``refuse``: a tally refuses its file.
        """
        for tally in self.tallies:
            if refusal := tally.refusal():
                raise self.refuse(refusal)

    def spend_contents(self, page: Any) -> None:  # noqa: ANN401 - pypdf's types.
        """Decode the content of ``page``, each of its streams, out of what is left.

        Raises:
            Exception: Made by ``refuse``: what is decoded passes ``max_decoded``.
        """
        contents = page.get("/Contents")
        contents = None if contents is None else contents.get_object()
        streams = contents if isinstance(contents, list) else [contents]
        for each in streams:
            stream = None if each is None else each.get_object()
            if hasattr(stream, "get_data"):
                self.spend(stream)


def filters_refused(stream: Any) -> str | None:  # noqa: ANN401 - pypdf's types.
    """Why ``stream`` is not decoded, read from its filters before it is, or None.

    pypdf bounds what deflate, LZW, run-length, and Brotli decode to; not
    what ASCII85 or ASCIIHex do, and it runs four filters in Python
    (``IN_PYTHON``). So a stream is decoded only with filters of
    ``FILTERS``; one of ``IN_PYTHON`` at most, first, reading the stream
    as stored, never what another inflated; and no predictor, which is
    for images and cross-reference streams.
    """
    named = _filters(stream)
    for position, name in enumerate(named):
        kind = FILTERS.get(name) if isinstance(name, str) else None
        if kind is None:
            return (
                f"A stream is decoded with {name}: a page's content and a "
                "PDF's objects are decoded with FlateDecode, LZWDecode, "
                "RunLengthDecode, ASCIIHexDecode, ASCII85Decode, or "
                "BrotliDecode only."
            )
        if kind in IN_PYTHON and position > 0:
            return (
                f"A stream is decoded with {kind} after {named[0]}: "
                f"{kind} decodes a stream as it is stored, first, or not at all."
            )
    parameters = stream.get("/DecodeParms")
    parameters = None if parameters is None else parameters.get_object()
    for each in parameters if isinstance(parameters, list) else [parameters]:
        given = None if each is None else each.get_object()
        if isinstance(given, dict) and given.get("/Predictor", 1) != 1:
            return (
                "A stream is decoded with a predictor, which is for images and "
                "cross-reference streams: pypdf runs it in Python."
            )
    return None


def decoded_in_python(stream: Any) -> tuple[str | None, int]:  # noqa: ANN401 - pypdf's types.
    """The filter of ``IN_PYTHON`` decoding ``stream`` first, and the bytes it stores.

    ``(None, 0)`` where pypdf decodes it in C, or not at all. For a stream
    ``filters_refused`` lets through.
    """
    named = _filters(stream)
    kind = FILTERS[named[0]] if named else None
    if kind in IN_PYTHON:
        return kind, len(stream._data)  # As stored: what the first filter reads.
    return None, 0


def _filters(stream: Any) -> list[Any]:  # noqa: ANN401 - pypdf's types.
    """The filters of ``stream``, in the order they decode it, each resolved."""
    filters = stream.get("/Filter")
    filters = None if filters is None else filters.get_object()
    names = filters if isinstance(filters, list) else [filters]
    return [each.get_object() for each in names if each is not None]


@dataclass(slots=True)
class Tally:
    """What a ``bounded_reader`` may read of a file, and what it read.

    What it read, refused or not, as pypdf swallows some refusals.
    """

    what: str = "The document"
    """The file, named in a refusal."""
    sections: int = XREF_SECTIONS
    """Cross-reference sections it may read."""
    searches: int = SEARCHES
    """Searches of the whole file it may make."""
    read: int = 0
    """Cross-reference sections it read, or was refused."""
    searched: int = 0
    """Searches it made, or was refused."""
    rebuilt: bool = False
    """Whether pypdf would have rebuilt the cross-reference table."""
    unchecked: bool = False
    """Whether pypdf would have decoded an object stream ``DecodeBudget`` had not."""
    unflated: bool = False
    """Whether pypdf would have decoded a cross-reference stream but with deflate."""
    decoded: set[int] = field(default_factory=set)
    """The object streams ``DecodeBudget`` decoded: pypdf may read objects in them."""

    def refusal(self) -> str | None:
        """Why the file is refused, if it is."""
        if self.rebuilt:
            return (
                f"{self.what} is damaged: its cross-reference table would be "
                "rebuilt, which decodes every object stream unchecked."
            )
        if self.unchecked:
            return (
                f"{self.what} holds an object in an object stream that was not "
                "decoded within the bounds."
            )
        if self.unflated:
            return (
                f"{self.what} has a cross-reference stream decoded otherwise than "
                "with FlateDecode, which pypdf could not bound."
            )
        if self.read > self.sections:
            return (
                f"{self.what} chains more than {self.sections} cross-reference "
                "sections: one for the file, and one for each save added to it."
            )
        if self.searched > self.searches:
            return (
                f"{self.what} names more than {self.searches} objects its "
                "cross-reference table lacks or misplaces: pypdf searches the "
                "whole file for each."
            )
        return None


def bounded_reader(pypdf: Any) -> Any:  # noqa: ANN401 - the module, and its class.
    """A ``PdfReader`` of pypdf that reads a file within a ``Tally``'s bounds.

    It takes the file's bytes, and ``tally``, which it counts in. It counts
    each cross-reference section where pypdf reads it (``_read_xref``,
    ``_read_pdf15_xref_stream``: a table, a stream, a hybrid file's
    ``/XRefStm``), so no syntax hides one, and each copy of the file
    pypdf makes to search it for an object (``getbuffer`` of the file,
    within ``get_object``), and refuses the one past the tally's bound
    with ``LimitReachedError``, before the work. It never rebuilds a
    damaged file's table (``_rebuild_xref_table``), which decodes every
    object stream with whatever filters it has; reads no object from an
    object stream ``DecodeBudget`` has not decoded
    (``_get_object_from_stream``); and decodes a cross-reference stream
    with deflate only (``cache_indirect_object``, as the stream is read,
    before it is decoded): LZW's clear codes would cost 11 s a MiB. pypdf
    swallows some errors, so the tally, not the error, says what was
    refused. The methods are pypdf's own, not its public API: a test
    checks that each runs.
    """
    return _bounded_reader(pypdf.PdfReader, pypdf.errors.LimitReachedError)


@cache
def _bounded_reader(reader: type, limit: type[Exception]) -> type:  # noqa: C901
    """The class ``bounded_reader`` gives, made once."""

    class Searched(io.BytesIO):
        """The file a ``BoundedReader`` reads, counting the copies made to search it."""

        def __init__(self, data: bytes, tally: Tally) -> None:
            """``data``, counted in ``tally`` while ``searching``."""
            super().__init__(data)
            self.tally = tally
            self.searching = False

        def getbuffer(self) -> memoryview:
            """The file, whole: a search, while an object is read."""
            if self.searching:
                self.tally.searched += 1
                if self.tally.searched > self.tally.searches:
                    raise limit(f"More than {self.tally.searches} searches.")
            return super().getbuffer()

    class BoundedReader(reader):  # type: ignore[misc]
        """A ``PdfReader`` within a ``Tally``'s bounds."""

        def __init__(self, data: bytes, *, tally: Tally, **options: Any) -> None:  # noqa: ANN401 - pypdf's.
            """Read ``data``, counting in ``tally``."""
            self.tally = tally
            self.file = Searched(data, tally)
            self.cross_referencing = False
            super().__init__(self.file, **options)

        def get_object(self, reference: Any) -> Any:  # noqa: ANN401 - pypdf's.
            """An object; a search pypdf makes for it, counted."""
            outer = self.file.searching
            self.file.searching = True
            try:
                return super().get_object(reference)
            finally:
                self.file.searching = outer

        def _get_object_from_stream(self, reference: Any) -> Any:  # noqa: ANN401 - pypdf's.
            """An object of an object stream, which ``DecodeBudget`` decoded."""
            stream, _ = self.xref_objStm[reference.idnum]  # pypdf asks for no other.
            if stream not in self.tally.decoded:
                self.tally.unchecked = True
                raise limit("An object stream would be decoded unchecked.")
            return super()._get_object_from_stream(reference)

        def _read_xref(self, stream: Any) -> Any:  # noqa: ANN401 - pypdf's.
            """A table's section, counted first."""
            self._count()
            return super()._read_xref(stream)

        def _read_pdf15_xref_stream(self, stream: Any) -> Any:  # noqa: ANN401 - pypdf's.
            """A stream's section, counted first, its filters checked as it is read."""
            self._count()
            outer = self.cross_referencing
            self.cross_referencing = True
            try:
                return super()._read_pdf15_xref_stream(stream)
            finally:
                self.cross_referencing = outer

        def cache_indirect_object(self, generation: int, number: int, obj: Any) -> Any:  # noqa: ANN401 - pypdf's.
            """An object read; a cross-reference stream's filters, before decoding."""
            if self.cross_referencing and hasattr(obj, "get_data"):
                names = _filters(obj)
                if any(FILTERS.get(name) != "/FlateDecode" for name in names):
                    self.tally.unflated = True
                    raise limit("A cross-reference stream decoded but with deflate.")
            return super().cache_indirect_object(generation, number, obj)

        def _rebuild_xref_table(self, stream: Any) -> None:  # noqa: ANN401 - pypdf's.
            """Refuse to rebuild the table: it decodes every object stream."""
            self.tally.rebuilt = True
            raise limit("The cross-reference table would be rebuilt.")

        def _count(self) -> None:
            """Count a section; refuse one past the tally's."""
            self.tally.read += 1
            if self.tally.read > self.tally.sections:
                raise limit(f"More than {self.tally.sections} sections.")

    return BoundedReader


# PDF ---------------------------------------------------------------------------------


class _Pdf:
    """One PDF's check: what its tables declare, and every object written in it."""

    def __init__(
        self,
        check: PdfCheck,
        reader: "PdfReader",
        data: bytes,
        clock: _Clock,
        objects: DecodeBudget,
    ) -> None:
        """Read the tables; resolve every object, pypdf's own reads included, here.

        The object streams are decoded first, within ``objects`` (``max_decoded``
        and the decoding policy): ``reader`` reads no object from one that
        was not (``bounded_reader``).

        Raises:
            FileRefused: The tables declare more than ``max_objects``, or an
                object stream is refused, or decodes past ``max_decoded``.
        """
        self.check_of = check
        self.reader = reader
        self.data = data
        self.clock = clock
        self.declared: dict[tuple[int, int], int | None] = {}
        """Each object the tables declare in use: its offset, or None in a stream."""
        for generation, numbers in reader.xref.items():  # In use: free ones are not.
            for number, offset in numbers.items():
                self.declared[number, generation] = offset
        for number in reader.xref_objStm:
            self.declared[number, 0] = None
        if len(self.declared) > check.max_objects:
            raise FileRefused(COMPLEX)
        self._resolve = reader.get_object
        reader.get_object = self.resolve  # type: ignore[method-assign, assignment]
        objects.spend_objects(reader)

    def resolve(self, reference: "int | IndirectObject") -> object:
        """The object ``reference`` names, as the tables say, and nowhere else.

        pypdf would search the whole file for an object its table does not
        list, or that is not where the table says: each search reads the
        file again, and finds what a reader that does not repair the file
        never sees.

        Raises:
            FileRefused: The tables do not declare it, or it is not at its
                offset (``unreadable_file``); or the time ran out.
        """
        from pypdf.generic import IndirectObject

        if isinstance(reference, int):
            reference = IndirectObject(reference, 0, self.reader)
        key = (reference.idnum, reference.generation)
        if key not in self.declared:
            raise FileRefused(DAMAGED, code=UNREADABLE)
        offset = self.declared[key]
        if offset is not None:
            found = PDF_HEADER.match(self.data, offset)
            if found is None or (int(found[1]), int(found[2])) != key:
                raise FileRefused(DAMAGED, code=UNREADABLE)
        self.clock.check()
        return self._resolve(reference)

    def check(self) -> None:
        """Read the pages' count, then every value of every object, then the pages.

        Raises:
            FileRefused: Something refused is found, or the file is too
                long, too large, or too slow to read.
        """
        from pypdf.generic import IndirectObject

        reader = self.reader
        if len(reader.pages) > self.check_of.max_pages:
            raise FileRefused(PAGES)
        stack: list[object] = [reader.trailer, *self._written()]
        stack += [IndirectObject(number, gen, reader) for number, gen in self.declared]
        seen: set[tuple[int, int]] = set()
        while stack:
            value = stack.pop()
            self.clock.tick()
            if isinstance(value, IndirectObject):
                key = (value.idnum, value.generation)
                if key in seen:
                    continue
                seen.add(key)
                value = self.resolve(value)
            stack.extend(_inside(value))
        self._count_content()

    def _count_content(self) -> None:
        """Decode each page's content within ``max_content``, as the policy allows.

        What a reader decodes to draw the pages, and a program that lays
        something over them decodes and writes again: a stream a page names
        twice, or two pages name, counts each time. Each stream is decoded
        once by ``DecodeBudget``, as ``overlay_pdf`` decodes it: its filters
        checked first (``filters_refused``), what is left of the bound its
        limit, the clock read after it; drawn again, it is counted again.
        Each stream a page names is a value the check reads (``PDF_NODES``):
        a page may name one stream thousands of times.

        Raises:
            FileRefused: A stream is refused, or the pages' contents decode
                to more than ``max_content`` (``COMPLEX``), or the check
                reads too many values, or the time ran out.
        """
        import pypdf
        from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

        check = self.check_of
        content = DecodeBudget(
            pypdf,
            check.max_content,
            "The file's pages decode",
            refuse=_too_complex,
            after_each=self.clock.check,
        )
        decoded: dict[object, int] = {}
        """What each stream decoded to, once it is: by its reference, or by the
        stream itself where it is written in the page (pypdf reads it there)."""
        drawn: dict[object, tuple[int, int]] = {}
        """What an array of content another page named too costs, once walked:
        how many streams it names, and what they decode to, in all."""
        # One stream of content may take what is left of max_content, not
        # PDF_STREAM_LIMIT: the budget lowers it to that, stream by stream.
        limits = dict.fromkeys(DECODED, check.max_content)
        with pypdf.apply_configuration(None, **limits):
            for page in self.reader.pages:
                self.clock.check()
                named = dict.get(page, "/Contents")
                contents = _resolved(named)
                _refuse_malformed_page(page, contents, ArrayObject, DictionaryObject)
                if not isinstance(contents, ArrayObject):
                    references = [named]
                    array = None
                else:
                    array = (
                        (named.idnum, named.generation)
                        if isinstance(named, IndirectObject)
                        else id(contents)  # Kept by its page while the check runs.
                    )
                    if array in drawn:
                        # Pages that share one array draw it whole each time,
                        # and cost as much again: counted at once, not walked.
                        names, total = drawn[array]
                        self.clock.tick(names)
                        content.count(total)
                        continue
                    references = list(list.__iter__(contents))
                before = content.left
                for reference in references:
                    self.clock.tick()
                    key: object = (
                        (reference.idnum, reference.generation)
                        if isinstance(reference, IndirectObject)
                        else id(reference)  # Kept by its page while the check runs.
                    )
                    if key in decoded:
                        content.count(decoded[key])
                        continue
                    stream = _resolved(reference)
                    _refuse_unless_stream(stream)  # Once an array: then it is drawn.
                    if hasattr(stream, "get_data"):
                        left = content.left
                        content.spend(stream)
                        decoded[key] = left - content.left
                if array is not None:
                    drawn[array] = (len(references), before - content.left)

    def _written(self) -> Iterator[object]:
        """Every object written in the file that the tables do not point at.

        An earlier revision of an object, or one no table lists, which a
        reader that repairs the file may find. What pypdf cannot parse is
        not an object to it, and is passed over (text that reads ``1 0 obj``).
        """
        from pypdf.generic import read_object

        for found in PDF_OBJECT.finditer(self.data):
            self.clock.tick()
            self.clock.check()  # Each may read to the end of the file.
            key = (int(found[1]), int(found[2]))
            if self.declared.get(key) == found.start():
                continue
            stream = io.BytesIO(self.data)
            after = self.data[found.end() : found.end() + CHUNK]
            stream.seek(found.end() + len(after) - len(after.lstrip(PDF_BLANKS)))
            try:
                yield read_object(stream, self.reader)
            except FileRefused:
                raise
            except Exception:  # noqa: BLE001, S112 - not an object, to pypdf or to us.
                continue


def _inside(value: object) -> list[object]:
    """What ``value`` holds, once ``value`` itself is checked.

    Raises:
        FileRefused: ``value`` is refused.
    """
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject

    if isinstance(value, DictionaryObject):
        _check_pdf_dictionary(value)
        return list(dict.values(value))
    if isinstance(value, ArrayObject):
        return list(list.__iter__(value))
    if isinstance(value, NameObject) and value in PDF_REFUSED_NAMES:
        raise FileRefused(PDF_REFUSED_NAMES[value])
    return []


def _check_pdf_dictionary(entries: dict[Any, Any]) -> None:
    """Refuse a dictionary with a refused key, an action on opening, or a link.

    Raises:
        FileRefused: It has one.
    """
    from pypdf.generic import ArrayObject, NameObject, StreamObject

    for key in entries:
        if key in PDF_REFUSED_KEYS:
            raise FileRefused(PDF_REFUSED_KEYS[key])
    opening = _resolved(dict.get(entries, "/OpenAction"))
    if opening is not None and not isinstance(opening, ArrayObject):
        # An action. A destination (an array) only shows a page.
        raise FileRefused(ACTIONS)
    kind = dict.get(entries, "/S")
    if kind == NameObject("/Thread") and "/F" in entries:
        raise FileRefused(ACTIONS)  # An article in another file.
    if dict.get(entries, "/FS") == NameObject("/URL"):
        raise FileRefused(EXTERNAL)  # Media, a movie, a sound, from a URL.
    target = _resolved(dict.get(entries, "/URI"))
    if isinstance(target, bytes | StreamObject):  # Not text: no link to follow.
        raise FileRefused(EXTERNAL)
    if isinstance(target, str):
        _check_link(target)


def _refuse_malformed_page(
    page: Any,  # noqa: ANN401 - pypdf's types.
    contents: object,
    array: type,
    dictionary: type,
) -> None:
    """Refuse a page whose content or resources no reader draws the same way.

    ``/Contents`` is a stream, an array of streams (a null among them is
    none), or absent (a blank page); ``/Resources`` a dictionary or absent
    (ISO 32000-1, 7.7.3.3), a null one being absent (7.3.9; since 3.1,
    user report U12: it was refused, a page without one taken). An
    array's items are looked at as ``_count_content`` walks it, once for
    the pages that share it. pypdf 6 refused to lay over another one;
    pypdf 7 lays it over without what it cannot read, so a contract made
    from it lost the page's own text, or drew it in the overlay's font
    (user report U12).

    Raises:
        FileRefused: It is malformed (``unreadable_file``).
    """
    if not isinstance(contents, array):
        _refuse_unless_stream(contents)
    resources = _resolved(dict.get(page, "/Resources"))
    if not _absent(resources) and not isinstance(resources, dictionary):
        raise FileRefused(DAMAGED, code=UNREADABLE)


def _refuse_unless_stream(content: object) -> None:
    """Refuse a page's content, or an item of its array, that is no stream.

    None and null are no content: a blank page, an item a reader skips.

    Raises:
        FileRefused: It is something else (``unreadable_file``).
    """
    if _absent(content):
        return
    if not hasattr(content, "get_data"):
        raise FileRefused(DAMAGED, code=UNREADABLE)


def _absent(value: object) -> bool:
    """Whether a page's entry is none: left out, or null (ISO 32000-1, 7.3.9)."""
    from pypdf.generic import NullObject

    return value is None or isinstance(value, NullObject)


def _resolved(value: object) -> object:
    """``value``, or the object it refers to."""
    from pypdf.generic import IndirectObject

    return value.get_object() if isinstance(value, IndirectObject) else value


# Office ------------------------------------------------------------------------------


@dataclass(slots=True)
class _Budget:
    """What a check may still read: parts, inflated bytes, time."""

    parts: int
    size: int
    clock: _Clock


@dataclass(slots=True)
class _Package:
    """One Office document's check, and the packages it embeds."""

    check_of: OfficeCheck
    etree: Any
    budget: _Budget
    parts: dict[str, zipfile.ZipInfo] = field(default_factory=dict)
    """The package's parts, by their names in lower case."""
    types: dict[str, str] = field(default_factory=dict)
    """Each part's content type, by its name in lower case."""
    hyperlinks: dict[str, set[str]] = field(default_factory=dict)
    """The ids of each part's hyperlinks to outside the package, by part."""
    work: int = 0
    """What reading SVGs did since it last looked at the clock: values, matches,
    escapes, and each KiB scanned."""

    def check(self, file: IO[bytes], kind: Kind, *, nested: bool) -> None:
        """Check the package ``file`` holds as a ``kind`` document.

        Raises:
            FileRefused: It holds what is not accepted, or cannot be read.
            NotOfType: It is no Office document, or not of ``kind``.
        """
        try:
            with zipfile.ZipFile(file) as archive:
                self.parts = self._bounded(archive)
                self.types = self._content_types(archive)
                self._check_main(self._main(archive), kind)
                self._check_names()
                for rels in (True, False):  # Relationships first: parts name them.
                    for name, info in self.parts.items():
                        if name.endswith(".rels") is rels:
                            self.budget.clock.check()
                            self._check_part(archive, name, info, nested=nested)
        except (FileRefused, NotOfType):
            raise
        except Exception as exc:  # A damaged ZIP raises anything: names, data.
            raise FileRefused(DAMAGED, code=UNREADABLE) from exc

    def _bounded(self, archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
        """The archive's parts by name, once its directory says they fit the bounds.

        Raises:
            FileRefused: Too many parts, too many bytes, a part inflating too
                much, an encrypted or oddly compressed part, or two parts of
                one name.
        """
        check = self.check_of
        parts: dict[str, zipfile.ZipInfo] = {}
        for info in archive.infolist():
            if info.is_dir():
                continue
            self.budget.parts -= 1
            self.budget.size -= info.file_size
            if self.budget.parts < 0 or self.budget.size < 0:
                raise FileRefused(COMPLEX)
            if info.file_size > RATIO_FLOOR and info.file_size > check.max_ratio * max(
                info.compress_size, 1
            ):
                raise FileRefused(COMPLEX)
            if info.flag_bits & 0x1:
                raise FileRefused(ENCRYPTED)
            if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                raise FileRefused(DAMAGED, code=UNREADABLE)
            key = info.filename.lower()
            if key in parts:
                raise FileRefused(DAMAGED, code=UNREADABLE)
            parts[key] = info
        return parts

    def _content_types(self, archive: zipfile.ZipFile) -> dict[str, str]:
        """Each part's content type, from ``[Content_Types].xml``.

        Raises:
            NotOfType: The package has no ``[Content_Types].xml``.
        """
        if "[content_types].xml" not in self.parts:
            raise NotOfType
        defaults: dict[str, str] = {}
        overrides: dict[str, str] = {}
        for element in self._elements(self._xml(archive, "[content_types].xml") or b""):
            if element.tag == f"{CONTENT_TYPES}Default":
                extension = str(element.get("Extension", "")).lower()
                defaults[extension] = str(element.get("ContentType", ""))
            elif element.tag == f"{CONTENT_TYPES}Override":
                name = str(element.get("PartName", "")).lstrip("/").lower()
                overrides[name] = str(element.get("ContentType", ""))  # As written.
        return {
            name: overrides.get(name) or defaults.get(_extension(name), "")
            for name in self.parts
        }

    def _main(self, archive: zipfile.ZipFile) -> str:
        """The content type of the package's main part, which ``_rels/.rels`` names.

        Raises:
            NotOfType: The package names no main part, or several.
        """
        if "_rels/.rels" not in self.parts:
            raise NotOfType
        found = [
            target
            for kind, target, external, _ in self._relationships(
                archive, "_rels/.rels", plain=False
            )
            if kind.endswith("/officedocument") and not external
        ]
        if len(found) != 1:
            raise NotOfType
        return self.types.get(found[0], "")

    def _check_names(self) -> None:
        """Refuse a part named otherwise than Office names one (``_plain_name``).

        Read once the package is known to be ``kind``'s: a ZIP of another
        kind is not of the type, whatever its names.

        Raises:
            FileRefused: A part is.
        """
        if not all(_plain_name(info.filename) for info in self.parts.values()):
            raise FileRefused(DAMAGED, code=UNREADABLE)

    def _check_main(self, main: str, kind: Kind) -> None:
        """Refuse a main part that is macro-enabled, or not ``kind``'s.

        Raises:
            FileRefused: It is macro-enabled.
            NotOfType: It is another document, or a template.
        """
        if main == OFFICE_MAIN[kind]:
            return
        if "macroenabled" in main.lower():
            raise FileRefused(MACROS)
        raise NotOfType

    def _check_part(
        self,
        archive: zipfile.ZipFile,
        name: str,
        info: zipfile.ZipInfo,
        *,
        nested: bool,
    ) -> None:
        """Refuse a part by its name, its type, its relationships, or its XML.

        Every part is opened, so that a header naming it otherwise than the
        directory does is found (``zipfile`` refuses it).

        Raises:
            FileRefused: It is refused.
        """
        content_type = self.types.get(name, "").lower()
        if name.rpartition("/")[2] == "vbaproject.bin":
            raise FileRefused(MACROS)
        for marker, message in OFFICE_REFUSED_TYPES:
            if marker in content_type:
                raise FileRefused(message)
        if name.endswith(".rels"):
            source = join(dirname(dirname(name)), name.rpartition("/")[2][:-5])
            for kind, target, external, rid in self._relationships(archive, name):
                self._check_relationship(archive, kind, target, external, nested=nested)
                if external:  # A hyperlink, as the check of it found.
                    self.hyperlinks.setdefault(source, set()).add(rid)
            return
        data = self._xml(archive, name)
        if data is None:
            return
        fields = _Fields()
        hyperlinks = self.hyperlinks.get(name, set())
        svg = _is_svg(name, self.types.get(name, "")) or _holds_svg(data)
        if svg:
            _check_stylesheets(data)
        try:
            for element in self._elements(data):
                fields.read(element)
                _check_formula(element)
                _check_element(element, hyperlinks)
                if svg:
                    self._check_svg(element, 0)
        except FileRefused as refused:
            if refused.code != UNREADABLE or _is_xml(name, self.types.get(name, "")):
                raise
            if not self._binary(data):
                # A document, which a reader may read further than lxml did
                # (lxml stops 256 elements deep, or at a comment of 10 MB;
                # LibreOffice does not).
                raise FileRefused(COMPLEX) from None
            # XML by its first bytes alone, stopped within them: an image or
            # a font that starts as XML does.
        fields.close()

    def _binary(self, data: bytes) -> bool:
        """Whether ``data``, which lxml could not read, is binary data, not XML.

        It is when lxml stops within its first ``BINARY_PREFIX`` characters
        with no element and no namespace begun (a font's bytes, which start
        with ``<``); any part that goes further is XML, and any failure past
        that is a document's, which a reader may read further than lxml.
        lxml is asked again with no limit of its own on a name, a comment,
        a processing instruction or the depth (``huge_tree``): it reports
        a name too long where the name begins, and LibreOffice reads past
        each of them. ``CHUNK`` bytes are fed at a time; the elements are
        never kept, as the first event decides.
        """
        encoding = _xml_encoding(data)
        marked = data.startswith(tuple(MARKS)) or encoding == "utf-8"
        parser = self.etree.XMLPullParser(
            events=("start-ns", "start"),
            resolve_entities=False,
            no_network=True,
            load_dtd=False,
            huge_tree=True,
            encoding=None if marked else UNMARKED[encoding],
        )
        try:
            for at in range(0, len(data), CHUNK):
                parser.feed(data[at : at + CHUNK])
                if next(iter(parser.read_events()), None) is not None:
                    return False
            parser.close()
        except self.etree.XMLSyntaxError as stopped:
            if next(iter(parser.read_events()), None) is not None:
                return False
            line, column = (int(each) for each in stopped.position)
            lines = data[: 64 * BINARY_PREFIX].decode(encoding, "replace").split("\n")
            at = sum(len(each) + 1 for each in lines[: line - 1]) + column - 1
            return at < BINARY_PREFIX
        return False

    def _xml(self, archive: zipfile.ZipFile, name: str) -> bytes | None:
        """The part ``name``, if it is XML, or may be read as XML; refused if bad.

        A part is XML by its name or its content type, whatever its bytes
        start with. Any other part may be read as XML whatever its name,
        its content type, or what names it, as a reader follows a header's
        relationship to it, resolving the target its own way: it is XML too
        when its bytes start as XML does, after any white space; one lxml
        stops reading is passed over only if it is binary data
        (``_binary``, ``_check_part``). It is read whole, but never past its
        stated size; another part (an image) is opened all the same, and
        not read. Such a part that is a gzip stream, or an SVG by its name
        or type that is one, is read as what it inflates to, as LibreOffice
        reads an SVG compressed (``.svgz``) whatever its name. An item of
        the trash is read by its name and type alone: no target reaches it.

        Raises:
            FileRefused: It declares a DTD or an entity, or is XML in an
                encoding a package may not use, or holds more than its
                stated size, or inflates past the budget.
        """
        info = self.parts[name]
        content_type = self.types.get(name, "")
        xml = _is_xml(name, content_type)
        buffer = io.BytesIO()
        with archive.open(info) as part:
            if not xml and (
                TRASH.fullmatch(name) is not None
                or not (
                    _starts_as_xml(part, buffer)
                    or buffer.getvalue()[: len(GZIP)] == GZIP
                )
            ):
                return None
            # In chunks, and never past the stated size: read whole at
            # once, zipfile copies what it has so far, four times the part.
            shutil.copyfileobj(part, buffer, CHUNK)
        data = buffer.getvalue()
        if data.startswith(GZIP) and (not xml or _is_svg(name, content_type)):
            data = self._inflated(data)
            if not xml and not _begins_as_xml(data):
                return None  # Binary data, compressed.
        encoding = _xml_encoding(data)
        if any(declaration.encode(encoding) in data for declaration in DECLARATIONS):
            raise FileRefused(DTD)
        return data

    def _check_relationship(
        self,
        archive: zipfile.ZipFile,
        kind: str,
        target: str,
        external: bool,
        *,
        nested: bool,
    ) -> None:
        """Refuse a relationship to macros, objects, or outside the package.

        An external one may be a hyperlink to a web page or a mail address;
        an embedded package is checked as the document it is, one level deep.

        Raises:
            FileRefused: It is refused.
        """
        last = kind.rpartition("/")[2]
        if last in OFFICE_REFUSED_RELATIONSHIPS:
            raise FileRefused(OFFICE_REFUSED_RELATIONSHIPS[last])
        if external:
            if last != "hyperlink":
                raise FileRefused(EXTERNAL)
            _check_link(target)
        elif last == "package":
            embedded = OFFICE_PACKAGES.get(self.types.get(target, ""))
            if embedded is None or nested:
                raise FileRefused(EMBEDDED)
            inner = _Package(self.check_of, self.etree, self.budget)
            with tempfile.TemporaryFile() as copy:
                with archive.open(self.parts[target]) as part:
                    shutil.copyfileobj(part, copy, CHUNK)
                copy.seek(0)
                try:
                    inner.check(copy, embedded, nested=True)
                except NotOfType:
                    raise FileRefused(EMBEDDED) from None

    def _relationships(
        self, archive: zipfile.ZipFile, name: str, *, plain: bool = True
    ) -> Iterator[tuple[str, str, bool, str]]:
        r"""Each relationship of the ``.rels`` part ``name``: type, target, mode, id.

        A type is in lower case. A relationship is external unless its
        ``TargetMode`` is absent or ``Internal``, or when its target names
        a scheme or a share (``http:``, ``C:``, ``\\\\host``, ``//host``),
        whatever its mode says. An internal target is the part's name, in
        lower case, resolved from the part the relationships are of, as
        written: nothing in it is decoded. With ``plain``, it must be one
        Office writes; ``_main`` reads ``_rels/.rels`` before the package
        is known to be Office's, and ``_check_part`` reads it again.

        Raises:
            FileRefused: With ``plain``, an internal target is not one Office
                writes (``_plain_target``).
        """
        source = dirname(dirname(name))  # word/_rels/document.xml.rels: word
        for element in self._elements(self._xml(archive, name) or b""):
            if element.tag != RELATIONSHIPS:
                continue
            kind = str(element.get("Type", "")).lower()
            target = str(element.get("Target", ""))
            rid = str(element.get("Id", ""))
            mode = element.get("TargetMode")
            if (
                (mode is not None and mode != "Internal")
                or urlsplit(target).scheme
                or target.startswith(("\\\\", "//"))
            ):
                yield kind, target, True, rid
                continue
            if plain and not _plain_target(target):
                raise FileRefused(DAMAGED, code=UNREADABLE)
            within = (
                target.lstrip("/") if target.startswith("/") else join(source, target)
            )
            yield kind, normpath(within).lower(), False, rid

    def _elements(self, data: bytes) -> Iterator[Any]:
        """The elements of the XML ``data``, each once it ends.

        Parsed by lxml without entities, a DTD or the network (the bytes
        hold none: ``_xml`` refused them). An element is dropped once read,
        so a large part is not held whole. ``CHUNK`` bytes are fed at a
        time, and every element read before lxml stops is given before it
        is refused, as a reader reads that far (``iterparse`` drops those
        of the last bytes it read since lxml 6.2).

        Raises:
            FileRefused: It is not XML, or the time ran out.
        """
        parser = self.etree.XMLPullParser(
            events=("end",),
            resolve_entities=False,
            no_network=True,
            load_dtd=False,
            huge_tree=False,
        )
        clock = self.budget.clock
        index, at, stopped = 0, 0, None
        while True:
            try:
                if at < len(data):
                    parser.feed(data[at : at + CHUNK])
                else:
                    parser.close()
            except self.etree.XMLSyntaxError as exc:
                stopped = exc
            for _, element in parser.read_events():
                if index % DEADLINE_EVERY == 0:
                    clock.check()
                index += 1
                yield element
                element.clear(keep_tail=True)
                parent = element.getparent()  # None for the root, which a
                # comment or an instruction may come before.
                while parent is not None and element.getprevious() is not None:
                    del parent[0]
            if stopped is not None:
                raise FileRefused(DAMAGED, code=UNREADABLE) from stopped
            if at >= len(data):
                return
            at += CHUNK

    def _inflated(self, data: bytes) -> bytes:
        """What the gzip stream ``data`` inflates to, counted against the budget.

        Read as LibreOffice reads an SVG so compressed: its header, then
        its first member's deflated data, its checksum not read. Data that
        is not gzip after all (an embedded font's first bytes, scrambled)
        inflates to nothing; a stream cut short, to what it holds.

        Raises:
            FileRefused: It inflates past what the check may still read,
                its deflated data is broken, or the time ran out.
        """
        start = _gzip_start(data)
        if start is None:
            return b""
        inflater = zlib.decompressobj(-zlib.MAX_WBITS)
        out = io.BytesIO()
        pending = data[start:]
        try:
            while not inflater.eof:
                chunk = inflater.decompress(pending, CHUNK)
                pending = inflater.unconsumed_tail
                if not chunk:
                    break
                self.budget.size -= len(chunk)
                if self.budget.size < 0:
                    raise FileRefused(COMPLEX)
                self.budget.clock.check()
                out.write(chunk)
        except zlib.error:
            raise FileRefused(COMPLEX) from None  # A reader may show part.
        return out.getvalue()

    def _check_svg(self, element: Any, depth: int) -> None:  # noqa: ANN401 - an lxml element.
        """Refuse what an SVG's element loads from outside the part.

        Any attribute ``href`` or ``src``, whatever its namespace, and any
        value an animation gives one (``set``, ``animate``), names a
        fragment of the document (``#id``) or a ``data:`` URL. CSS anywhere
        (an attribute, a ``style`` element, any text: the element's own,
        and what follows its children and the siblings before it, which
        are dropped once read) names nothing else (``url()``, ``src()``),
        and imports nothing (``@import``, ``image()``, ``image-set()``).

        Each value, match and escape read, and each KiB scanned, counts
        towards a look at the clock (``_spend``): a few elements of large
        values are not read past the deadline.

        Raises:
            FileRefused: It loads from elsewhere, or a ``data:`` URL holds
                an SVG that does; or the time ran out.
        """
        for name, value in element.attrib.items():
            if str(name).rpartition("}")[2] in SVG_LINKS:
                self._check_reference(str(value), depth)
            self._check_css(str(value), depth)
        if (
            str(element.tag).rpartition("}")[2] in SVG_ANIMATIONS
            and str(element.get("attributeName", "")).rpartition(":")[2] in SVG_LINKS
        ):
            for animated in SVG_ANIMATED:
                for value in str(element.get(animated, "")).split(";"):
                    self._check_reference(value, depth)
        if element.text:
            self._check_css(element.text, depth)
        for each in itertools.chain(element, element.itersiblings(preceding=True)):
            self._spend()
            if each.tail:
                self._check_css(each.tail, depth)

    def _check_reference(self, value: str, depth: int) -> None:
        """Refuse a reference an SVG loads but for a fragment or a ``data:`` URL.

        A ``data:`` URL holding an SVG is checked as one, ``SVG_DEPTH`` deep:
        its base64 decoded, or its text unquoted. One that readers may read
        otherwise (``base64`` named but not last, as in ``;base64x,``,
        which LibreOffice decodes from the ``x``; padding before its end) is
        refused.

        Raises:
            FileRefused: It names anything else: a file, a share, a page,
                another scheme; or a ``data:`` URL readers may read otherwise.
        """
        self._spend(len(value))
        target = value.strip(" \t\r\n\f")
        if not target or target.startswith("#"):
            return
        scheme, colon, rest = target.partition(":")
        if not colon or scheme.lower() != "data":
            raise FileRefused(EXTERNAL)
        for data in _data_urls(rest, self._spend):
            self._check_svg_data(data, depth + 1)

    def _check_css(self, text: str, depth: int) -> None:
        r"""Refuse CSS that loads anything but a fragment or a ``data:`` URL.

        Read once its comments are left out and its escapes undone, as a
        reader reads it (``\75 rl(`` is ``url(``).

        Raises:
            FileRefused: It imports a style sheet, names an image as a
                string, or names something else in ``url()`` or ``src()``.
        """
        self._spend(len(text))
        if CSS_HINTS.search(text) is None:
            return
        css = (
            _css_unescaped(text, self._spend) if "\\" in text or "/*" in text else text
        )
        if CSS_IMPORT.search(css) or CSS_IMAGES.search(css):
            raise FileRefused(EXTERNAL)
        for found in CSS_URL.finditer(css):
            self._check_reference(
                next(each for each in found.groups() if each is not None), depth
            )

    def _spend(self, size: int = 0) -> None:
        """Count a value read, and ``size`` characters scanned; now and then, the clock.

        Raises:
            FileRefused: The time ran out.
        """
        self.work += 1 + size // 1024
        if self.work >= DEADLINE_EVERY:
            self.work = 0
            self.budget.clock.check()

    def _check_svg_data(self, data: bytes, depth: int) -> None:
        """Check the SVG a ``data:`` URL of an SVG holds, if it holds one.

        A reader takes the data for an SVG by what it holds, whatever its
        media type says (LibreOffice: ``<svg``, inflated first if it is
        gzip), and loads what that SVG names: it is checked as the part
        is. Any other data (a PNG) is a picture, and passes.

        Raises:
            FileRefused: The SVG loads from elsewhere, declares a DTD, or
                cannot be read; or SVGs are nested too deep.
        """
        if data.startswith(GZIP):
            data = self._inflated(data)
        if not _begins_as_xml(data):
            return
        try:
            if not _holds_svg(data):
                return
            if depth > SVG_DEPTH:
                raise FileRefused(COMPLEX)
            encoding = _xml_encoding(data)
            if any(each.encode(encoding) in data for each in DECLARATIONS):
                raise FileRefused(DTD)
            _check_stylesheets(data)
            for element in self._elements(data):
                self._check_svg(element, depth)
        except FileRefused as refused:
            if refused.code == UNREADABLE:  # Not the part's: an SVG it holds.
                raise FileRefused(COMPLEX) from None
            raise


def _gzip_start(data: bytes) -> int | None:
    """Where the deflated data of the gzip stream ``data`` starts; None if no gzip.

    Past its header (RFC 1952): ten bytes, then an extra field, a name, a
    comment and a checksum, as its flags say. Deflate is its only method.
    """
    if len(data) < 10 or not data.startswith(GZIP) or data[2] != 8:
        return None
    flags, at = data[3], 10
    if flags & GZIP_RESERVED:
        return None
    if flags & GZIP_FLAGS["extra"]:
        at += 2 + int.from_bytes(data[at : at + 2], "little")
    for flag in (GZIP_FLAGS["name"], GZIP_FLAGS["comment"]):
        if flags & flag:
            at = data.find(b"\x00", at) + 1
            if at == 0:
                return None
    if flags & GZIP_FLAGS["crc"]:
        at += 2
    return at if at <= len(data) else None


def _data_urls(url: str, spend: Callable[[int], None]) -> list[bytes]:
    """What the ``data:`` URL ``url`` (past ``data:``) holds, as each reader reads it.

    A browser reads its media type and parameters to the first comma, and
    decodes base64 when ``base64`` is the last parameter, else unquotes
    it. LibreOffice reads its media type to the first semicolon, wherever
    the first comma is, and decodes base64 when what follows starts with
    ``base64``, from past the spaces and commas after it, leaving out what
    base64 does not write (``image/png;base64x,ICAg...`` decodes from the
    ``x``). Each reading is returned once; ``spend`` counts what is unquoted.

    Raises:
        FileRefused: Readers may read it otherwise: ``base64`` named but
            not last, base64 padded before its end, or with what base64
            does not write.
    """
    header, comma, payload = url.partition(",")
    named = [each.strip().lower() for each in header.split(";")[1:]]
    encoded = named[-1:] == ["base64"]
    if any("base64" in each for each in named[: -1 if encoded else None]):
        raise FileRefused(EXTERNAL)
    if not encoded:
        found = [_unquoted(payload, spend)] if comma else []
    elif BASE64_DATA.fullmatch(payload) is None:
        raise FileRefused(EXTERNAL)
    else:
        found = [_base64(BASE64_OTHERS.sub("", payload))]
    media, semicolon, rest = url.lstrip(" ").partition(";")
    rest = rest.lstrip(" ;")
    if semicolon and media.startswith("image") and rest.startswith("base64"):
        letters = BASE64_OTHERS.sub("", rest[len("base64") :].lstrip(" ,"))
        if "=" in letters.rstrip("="):
            raise FileRefused(EXTERNAL)
        letters = letters[: len(letters) - len(letters) % 4]
        if not encoded or letters != BASE64_OTHERS.sub("", payload)[: len(letters)]:
            found.append(_base64(letters))
    return found


def _unquoted(text: str, spend: Callable[[int], None]) -> bytes:
    """``text`` unquoted (``%3C`` is ``<``), ``CHUNK`` characters at a time.

    ``unquote_to_bytes`` loops in Python over each ``%``: each chunk is
    counted by ``spend``, ended before a ``%`` its last two characters cut.
    """
    out = io.BytesIO()
    at = 0
    while at < len(text):
        end = min(at + CHUNK, len(text))
        cut = text.rfind("%", max(at + 1, end - 2), end)
        if cut != -1 and end < len(text):
            end = cut
        spend(end - at)
        out.write(unquote_to_bytes(text[at:end]))
        at = end
    return out.getvalue()


def _base64(letters: str) -> bytes:
    """The base64 ``letters`` decoded, the last ones padded as they need."""
    letters = letters.rstrip("=")
    letters = letters[: len(letters) - (len(letters) % 4 == 1)]
    return base64.b64decode(letters + "=" * (-len(letters) % 4))


def _is_svg(name: str, content_type: str) -> bool:
    """Whether a part is an SVG by its name or its content type."""
    return _extension(name) in SVG_EXTENSIONS or content_type.lower().startswith(
        SVG_TYPE
    )


def _holds_svg(data: bytes) -> bool:
    """Whether the XML ``data`` holds an SVG, by its bytes, as LibreOffice finds one.

    ``<svg`` anywhere (in a comment too: LibreOffice takes the part for an
    SVG, and draws an ``image`` at its root), in its encoding or in ASCII
    (as LibreOffice looks for it), or an element ``svg`` of a prefix
    (``s:svg``).

    Raises:
        FileRefused: It is not XML in an encoding a package may use.
    """
    encoding = _xml_encoding(data)
    return (
        b"<svg" in data
        or "<svg".encode(encoding) in data
        or _prefixed_svg(encoding).search(data) is not None
    )


@cache
def _prefixed_svg(encoding: str) -> re.Pattern[bytes]:
    """``:svg`` then a space or a tag's end, in ``encoding``: an element ``s:svg``."""
    ends = b"|".join(re.escape(each.encode(encoding)) for each in " \t\r\n/>")
    return re.compile(re.escape(":svg".encode(encoding)) + b"(?:" + ends + b")")


def _check_stylesheets(data: bytes) -> None:
    """Refuse an SVG's XML stylesheet (``<?xml-stylesheet href=...?>``).

    Raises:
        FileRefused: The SVG ``data`` holds one.
    """
    if SVG_STYLESHEET.encode(_xml_encoding(data)) in data:
        raise FileRefused(EXTERNAL)


def _begins_as_xml(data: bytes) -> bool:
    """Whether ``data`` starts as XML: a byte order mark, or ``<`` after white space."""
    return data.startswith(XML_MARKS) or XML_START.match(data) is not None


def _css_unescaped(text: str, spend: Callable[[], None]) -> str:
    """The CSS ``text`` with its comments left out and its escapes undone.

    ``spend`` counts each escape, undone in Python.
    """

    def unescaped(found: re.Match[str]) -> str:
        spend()
        if found[1] is None:
            return "" if found[2] in {"\r\n", "\r", "\n", "\f"} else found[2]
        point = int(found[1], 16)
        return (
            chr(point)
            if 0 < point <= 0x10FFFF and not 0xD800 <= point <= 0xDFFF
            else "\ufffd"
        )

    return CSS_ESCAPE.sub(unescaped, CSS_COMMENT.sub("", text))


def _starts_as_xml(part: IO[bytes], buffer: IO[bytes]) -> bool:
    """Whether ``part`` starts as XML does, what was read of it kept in ``buffer``.

    A byte order mark, or ``<`` after any white space (zero bytes, as UTF-16
    and UTF-32 write it, included), however long: an XML reader takes those
    as XML. EBCDIC's ``<?xm`` too, which ``_xml_encoding`` then refuses.
    """
    while chunk := part.read(CHUNK):
        buffer.write(chunk)
        if buffer.tell() == len(chunk) and chunk.startswith(XML_MARKS):
            return True
        first = chunk.lstrip(XML_BLANKS)
        if first:
            return first.startswith(b"<")
    return False


def _is_xml(name: str, content_type: str) -> bool:
    """Whether a part is XML, by its name or its content type: never its bytes."""
    return (
        _extension(name) in XML_EXTENSIONS
        or content_type.endswith("+xml")
        or content_type in XML_TYPES
    )


def _xml_encoding(data: bytes) -> str:
    """The encoding of the XML part ``data``, read from its start.

    White space before the first markup is passed over, however long; the
    declaration is read whole, wherever it ends.

    Raises:
        FileRefused: It is in an encoding but UTF-8 or UTF-16, which a
            package may not use (UTF-32, EBCDIC, another a declaration
            names), or something else than white space comes first.
    """
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE, b"\x4c\x6f\xa7\x94")):
        raise FileRefused(DAMAGED, code=UNREADABLE)
    mark = next((each for each in MARKS if data.startswith(each)), None)
    if mark is not None:
        encoding, after = MARKS[mark], len(mark)
    else:
        first, after = data.find(b"<"), 0
        encoding = (
            "utf-16-be"
            if first % 2 == 1 and data[first - 1] == 0
            else "utf-16-le"
            if data[first + 1 : first + 2] == b"\x00"
            else "utf-8"
        )
    # Offsets, not slices: a slice of a large part is a copy of it.
    start = data.find("<".encode(encoding), after)
    if start < 0 or data[after:start].decode(encoding, "replace").strip(" \t\r\n"):
        raise FileRefused(DAMAGED, code=UNREADABLE)
    if data.startswith("<?xml".encode(encoding), start):
        end = data.find("?>".encode(encoding), start)
        declaration = data[start : max(end, start)].decode(encoding, "replace")
        named = XML_DECLARED.search(declaration)
        if end < 0 or (
            named is not None and named[1].lower().replace("-", "") not in XML_ENCODINGS
        ):
            raise FileRefused(DAMAGED, code=UNREADABLE)
    return encoding


def _plain_name(name: str) -> bool:
    """Whether the ZIP item ``name`` is named as Office names a part.

    Segments of ``PLAIN_SEGMENT``, none empty, ``.`` or ``..``: so every
    reader finds the part by the name a target resolves to, matched as
    written. ``[Content_Types].xml`` and the trash's items are no parts,
    and pass.
    """
    if name.lower() == CONTENT_TYPES_PART or TRASH.fullmatch(name):
        return True
    return all(
        PLAIN_SEGMENT.fullmatch(each) and each not in {".", ".."}
        for each in name.split("/")
    )


def _plain_target(target: str) -> bool:
    """Whether ``target``, in the package, is written as Office writes one.

    A fragment alone names a place in the part itself. Any other is a
    path, from the package's root when it starts with ``/``, of segments
    of ``PLAIN_SEGMENT``, none empty: no query, no fragment, no ``%``, no
    backslash, no space. ``.`` and ``..`` segments pass, as Office writes
    ``../media/image1.png``; readers resolve a ``..`` past the package's
    root differently, so every part is read by its bytes (``_xml``).
    """
    if target.startswith("#"):
        return True
    path = target.removeprefix("/")
    return all(PLAIN_SEGMENT.fullmatch(each) for each in path.split("/"))


def _extension(name: str) -> str:
    """The extension of the part ``name``, without its dot; empty if none."""
    last = name.rpartition("/")[2]
    return last.rpartition(".")[2] if "." in last else ""


def _local(element: Any, namespaces: tuple[str, ...]) -> str | None:  # noqa: ANN401 - an lxml element.
    """``element``'s name in one of ``namespaces``; None in another."""
    tag = str(element.tag)
    return next((tag[len(each) :] for each in namespaces if tag.startswith(each)), None)


def _check_formula(element: Any) -> None:  # noqa: ANN401 - an lxml element.
    """Refuse a formula that calls outside the workbook, wherever a sheet keeps one.

    A cell's, a defined name's, a conditional format's, a validation's, a
    table column's, Excel 2010's (``xm:f``), or a chart's.

    Raises:
        FileRefused: It calls a web service, a real-time data server, a
            picture from a URL (``IMAGE``), or DDE (``app|topic!item``).
    """
    if _local(element, FORMULA_NAMESPACES) not in FORMULA_ELEMENTS:
        return
    formula = element.text or ""
    if FORMULA_CALLS.search(formula):
        raise FileRefused(EXTERNAL)
    if "|" in FORMULA_QUOTED.sub("", formula):
        raise FileRefused(ACTIONS)


def _check_element(element: Any, hyperlinks: set[str]) -> None:  # noqa: ANN401 - an lxml element.
    """Refuse an embedded object, a control, a link, or a hyperlink used as one.

    ``hyperlinks`` are the ids of the part's relationships to outside the
    package, which only a hyperlink may name: a picture or an object that
    names one (by ``r:id``, or VML's ``o:relid``) is fetched from there. A
    VML element is fetched from its ``src`` too, and a VML picture, fill or
    stroke from its ``o:href`` or ``o:althref``.

    Raises:
        FileRefused: It is one of them.
    """
    tag = str(element.tag)
    if tag in OBJECTS:
        raise FileRefused(EMBEDDED)
    if any(element.get(link) is not None for link in LINKS):
        raise FileRefused(EXTERNAL)  # A picture or an object linked, not held.
    if tag.startswith(VML_NAMESPACE) and any(
        str(element.get(name) or "").strip()
        for name in ("src", *(VML_SOURCES if tag in VML_PICTURES else ()))
    ):
        raise FileRefused(EXTERNAL)  # A picture or a fill from a URL or a file.
    if hyperlinks and tag.rpartition("}")[2] not in HYPERLINK_ELEMENTS:
        for name, value in element.attrib.items():
            named = str(name).startswith(RELATIONSHIP_NAMESPACES) or name == RELID
            if named and value in hyperlinks:
                raise FileRefused(EXTERNAL)


def _check_mail_merge(element: Any) -> None:  # noqa: ANN401 - an lxml element.
    """Refuse ``element``, of ``MAIL_MERGE_SOURCES``, if it names a mail merge's source.

    Word connects to it when the document opens (``w:connectString``, an
    OLE DB connection string; ``w:query``, the file or table it reads;
    ``w:dataSource``, ``w:headerSource``, and ``w:odso``'s ``w:udl`` and
    ``w:src``), as it would to an outside relationship's target, which is
    refused. A mail merge that names none (begun, no recipients chosen)
    passes, and so does an element of them left empty.

    Raises:
        FileRefused: It names one.
    """
    if any(str(value).strip() for value in element.attrib.values()) and any(
        _local(each, WORDML) == MAIL_MERGE for each in element.iterancestors()
    ):
        raise FileRefused(EXTERNAL)


type _Instruction = list[tuple[str, bool]]
"""A field's instruction as read: each piece of text, and whether it is deleted."""


@dataclass(slots=True)
class _Fields:
    """The Word fields of a part, and its mail merge, read one element at a time."""

    open: list[_Instruction] = field(default_factory=list)
    """The instructions of the fields begun and not yet separated or ended."""

    def read(self, element: Any) -> None:  # noqa: ANN401 - an lxml element.
        """Note what ``element`` adds to a field; refuse a field that is.

        A tracked deletion of an instruction (``w:delInstrText``) is read
        too: the instruction is checked with it, as rejecting the change
        leaves it, and without it, as accepting the change leaves it.
        Instruction text is read only in a field's instruction, between its
        ``begin`` and its ``separate`` or ``end``: no writer puts it in a
        result or outside any field, and a reader that took it for an
        instruction there would run it.

        Raises:
            FileRefused: A field runs a program or pulls content in, or its
                instruction starts with another field, which hides its name,
                as instruction text outside an instruction does; or a mail
                merge names its data source (``_check_mail_merge``).
        """
        local = _local(element, WORDML)
        if local == "fldSimple":
            for name, value in element.attrib.items():
                if str(name).endswith("}instr"):
                    _check_field(str(value))
        elif local in MAIL_MERGE_SOURCES:
            _check_mail_merge(element)
        elif local in INSTRUCTIONS:
            if not self.open or self.open[-1][:1] == [(RESULT, False)]:
                raise FileRefused(ACTIONS)  # In a result, or in no field.
            self.open[-1].append((element.text or "", local == "delInstrText"))
        elif local == "fldChar":
            mark = next(
                (
                    str(value)
                    for name, value in element.attrib.items()
                    if str(name).endswith("}fldCharType")
                ),
                "",
            )
            if mark == "begin":
                if self.open and not _kept(self.open[-1]).strip():
                    raise FileRefused(ACTIONS)  # { {QUOTE 68 68 69 ...} ... }
                self.open.append([])
            elif mark in {"separate", "end"} and self.open:
                _check_instruction(self.open.pop())
                if mark == "separate":  # The result's own fields, until end.
                    self.open.append([(RESULT, False)])

    def close(self) -> None:
        """Check the fields the part began and never separated nor ended.

        A reader may still run one: its instruction runs to the part's end.

        Raises:
            FileRefused: One runs a program or pulls content in.
        """
        while self.open:
            _check_instruction(self.open.pop())


def _kept(instruction: _Instruction) -> str:
    """``instruction`` as accepting its tracked deletions leaves it."""
    return "".join(text for text, deleted in instruction if not deleted)


def _check_instruction(instruction: _Instruction) -> None:
    """Refuse a field whose instruction, with or without its deletions, is refused.

    Raises:
        FileRefused: It runs a program or pulls content in.
    """
    _check_field("".join(text for text, _ in instruction))
    _check_field(_kept(instruction))


def _check_field(instruction: str) -> None:
    r"""Refuse a field instruction that runs a program or pulls content in.

    A ``HYPERLINK`` field's target is held to what a hyperlink's
    relationship may name: a web page or a mail address, never a file or a
    share. The name is read as Word and LibreOffice read it, in any case:
    past white space, invisible marks, backslashes and quotes, straight or
    curly (``\INCLUDEPICTURE``, ``"INCLUDETEXT"``); a quote that closes a
    quoted name is no argument.

    Raises:
        FileRefused: It does, or it links to something else.
    """
    found = FIELD_NAME.match(instruction)
    if found is None:
        return
    name = IGNORED.sub("", found[2]).upper()
    if message := OFFICE_FIELDS.get(name):
        raise FileRefused(message)
    if name == "HYPERLINK":
        arguments = instruction[found.end() :]
        if set(found[1]) & set(FIELD_QUOTES) and arguments[:1] in FIELD_QUOTES:
            arguments = arguments[1:]
        target = _hyperlink_target(arguments)
        if target is not None:
            _check_link(target)


def _hyperlink_target(arguments: str) -> str | None:
    r"""The target ``HYPERLINK``'s ``arguments`` name; None for an anchor alone.

    Its first argument that is neither a switch (``\o``, a backslash and
    one character) nor a switch's own (``\l "anchor"``, ``\o "tip"``,
    ``\t "frame"``, ``\* MERGEFORMAT``), quoted or not; a backslash in
    quotes escapes the character after it. A share (``\\host\share``) is
    no switch.
    """
    skip = False
    for found in FIELD_ARGUMENT.finditer(arguments):
        quoted, bare = found[1], found[2]
        if bare is not None and FIELD_SWITCH.fullmatch(bare):
            skip = bare[1:].lower() in HYPERLINK_SWITCHES
            continue
        if skip:
            skip = False
            continue
        return re.sub(r"\\(.)", r"\1", quoted) if quoted is not None else bare
    return None


# A process of its own ----------------------------------------------------------------


BOOTSTRAP: Final = (
    "import json,os,sys\n"
    "config=json.loads(sys.stdin.buffer.readline())\n"
    "sys.path[:0]=config['path']\n"
    "answer=os.fdopen(os.dup(1),'wb')\n"
    "os.dup2(2,1)\n"
    "from domainkit.inspection import _serve\n"
    "_serve(config,sys.stdin.buffer,answer)\n"
)
"""What a check's process runs (``python -I -X faulthandler -c``): the parent's
path, then the check. What the check prints goes to standard error, never
into its answer, and so does the traceback of a crash."""
ENVIRONMENT: Final = frozenset(
    {"PATH", "LANG", "LANGUAGE", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT"}
)
"""What a check's process gets of the parent's environment, with each
``LC_*``: never the application's settings or secrets. ``-I`` ignores the
``PYTHON*`` ones; Windows needs ``SYSTEMROOT`` to start Python."""
MAX_ANSWER: Final = 64 * 1024
"""The most bytes of a check's answer the parent reads."""
MAX_SAID: Final = 4 * 1024
"""The most bytes of a check's standard error the parent keeps, its last, to log."""
OOM_SCORE: Final = "/proc/self/oom_score_adj"
"""Where Linux reads whom its out-of-memory killer ends first (1000: this one)."""
CODE: Final = re.compile(r"[a-z][a-z0-9_]{0,63}")
"""A problem code a check may answer with."""
MAX_MESSAGE: Final = 500
"""The most characters the parent keeps of a check's message, or of a text it names."""
MAX_NAME: Final = 100
"""The most characters the parent keeps of the name of what a check raised."""
HIDDEN: Final = frozenset({"Cc", "Cf"})
"""Unicode's control and format characters (a right-to-left override): dropped
from a text a check's process sends, but for white space, which is a space."""
LOOKUPS: Final[dict[str, tuple[Callable[..., LazyString], tuple[type, ...]]]] = {
    "gettext": (gettext_lazy, (str,)),
    "ngettext": (ngettext_lazy, (str, str, int)),
    "pgettext": (pgettext_lazy, (str, str)),
}
"""The lookups a check's lazy refusal may name (``LazyString.source``), what
makes each again in the parent, and the types of its arguments."""
MAX_COUNT: Final = 2**64 - 1
"""The largest count a refusal's ``ngettext`` may name: C's ``unsigned long``."""
BUSY: Final = "Uploads cannot be checked now; try again later."
TOO_LONG: Final = "The file took too long to check."
TOO_MUCH: Final = "The file needed too much memory to check."

logger = logging.getLogger(__name__)

_running = 0
"""The checks' processes running now, in this process, on any event loop."""
_running_lock = threading.Lock()


async def run_checks(
    checks: Sequence[Callable[[IO[bytes]], None] | None],
    file: IO[bytes],
    *,
    processes: int,
    memory: int,
    seconds: float,
) -> int:
    """Run ``checks`` on ``file`` in a process of their own; the first that took it.

    The process is handed ``file`` from its start to its end, read in a
    thread, and the checks are tried in order on all of it, as
    ``save_upload`` tries the types of a file: one that raises
    ``NotOfType`` passes it to the next, and None takes it unchecked.
    The process gets ``memory`` bytes of address space and ``seconds`` of
    CPU from the system (``RLIMIT_AS``, ``RLIMIT_CPU``, where there are
    such limits; not on Windows), and is killed past ``seconds`` of wall
    clock. It gets none of this process's environment but ``PATH``, the
    locale and the temporary directory, and a session of its own. At most
    ``processes`` run at once in this process; a slot is freed only once
    its process has exited, a request cancelled meanwhile included. Each
    check must pickle, and be importable by the process: a function at
    the top level of a module that is not ``__main__``, or an object of a
    class that is.

    Raises:
        FileRefused: A check refused the file (a lazy message is made
            again here, from the lookup its process named), or its process
            was stopped: past its clock or CPU (``unreadable_file``, too
            long), out of memory as it said (too much), or by another
            signal, logged (the file could not be read).
        NotOfType: No check took it.
        ServiceBusy: ``processes`` checks run already (503).
        ImproperlyConfigured: A check raised it in its process: its
            library is not installed, or it read the settings, which the
            process has not. Logged with where it was raised.
        RuntimeError: A check failed otherwise, as a bug does, or its
            process ended without an answer; logged with what it wrote to
            standard error.
    """
    global _running  # The count every event loop of the process shares.
    with _running_lock:
        if _running >= processes:
            raise ServiceBusy(BUSY)
        _running += 1
    try:
        return await _in_a_process(list(checks), file, memory, seconds)
    finally:
        with _running_lock:
            _running -= 1


def _child_path(path: Iterable[object]) -> list[str]:
    """``path`` (``sys.path``) as text, for a check's process.

    Python lets ``sys.path`` hold anything. A ``Path`` is handed over as
    text: handed as it was, it made every checked upload a 500. An entry
    that is no path at all is left out.
    """
    return [os.fspath(each) for each in path if isinstance(each, str | os.PathLike)]


async def _in_a_process(
    checks: list[Callable[[IO[bytes]], None] | None],
    file: IO[bytes],
    memory: int,
    seconds: float,
) -> int:
    """Start the process, hand it the checks and the file, read its answer.

    The process has exited when this returns or raises, cancelled or not.
    """
    config = {"path": _child_path(sys.path), "memory": memory, "seconds": seconds}
    request = pickle.dumps(checks)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-X",
        "faulthandler",
        "-c",
        BOOTSTRAP,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_environment(),
        start_new_session=True,  # Not the parent's group: no signal meant for it.
    )
    said = bytearray()
    errors = asyncio.ensure_future(_tail(process, said))
    clock = asyncio.timeout(seconds)
    answer = b""
    try:
        async with clock:
            await _hand(process, json.dumps(config).encode() + b"\n", request, file)
            answer = await _answer(process)
            await process.wait()
    except TimeoutError:
        pass  # The clock's: ``expired`` says so below.
    finally:
        try:
            await _ended(process)
            await asyncio.wait({errors}, timeout=1.0)  # Its end closes as it exits.
        finally:
            errors.cancel()
    if clock.expired():
        logger.warning(
            "A check of an upload ran past %s seconds; it was killed.", seconds
        )
        raise FileRefused(TOO_LONG, code=UNREADABLE)
    returncode = process.returncode
    assert returncode is not None  # noqa: S101 - it has exited.
    return _outcome(answer, returncode, bytes(said), len(checks))


def _environment() -> dict[str, str]:
    """What a check's process gets of this environment: no settings, no secrets."""
    return {
        name: value
        for name, value in os.environ.items()
        if name in ENVIRONMENT or name.startswith("LC_")
    }


async def _hand(
    process: asyncio.subprocess.Process, config: bytes, request: bytes, file: IO[bytes]
) -> None:
    """Write the configuration, the request, and the file to its end to the process.

    The file is read in a thread: it may be on disk. A process that
    stopped reading (it refused at once, or a limit ended it) is not
    written to further.
    """
    writer = process.stdin
    assert writer is not None  # noqa: S101 - made with a pipe.
    try:
        writer.write(config + struct.pack(">Q", len(request)) + request)
        await asyncio.to_thread(file.seek, 0)
        while chunk := await asyncio.to_thread(file.read, CHUNK):
            writer.write(chunk)
            await writer.drain()
        writer.close()
    except (BrokenPipeError, ConnectionResetError):
        return


async def _answer(process: asyncio.subprocess.Process) -> bytes:
    """The process's answer, at most ``MAX_ANSWER`` bytes."""
    reader = process.stdout
    assert reader is not None  # noqa: S101 - made with a pipe.
    answer = b""
    while len(answer) <= MAX_ANSWER and (chunk := await reader.read(CHUNK)):
        answer += chunk
    return answer


async def _tail(process: asyncio.subprocess.Process, said: bytearray) -> None:
    """Keep the last ``MAX_SAID`` bytes the process writes to standard error."""
    reader = process.stderr
    assert reader is not None  # noqa: S101 - made with a pipe.
    while chunk := await reader.read(CHUNK):
        said += chunk
        del said[:-MAX_SAID]


async def _ended(process: asyncio.subprocess.Process) -> None:
    """Kill the process if it still runs, and wait until it has exited.

    A cancellation while it is killed waits for it all the same, then is
    raised again.
    """
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
    waiting = asyncio.ensure_future(process.wait())
    cancelled = False
    while not waiting.done():
        try:
            await asyncio.shield(waiting)
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError


def _outcome(answer: bytes, returncode: int, said: bytes, count: int) -> int:
    """Which check took the file, from the process's answer, or how it ended.

    An answer is a JSON object, read as data (``_verdict``). A process
    that gave none ended by a signal or on its own. The system's CPU
    limit ends it with ``SIGXCPU``: too long. Another signal says no more
    than that it crashed: a failed allocation under ``RLIMIT_AS`` may
    end a library that way, and so may a bug, and the out-of-memory
    killer's ``SIGKILL`` is no one else's to tell apart. The file could
    not be read, then, and the signal is logged. A process that exited
    without an answer failed: its import, or a bug.

    Raises:
        FileRefused: A check refused it, or a signal ended the process.
        NotOfType: No check took it.
        ImproperlyConfigured: A check raised it in its process; logged.
        RuntimeError: A check failed, or the process gave no answer.
    """
    tail = said.decode(errors="replace")
    try:
        found = json.loads(answer)
    except (ValueError, RecursionError):
        found = None
    if isinstance(found, dict):
        return _verdict(found, count, tail)
    if returncode < 0:
        try:
            name = signal.Signals(-returncode).name
        except ValueError:
            name = f"signal {-returncode}"
        logger.warning("A check of an upload was ended by %s: %s", name, tail)
        raise FileRefused(TOO_LONG if name == "SIGXCPU" else DAMAGED, code=UNREADABLE)
    logger.error(
        "A check of an upload ended without an answer (exit status %s): %s",
        returncode,
        tail,
    )
    raise RuntimeError(
        f"A check of an upload ended without an answer (exit status {returncode})."
    )


def _verdict(found: dict[str, Any], count: int, tail: str) -> int:
    """Which check took the file, from the process's answer; else raise.

    The answer is JSON of a few known shapes, read as data: the process
    read an untrusted file, and could say anything. Each text in it is
    UTF-8 on one line (``_shown``), or the answer is of no known shape.

    Raises:
        FileRefused: A check refused it, with text or a lookup's lazy
            string (``_lazy``), or the answer is of no known shape.
        NotOfType: No check took it.
        ImproperlyConfigured: A check raised it in its process: its
            library is not installed, or it read the settings, which the
            process has not. Worded as the process's, and logged with
            ``tail``, the end of what the process wrote to standard error.
        RuntimeError: A check failed otherwise; logged with ``tail``.
    """
    took = found.get("took")
    if isinstance(took, int) and 0 <= took < count:
        return took
    refused = found.get("refused")
    message = _shown(refused) if isinstance(refused, str) else _lazy(refused)
    if message is not None:
        code = found.get("code")
        valid = isinstance(code, str) and CODE.fullmatch(code)
        raise FileRefused(message, code=code if valid else UNSAFE)  # type: ignore[arg-type]
    if found.get("none") is True:
        raise NotOfType
    missing = found.get("improperly")
    if isinstance(missing, str) and (said := _shown(missing)) is not None:
        logger.error("A check of an upload raised ImproperlyConfigured: %s", tail)
        raise ImproperlyConfigured(f"A check of an upload, in its process: {said}")
    failed = found.get("failed")
    if isinstance(failed, str) and (name := _shown(failed, MAX_NAME)) is not None:
        logger.error("A check of an upload failed in its process: %s", tail)
        raise RuntimeError(f"A check of an upload failed in its process: {name}.")
    raise FileRefused(DAMAGED, code=UNREADABLE)


def _shown(text: str, limit: int = MAX_MESSAGE) -> str | None:
    """``text`` from a check's process, cut to ``limit``, on one line; None if not text.

    JSON lets a lone surrogate through (an escaped ``D800``), which no body
    or log encodes: a text that does not encode as UTF-8 is of no known
    shape. Only what is kept of it counts. White space becomes a space,
    and a control or format character (``HIDDEN``) is dropped, so that a
    refusal is one line in a log, shown as it reads.
    """
    kept = text[:limit]
    try:
        kept.encode()
    except UnicodeEncodeError:
        return None
    return "".join(
        " " if character.isspace() else character
        for character in kept
        if character.isspace() or unicodedata.category(character) not in HIDDEN
    )


def _lazy(named: object) -> LazyString | None:
    """The lazy string a process's refusal names, or None if it names none.

    ``{"lookup": "ngettext", "arguments": ["A page.", "Pages.", 3]}``, and
    nothing else: a lookup of ``LOOKUPS``, with as many arguments as it
    takes, each of its exact type (a count is not a boolean). A text is
    read as a plain message is (``_shown``); a count is from 0 to
    ``MAX_COUNT``. The process read an untrusted file: it may name texts
    to look up, never code to run.
    """
    if not isinstance(named, dict) or named.keys() != {"lookup", "arguments"}:
        return None
    lookup, arguments = named["lookup"], named["arguments"]
    known = LOOKUPS.get(lookup) if isinstance(lookup, str) else None
    if known is None or not isinstance(arguments, list):
        return None
    make, types = known
    if [type(value) for value in arguments] != list(types) or any(
        isinstance(value, int) and not 0 <= value <= MAX_COUNT for value in arguments
    ):
        return None
    shown = [_shown(value) if isinstance(value, str) else value for value in arguments]
    return None if None in shown else make(*shown)


def _serve(config: dict[str, Any], source: IO[bytes], sink: IO[bytes]) -> None:
    """The check's process: limit itself, read the request and the file, answer.

    The request comes from the parent, which is trusted, pickled; the
    file is the rest of ``source``. The answer goes back as JSON, always:
    whatever a check raises, ``SystemExit`` too, is told to the parent,
    and its traceback written to standard error, which the parent logs.
    """
    _limit(int(config["memory"]), float(config["seconds"]))
    try:
        (length,) = struct.unpack(">Q", source.read(8))
        checks = pickle.loads(source.read(length))  # noqa: S301 - the parent's.
        answer = json.dumps(_checked(checks, source.read()), default=str)
    except MemoryError:
        answer = json.dumps({"refused": TOO_MUCH, "code": UNREADABLE})
    except BaseException as exc:  # noqa: BLE001 - told to the parent, which raises it.
        traceback.print_exc()
        answer = json.dumps({"failed": type(exc).__name__})
    sink.write(answer.encode() + b"\n")
    sink.flush()


def _checked(
    checks: list[Callable[[IO[bytes]], None] | None], data: bytes
) -> dict[str, Any]:
    """The verdict of ``checks`` on ``data``, as the parent reads it."""
    try:
        for index, check in enumerate(checks):
            if check is None:
                return {"took": index}
            try:
                check(io.BytesIO(data))
            except NotOfType:
                continue
            return {"took": index}
    except FileRefused as refused:
        return {"refused": _named(refused.message), "code": refused.code}
    except ImproperlyConfigured as missing:
        traceback.print_exc()  # Where it was raised, which the parent logs.
        return {"improperly": str(missing)}
    return {"none": True}


def _named(message: object) -> object:
    """A refusal's message as the parent reads it: text, or a lazy string's lookup.

    The process has no settings to make a lazy string text: it names the
    lookup and its arguments (``LazyString.source``), and the parent makes
    the string again (``_lazy``). Any other message is made text here.
    """
    if isinstance(message, LazyString) and (source := message.source()) is not None:
        lookup, arguments = source
        return {"lookup": lookup, "arguments": arguments}
    return str(message)


def _limit(memory: int, seconds: float) -> None:
    """Hold this process to ``memory`` bytes and ``seconds`` of CPU, where it can be.

    On Linux it also asks to be the first the out-of-memory killer ends.
    Windows has no such limits: the parent's clock alone ends a check
    there. A limit the system will not lower to (macOS keeps its own
    address space) is left as it is.
    """
    with contextlib.suppress(OSError), open(OOM_SCORE, "w") as score:  # noqa: PTH123
        score.write("1000")
    try:
        import resource
    except ImportError:
        return
    cpu = math.ceil(seconds)
    for kind, soft, hard in (
        (resource.RLIMIT_AS, memory, memory),
        (resource.RLIMIT_CPU, cpu, cpu + 1),
    ):
        with contextlib.suppress(OSError, ValueError):
            resource.setrlimit(kind, (soft, hard))
