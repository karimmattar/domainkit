"""Rendered pages laid over a PDF's own, and PDFs joined (``domainkit[documents]``).

An overlay is made for the page as it is shown: its size is the page's
crop box, turned by the page's rotation (``page_sizes`` gives each), and
its origin the shown page's corner. A browser renders it, from HTML with
an ``@page`` rule of that size, so its text is shaped and laid out as
any page's (Arabic joined, right to left): pypdf draws no text, it moves
the overlay's drawing onto the page. ``overlay_pdf`` turns and moves
each overlay into its page's own coordinates, so a rotated page, or a
crop box away from the origin, shifts nothing. The page's own content is
left as it was, in its own graphics state, and the overlay drawn over it,
clipped to the overlay's box, as a form XObject with its own resources
(since 3.1), so that the page's content never draws with them. The
page's content is written back deflated.

What a PDF decodes is bounded by ``max_decoded``: its object streams
(where its objects are kept compressed), and the content of the pages
laid over and of their overlays, in all. Each is decoded before it is
used, under pypdf's limits lowered for the call, so a stream stops
decoding where the budget ends: a page of a few kilobytes that would
inflate to hundreds of megabytes is refused, not decoded. pypdf's
limits are set for the call only, in its context (a ``ContextVar``):
other threads, and the code around the call, keep theirs, and the call
never raises them.

pypdf bounds what deflate, LZW, run-length, and Brotli decode to, not
ASCII85 or ASCIIHex, and it decodes all but deflate and Brotli in
Python, at up to a hundred bytes of memory a byte they read, and up to
0.6 seconds a megabyte (``IN_PYTHON``). So a stream's filters are read
before it is decoded (``filters_refused``): only those of ``FILTERS``,
one decoded in Python at most, first, and no predictor (one is for
images and cross-reference streams). Anything else is refused, never
decoded: an ASCII85 stage after deflate, as one test PDF had, would
turn 31 KB into gigabytes. What the streams decoded in Python store is
counted too, ``max_decoded / IN_PYTHON_SHARE`` in all, and of LZW, whose
clear codes cost pypdf 11 seconds a megabyte, ``max_decoded / LZW_SHARE``.

A file is opened by ``bounded_reader``: pypdf's reader, counting the
cross-reference sections where pypdf reads them, ``XREF_SECTIONS`` at
most, and the searches of the whole file for an object its table lacks,
``SEARCHES`` at most; refusing to rebuild the table of a damaged file,
which would decode every object stream unchecked; and refusing to
decode an object stream ``DecodeBudget`` has not. The sections' streams list
``max_decoded / 512`` entries in all (``XREF_ENTRIES`` at least), and
each decodes to ``XREF_ENTRY_BYTES`` an entry at most. pypdf parses the overlay's
drawing into operators, at far more than its bytes, and that is not
counted: the overlay is the renderer's output from the project's HTML,
never a PDF a person sent.

The policy (``FILTERS``, ``filters_refused``, ``DecodeBudget``,
``bounded_reader`` and their bounds) lives in ``domainkit.inspection``,
which ``PdfCheck`` reads uploads with too (ADR 0175, ADR 0176).
"""

import io
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from domainkit.documents.base import DocumentError, missing
from domainkit.inspection import XREF_ENTRIES, XREF_ENTRY_BYTES, DecodeBudget
from domainkit.inspection import Tally as Tally
from domainkit.inspection import bounded_reader as bounded_reader

MiB: Final = 1024 * 1024

MISFIT: Final = 2.0
"""Points an overlay may differ from its page's shown size, either way (0.7 mm):
a browser rounds a page's size."""
MAX_LINKS: Final = 10_000
"""The most annotations ``link_rectangles`` reads in a document."""
MAX_DECODED: Final = 32 * MiB
"""The bytes a call decodes by default: object streams and the pages' content."""
type Matrix = tuple[float, float, float, float, float, float]
"""A PDF transformation ``[a b c d e f]``: x' = a x + c y + e, y' = b x + d y + f."""


def page_sizes(
    pdf: bytes, *, max_decoded: int = MAX_DECODED
) -> list[tuple[float, float]]:
    """Each page's width and height as it is shown, in points (1/72 inch).

    The size of its crop box (within its media box), turned by its rotation:
    a portrait page rotated 90 degrees is shown, and measured, as landscape.
    Its object streams decode to ``max_decoded`` bytes at most, in all.

    Raises:
        ImportError: ``domainkit[documents]`` is not installed.
        ValueError: ``max_decoded`` is not more than 0.
        DocumentError: It is not a PDF pypdf reads, it is encrypted, or it
            decodes past ``max_decoded``.
    """
    pypdf = _pypdf()
    budget = DecodeBudget(
        pypdf,
        max_decoded,
        "The document decodes",
        refuse=DocumentError,
        xref_entries=XREF_ENTRIES,
    )
    with budget.limited():
        reader = _reader(pypdf, pdf, "The document", budget)
        return [_shown(page)[1:] for page in reader.pages]


@dataclass(frozen=True, slots=True)
class LinkArea:
    """Where a link's area lies on a page as it is shown (``link_rectangles``).

    ``page`` counts from 0; ``left``, ``top``, ``right``, and ``bottom`` are
    fractions of the shown page's width and height, from its top-left
    corner, as an overlay rendered at its size (``page_sizes``) places a box.
    """

    uri: str
    page: int
    left: float
    top: float
    right: float
    bottom: float


def link_rectangles(
    pdf: bytes, prefix: str, *, max_decoded: int = MAX_DECODED
) -> list[LinkArea]:
    """Where the links of ``pdf`` to URIs under ``prefix`` lie (since 3.2).

    Rendered from a Word document filled with ``fill_docx(linked=...)``, or
    HTML with ``<a href>``, each link becomes an annotation whose rectangle
    covers its text as laid out: where a value landed, a signature's spot
    in flowing text, which reading the text back cannot tell (user report
    U20). A link laid over several lines gives an area for each, from its
    ``QuadPoints``; else its ``Rect``. In page order, then each page's
    order. Drop the links once read: ``join_pdfs(annotations="drop")``.
    Its object streams decode to ``max_decoded`` bytes at most, in all;
    ``MAX_LINKS`` annotations are read at most.

    Raises:
        ImportError: ``domainkit[documents]`` is not installed.
        ValueError: ``prefix`` is empty, or ``max_decoded`` is not more than 0.
        DocumentError: It is not a PDF pypdf reads, it is encrypted, it
            decodes past ``max_decoded``, or it holds more than ``MAX_LINKS``
            annotations.
    """
    if not prefix:
        raise ValueError("link_rectangles takes the start of the URIs to find.")
    pypdf = _pypdf()
    budget = DecodeBudget(
        pypdf,
        max_decoded,
        "The document decodes",
        refuse=DocumentError,
        xref_entries=XREF_ENTRIES,
    )
    found: list[LinkArea] = []
    read = 0
    with budget.limited():
        reader = _reader(pypdf, pdf, "The document", budget)
        try:
            for index, page in enumerate(reader.pages):
                to_shown, width, height = _shown(page)
                for annotation in _object(page.get("/Annots")) or ():
                    read += 1
                    if read > MAX_LINKS:
                        raise DocumentError(
                            f"The document holds more than {MAX_LINKS} annotations."
                        )
                    uri = _link_uri(_object(annotation))
                    if uri is None or not uri.startswith(prefix):
                        continue
                    found.extend(
                        _area(uri, index, box, to_shown, width, height)
                        for box in _boxes(_object(annotation))
                    )
        except DocumentError:
            raise
        except Exception as exc:  # noqa: BLE001 - pypdf raises many kinds on a bad page.
            budget.refuse_tallied()
            raise DocumentError(
                f"The document's links could not be read ({type(exc).__name__})."
            ) from None
        budget.refuse_tallied()
    return found


def _link_uri(annotation: Any) -> str | None:  # noqa: ANN401 - pypdf's types.
    """The URI a link annotation opens, if it is one."""
    if not hasattr(annotation, "get") or annotation.get("/Subtype") != "/Link":
        return None
    action = _object(annotation.get("/A"))
    if not hasattr(action, "get") or action.get("/S") != "/URI":
        return None
    uri = _object(action.get("/URI"))
    if isinstance(uri, bytes):
        return uri.decode("latin-1")
    return uri if isinstance(uri, str) else None


def _boxes(annotation: Any) -> list[tuple[float, float, float, float]]:  # noqa: ANN401
    """An annotation's areas: each quadrilateral's bounds, else its rectangle's."""
    quads = _object(annotation.get("/QuadPoints"))
    numbers = [float(_object(each)) for each in quads] if quads else []
    if numbers and len(numbers) % 8 == 0:
        boxes = []
        for start in range(0, len(numbers), 8):
            xs = numbers[start : start + 8 : 2]
            ys = numbers[start + 1 : start + 8 : 2]
            boxes.append((min(xs), min(ys), max(xs), max(ys)))
        return boxes
    return [_corners([_object(each) for each in _object(annotation["/Rect"])])]


def _area(
    uri: str,
    page: int,
    box: tuple[float, float, float, float],
    to_shown: Matrix,
    width: float,
    height: float,
) -> LinkArea:
    """``box``, in the page's own coordinates, as fractions of the shown page."""
    a, b, c, d, e, f = to_shown
    x0, y0, x1, y1 = box
    points = [
        (a * x + c * y + e, b * x + d * y + f) for x in (x0, x1) for y in (y0, y1)
    ]
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    return LinkArea(
        uri=uri,
        page=page,
        left=min(xs) / width,
        top=1 - max(ys) / height,
        right=max(xs) / width,
        bottom=1 - min(ys) / height,
    )


def overlay_pdf(
    document: bytes,
    overlay: bytes | Mapping[int, bytes],
    *,
    max_decoded: int = MAX_DECODED,
    annotations: Literal["keep", "drop"] = "keep",
) -> bytes:
    """``document`` with overlays drawn over its pages.

    ``overlay`` is a PDF whose page *i* goes over the document's page *i*,
    with as many pages; or a mapping of page indexes (0 for the first) to
    PDFs of one page each, for the pages that have one. Each overlay page
    is the size of its page as shown (``page_sizes``), within ``MISFIT``
    points, and is laid with its top-left corner on the shown page's.

    ``max_decoded`` bounds the bytes decoded, in all: the object streams
    of the document and of the overlays, and the content of the pages laid
    over and of their overlays. The default holds a contract of hundreds
    of pages; a drawing or a map of many megabytes a page may need more.
    The work is CPU-bound: in async code, run it in a thread.

    A reader draws a page's annotations over its content (ISO 32000-1,
    12.5), the overlay included: a white square, or a form field's white
    box, covers what the overlay laid. ``annotations="drop"`` (since 2.11)
    drops the annotations of the pages laid over, and the document's
    form (its fields are annotations of its pages, which a reader may draw
    again): what the overlay laid is what is shown. ``"keep"``, the
    default, keeps them, links included.

    Raises:
        ImportError: ``domainkit[documents]`` is not installed.
        ValueError: ``max_decoded`` is not more than 0, or ``annotations``
            is neither ``"keep"`` nor ``"drop"``.
        DocumentError: A PDF cannot be read or is encrypted, the pages do
            not match, an overlay is not the size of its page, or the PDFs
            decode past ``max_decoded``.
    """
    if annotations not in {"keep", "drop"}:
        raise ValueError(f'annotations is "keep" or "drop", not {annotations!r}.')
    pypdf = _pypdf()
    budget = DecodeBudget(
        pypdf,
        max_decoded,
        "The document and its overlays decode",
        refuse=DocumentError,
        xref_entries=XREF_ENTRIES,
    )
    with budget.limited():
        reader = _reader(pypdf, document, "The document", budget)
        count = len(reader.pages)
        if isinstance(overlay, Mapping):
            layers = {}
            for index, data in overlay.items():
                if not 0 <= index < count:
                    raise DocumentError(
                        f"The document has {count} pages: there is no page index "
                        f"{index}."
                    )
                pages = _reader(
                    pypdf, data, f"The overlay of page index {index}", budget
                ).pages
                if len(pages) != 1:
                    raise DocumentError(
                        f"The overlay of page index {index} has {len(pages)} pages, "
                        "not one."
                    )
                layers[index] = pages[0]
        else:
            pages = _reader(pypdf, overlay, "The overlay", budget).pages
            if len(pages) != count:
                raise DocumentError(
                    f"The overlay has {len(pages)} pages and the document {count}: "
                    "give one overlay page for each page, or a mapping of pages."
                )
            layers = dict(enumerate(pages))
        try:
            writer = pypdf.PdfWriter(clone_from=reader)
            for index, layer in sorted(layers.items()):
                page = writer.pages[index]
                for each in (page, layer):
                    if _malformed(pypdf, each):
                        raise DocumentError(
                            "The pages could not be laid over: a page's content "
                            "is not a stream, or its resources not a dictionary."
                        )
                budget.spend_contents(page)
                budget.spend_contents(layer)
                _inherit_null_resources(pypdf, page)
                placement = pypdf.Transformation(_placement(page, layer, index))
                page.merge_transformed_page(_as_form(pypdf, writer, layer), placement)
                page.compress_content_streams()
                if annotations == "drop":
                    page.pop("/Annots", None)
            if annotations == "drop":
                writer.root_object.pop("/AcroForm", None)
            out = io.BytesIO()
            writer.write(out)
        except DocumentError:
            raise
        except Exception as exc:  # noqa: BLE001 - pypdf raises many kinds on a bad page.
            budget.refuse_tallied()  # What stopped pypdf, if it was.
            raise DocumentError(
                f"The pages could not be laid over ({type(exc).__name__})."
            ) from None
        budget.refuse_tallied()  # What pypdf went on past.
        return out.getvalue()


def _as_form(pypdf: Any, writer: Any, layer: Any) -> Any:  # noqa: ANN401 - pypdf's.
    """``layer`` as a page that draws one form XObject: its own drawing.

    The form holds the overlay's content with its own resources, under a
    name no one can guess (``DkOverlay`` and 16 random hex digits), so the
    page laid over never takes them for its own: a page whose content
    names a font it never defines (``/F1``, without ``/Resources``) drew
    its text in the overlay's ``/F1`` when the two were merged (since 3.1,
    user report U12). The page keeps the layer's boxes, by which it is
    placed and clipped, and its annotations.
    """
    generic = pypdf.generic
    name = generic.NameObject(f"/DkOverlay{secrets.token_hex(8)}")
    contents = layer.get_contents()
    drawing = generic.DecodedStreamObject()
    drawing.set_data(b"" if contents is None else contents.get_data())
    form = drawing.flate_encode()  # Keeps /Filter alone: the rest is set after.
    form.update(
        {
            generic.NameObject("/Type"): generic.NameObject("/XObject"),
            generic.NameObject("/Subtype"): generic.NameObject("/Form"),
            generic.NameObject("/BBox"): generic.ArrayObject(
                generic.FloatObject(value) for value in layer.mediabox
            ),
            generic.NameObject("/Resources"): _resources(generic, layer).clone(writer),
        }
    )
    drawn = generic.DecodedStreamObject()
    drawn.set_data(f"{name} Do".encode())
    wrapper = pypdf.PageObject(writer)
    for key in ("/MediaBox", "/CropBox", "/Rotate", "/Annots"):
        if key in layer:
            wrapper[generic.NameObject(key)] = layer.raw_get(key)
    wrapper[generic.NameObject("/Resources")] = generic.DictionaryObject(
        {
            generic.NameObject("/XObject"): generic.DictionaryObject(
                {name: writer._add_object(form)}
            )
        }
    )
    wrapper[generic.NameObject("/Contents")] = writer._add_object(drawn)
    return wrapper


def _resources(generic: Any, page: Any) -> Any:  # noqa: ANN401 - pypdf's types.
    """``page``'s own resources (its document's objects), or none."""
    resources = _object(page.get("/Resources"))
    if resources is None or isinstance(resources, generic.NullObject):
        return generic.DictionaryObject()
    return resources


def _inherit_null_resources(pypdf: Any, page: Any) -> None:  # noqa: ANN401 - pypdf's.
    """Give a page whose ``/Resources`` is null the resources it inherits, or none.

    ISO 32000-1 (7.3.9) reads a null entry as one left out, so the page
    inherits its ancestors' resources (7.7.3.4); pypdf reads them only for
    an entry left out (since 3.1, user report U12).
    """
    generic = pypdf.generic
    if "/Resources" not in page or not isinstance(
        _object(page.raw_get("/Resources")), generic.NullObject
    ):
        return
    node = _object(page.get("/Parent"))
    while isinstance(node, generic.DictionaryObject):
        found = node.raw_get("/Resources") if "/Resources" in node else None
        if found is not None and not isinstance(_object(found), generic.NullObject):
            page[generic.NameObject("/Resources")] = found
            return
        node = _object(node.get("/Parent"))
    del page["/Resources"]


def _malformed(pypdf: Any, page: Any) -> bool:  # noqa: ANN401 - pypdf's types.
    """Whether ``page``'s content or resources are not what ISO 32000-1 says.

    ``/Contents`` a stream, an array of streams (a null among them is
    none), or absent; ``/Resources`` a dictionary or absent (7.7.3.3), a
    null one being absent (7.3.9; since 3.1).
    pypdf 6 refused to lay over another; pypdf 7 lays it over without what
    it cannot read, so the page lost its own text, or drew it in the
    overlay's font (since 2.16, user report U12). ``PdfCheck`` refuses such
    a page at upload.
    """
    generic = pypdf.generic

    def absent(value: Any) -> bool:  # noqa: ANN401 - pypdf's types.
        return value is None or isinstance(value, generic.NullObject)

    contents = _object(dict.get(page, "/Contents"))
    if not absent(contents):
        streams = (
            list(list.__iter__(contents))
            if isinstance(contents, generic.ArrayObject)
            else [contents]
        )
        for each in map(_object, streams):
            if not absent(each) and not hasattr(each, "get_data"):
                return True
    resources = _object(dict.get(page, "/Resources"))
    return not absent(resources) and not isinstance(resources, generic.DictionaryObject)


def _object(value: Any) -> Any:  # noqa: ANN401 - pypdf's types.
    """``value``, or the object it refers to."""
    return value.get_object() if hasattr(value, "get_object") else value


def join_pdfs(
    *documents: bytes,
    max_decoded: int = MAX_DECODED,
    annotations: Literal["keep", "drop"] = "keep",
) -> bytes:
    """One PDF of the pages of ``documents``, in order (since 2.11).

    A contract's template rendered, then a signatures page rendered after
    it: one PDF of two renders. Each page is copied as it is, its content
    never decoded; each document's object streams decode under
    ``max_decoded``, in all, as ``overlay_pdf``'s do. The documents'
    outlines (bookmarks) are left out. ``annotations="drop"`` leaves out
    every page's annotations, and the forms, as ``overlay_pdf``'s does for
    the pages it lays over. The work is CPU-bound: in async code, run it in
    a thread.

    Raises:
        ImportError: ``domainkit[documents]`` is not installed.
        ValueError: No document is given, ``max_decoded`` is not more than
            0, or ``annotations`` is neither ``"keep"`` nor ``"drop"``.
        DocumentError: A document cannot be read or is encrypted, or they
            decode past ``max_decoded``.
    """
    if not documents:
        raise ValueError("join_pdfs takes one document or more.")
    if annotations not in {"keep", "drop"}:
        raise ValueError(f'annotations is "keep" or "drop", not {annotations!r}.')
    pypdf = _pypdf()
    budget = DecodeBudget(
        pypdf,
        max_decoded,
        "The documents decode",
        refuse=DocumentError,
        xref_entries=XREF_ENTRIES,
    )
    with budget.limited():
        readers = [
            _reader(pypdf, data, f"Document {number}", budget)
            for number, data in enumerate(documents, start=1)
        ]
        excluded = ("/Annots", "/B") if annotations == "drop" else ()
        try:
            writer = pypdf.PdfWriter()
            for reader in readers:
                writer.append(reader, import_outline=False, excluded_fields=excluded)
            if annotations == "drop":
                writer.root_object.pop("/AcroForm", None)
            out = io.BytesIO()
            writer.write(out)
        except DocumentError:
            raise
        except Exception as exc:  # noqa: BLE001 - pypdf raises many kinds on a bad page.
            budget.refuse_tallied()
            raise DocumentError(
                f"The documents could not be joined ({type(exc).__name__})."
            ) from None
        budget.refuse_tallied()
        return out.getvalue()


def _pypdf() -> Any:  # noqa: ANN401 - the module.
    """pypdf, imported when first needed.

    Raises:
        ImportError: ``domainkit[documents]`` is not installed.
    """
    try:
        import pypdf
    except ImportError as exc:
        raise missing("pypdf") from exc
    return pypdf


def _reader(pypdf: Any, data: bytes, what: str, budget: DecodeBudget) -> Any:  # noqa: ANN401 - pypdf's types.
    """A reader of ``data`` whose pages could be listed, its object streams decoded.

    Raises:
        DocumentError: pypdf cannot read it, it is encrypted, it chains more
            than ``XREF_SECTIONS`` cross-reference sections, its table would
            be rebuilt, or it decodes past what is left of ``budget``.
    """
    tally = Tally(what=what)
    budget.tallies.append(tally)
    try:
        # The cross-reference streams: their entries in all, each one's bytes.
        with budget.limited(budget.xref_entries * XREF_ENTRY_BYTES):
            reader = bounded_reader(pypdf)(
                data, tally=tally, xref_stream_maximum_entries=budget.xref_entries
            )
        budget.refuse_tallied()
        encrypted = reader.is_encrypted
        if not encrypted:
            budget.spend_objects(reader)
            len(reader.pages)  # Reads the page tree.
        budget.refuse_tallied()
    except DocumentError:
        raise
    except Exception as exc:  # noqa: BLE001 - pypdf raises many kinds on a bad file.
        budget.refuse_tallied()  # What stopped pypdf, if it was.
        limit = exc.__cause__  # pypdf wraps what stops it as it opens a file.
        if isinstance(limit, pypdf.errors.LimitReachedError):
            raise DocumentError(
                f"{what} is past a limit it is read within: {limit}"
            ) from None
        raise DocumentError(
            f"{what} is not a PDF that can be read ({type(exc).__name__})."
        ) from None
    if encrypted:
        raise DocumentError(f"{what} is encrypted.")
    return reader


def _placement(page: Any, layer: Any, index: int) -> Matrix:  # noqa: ANN401 - pypdf's types.
    """The transformation that lays ``layer`` over ``page``, both as shown.

    From the overlay's coordinates to its shown ones, up so that the two
    top edges meet, then from the page's shown coordinates to its own.

    Raises:
        DocumentError: The overlay is not the size of the shown page.
    """
    to_shown, width, height = _shown(page)
    layer_shown, layer_width, layer_height = _shown(layer)
    if abs(layer_width - width) > MISFIT or abs(layer_height - height) > MISFIT:
        raise DocumentError(
            f"Page index {index} is shown {width:g} by {height:g} points, and its "
            f"overlay is {layer_width:g} by {layer_height:g}: make the overlay "
            "the size of the page as shown (page_sizes)."
        )
    up: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, height - layer_height)
    return _then(_then(layer_shown, up), _inverse(to_shown))


def _shown(page: Any) -> tuple[Matrix, float, float]:  # noqa: ANN401 - pypdf's types.
    """How ``page`` is shown: a map of its coordinates to the shown ones, and its size.

    The shown page is the crop box within the media box, turned clockwise
    by ``/Rotate``; its origin is the shown bottom-left corner.

    Raises:
        DocumentError: Its rotation is not a multiple of 90 degrees.
    """
    left, bottom, right, top = _visible(page)
    width, height = right - left, top - bottom
    rotation = page.rotation % 360
    if rotation == 0:
        return (1.0, 0.0, 0.0, 1.0, -left, -bottom), width, height
    if rotation == 90:
        return (0.0, -1.0, 1.0, 0.0, -bottom, right), height, width
    if rotation == 180:
        return (-1.0, 0.0, 0.0, -1.0, right, top), width, height
    if rotation == 270:
        return (0.0, 1.0, -1.0, 0.0, top, -left), height, width
    raise DocumentError(
        f"A page is rotated {page.rotation} degrees: not a multiple of 90."
    )


def _visible(page: Any) -> tuple[float, float, float, float]:  # noqa: ANN401 - pypdf's types.
    """The part of ``page`` shown: its crop box within its media box, in order."""
    crop = _corners(page.cropbox)
    media = _corners(page.mediabox)
    return (
        max(crop[0], media[0]),
        max(crop[1], media[1]),
        min(crop[2], media[2]),
        min(crop[3], media[3]),
    )


def _corners(box: Any) -> tuple[float, float, float, float]:  # noqa: ANN401 - pypdf's types.
    """A box's left, bottom, right, and top, whichever corners it names."""
    x0, y0, x1, y1 = (float(value) for value in box)
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _then(first: Matrix, second: Matrix) -> Matrix:
    """The transformation that applies ``first``, then ``second``."""
    a1, b1, c1, d1, e1, f1 = first
    a2, b2, c2, d2, e2, f2 = second
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _inverse(matrix: Matrix) -> Matrix:
    """The transformation that undoes ``matrix`` (a rotation and a move)."""
    a, b, c, d, e, f = matrix
    det = a * d - b * c
    return (
        d / det,
        -b / det,
        -c / det,
        a / det,
        (c * f - d * e) / det,
        (b * e - a * f) / det,
    )
