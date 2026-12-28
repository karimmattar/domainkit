# Documents

Contracts, invoices, and certificates are documents a person reads and
signs. A service makes them from templates: a page of HTML, a Word
document with placeholders, or a PDF that text is laid over. Each step is
easy to get subtly wrong. Word splits a placeholder into pieces at will,
a rotated page moves every box, Arabic letters must be joined by a real
layout engine, and the renderer that prints a page will also fetch what
the page links. `domainkit.documents` does these steps. *New in 2.5.*

On this page you learn how to:

- configure the renderer, a Gotenberg server, and harden it;
- turn HTML and Word documents into PDFs;
- list and fill the placeholders of a Word document, or fill a draft,
  and bound the documents read at once;
- lay rendered text over the pages of a PDF, and join PDFs;
- clean rich text that a person wrote before it is rendered, or keep
  less of it;
- write documents in Arabic.

`fill_docx`, `placeholders`, `overlay_pdf`, `page_sizes`, `join_pdfs`,
and `clean_html` need the `documents` extra (pypdf, lxml, and nh3); the
renderer needs the `httpclient` extra. Each says which extra it needs
when it is missing:

```bash
pip install "domainkit[documents,httpclient]"
```

On free-threaded Python, the first call of `fill_docx` or `placeholders`
imports lxml, which turns the GIL back on for the rest of the process
([free-threaded Python](runtime.md#free-threaded-python)).

The decisions are in
[ADR 0168](adr/0168-render-documents-through-a-port-with-gotenberg-and-fill-them-locally.md),
[ADR 0176](adr/0176-bound-what-a-pdf-decodes-list-placeholders-fill-drafts-and-clean-less.md),
[ADR 0181](adr/0181-decide-a-body-limit-per-request-count-before-the-rules-hand-over-the-file-received-and-bound-the-xml-parsed.md),
and [ADR 0201](adr/0201-hold-the-word-documents-read-at-once-to-one-bound-per-process.md).

## A first example

The settings name the Gotenberg server:

```python
DOCUMENTS = {
    "RENDERER": {
        "URL": "https://gotenberg.internal:3000",
        "USERNAME": "shop",
        "PASSWORD": env.str("GOTENBERG_PASSWORD"),
    },
}
```

A use case fills a lease from a Word template, and converts it to PDF:

```python
from domainkit.documents import afill_docx, renderer


async def lease_pdf(template: bytes, tenant: str, rent: str) -> bytes:
    filled = await afill_docx(template, {"tenant": tenant, "monthly_rent": rent})
    return await renderer().office_to_pdf(filled, filename="lease.docx")
```

The template says `Rent of {{ monthly_rent }} is due from {{ tenant }}.`,
however Word stored it. A placeholder with no value, a value with no
placeholder, or a misspelled placeholder is refused with a
`PlaceholderError` that lists every problem at once. So no lease goes out
with `{{tenant}}` in it.

## The renderer

`renderer()` returns the renderer that `DOCUMENTS["RENDERER"]` names: a
`GotenbergRenderer`, made once per configuration. A `Renderer` has two
methods:

- `html_to_pdf(html, assets=..., page=...)` prints HTML with Chromium.
  `assets` maps plain file names to bytes: the images, fonts, and style
  sheets the HTML links by name (`<img src="logo.png">`). `header.html`
  and `footer.html` are printed at the top and the bottom of each page,
  as Gotenberg does. `page` is a `PageOptions`: the paper's size and
  margins (`"210mm"`, `"8.5in"`, `"72pt"`), `landscape`, `scale`,
  `print_background` (on), and `prefer_css_page_size` (on, so an
  `@page` rule of the HTML sets the size).
- `office_to_pdf(document, filename=...)` converts a Word, Excel,
  PowerPoint, or OpenDocument file with LibreOffice. The extension of
  `filename` names the kind: `docx`, `doc`, `odt`, `rtf`, `xlsx`, `xls`,
  `ods`, `pptx`, `ppt`, or `odp`. The kinds named for macros (`docm`,
  `xlsm`, ...) are refused, but `doc`, `xls`, and `ppt` may hold macros
  too: what keeps them from running is Gotenberg's
  `--libreoffice-enable-macros`, off by default. Leave it off.

`DOCUMENTS["RENDERER"]` may be left unset where documents are rendered
only sometimes: for previews, or on a developer's machine. `renderer()`
then raises `RendererNotConfigured`; a request that lets it go is
answered `503 renderer_unavailable`, as when Gotenberg is down. Where a
renderer should be set, that is a deployment's mistake, so it is logged
as an error and sent to `ERROR_REPORTERS` all the same, though a 503 is
otherwise never reported: once a process, the first time one is asked
for, however many callers catch it or try again, and once again in a
process forked from it. Nothing is reported before that first call. It
is an `ImproperlyConfigured` too. *New in 2.7*: 2.6 raised a plain
`ImproperlyConfigured`, a 500.

```python
from domainkit.documents import PageOptions, renderer

pdf = await renderer().html_to_pdf(
    page_html,
    assets={"logo.png": logo, "NotoNaskhArabic.ttf": font},
    page=PageOptions(width="210mm", height="297mm", margin_top="2cm"),
)
```

Each rendering is one call through `domainkit.outbound.client`:

- bounded by `TIMEOUT` (30 seconds) and by the deadline of the request
  it serves;
- retried after a network error, or a 502, 503, or 504 answer, since
  rendering changes nothing;
- refused at once while Gotenberg's circuit is open, after five failures
  in a row (`HTTP_CLIENT`'s `BREAKER_FAILURES`);
- sent with the request's id in `Gotenberg-Trace`, which Gotenberg logs;
  an error names the id Gotenberg answered with, so its log line can be
  found;
- read up to `HTTP_CLIENT`'s `MAX_RESPONSE_BYTES` (10 MiB). Raise it if
  your PDFs are larger.

A page that links something that fails to load for a network error is
refused (409), not printed without it: the form asks Gotenberg to fail on
such a resource (`failOnResourceLoadingFailed`; Gotenberg 9 leaves out
timeouts and certificate errors).

The adapter uses only the routes and form fields that Gotenberg 8 and
Gotenberg 9 both take, so it works with either. Run Gotenberg 8.40 or
later, or 9.

### Hardening Gotenberg

Gotenberg converts what it is sent and fetches what a page links, for
anyone who reaches it. Out of the box it asks for no login and reaches
every address its network reaches. Its flags change that, and they are
set where Gotenberg runs. domainkit cannot check them: Gotenberg's API
does not show its configuration. So in staging and production `check`
says it, as information (`documents.I001`), and names the flags. Start
Gotenberg with these:

| Flag | Why |
| --- | --- |
| `--api-enable-basic-auth`, with `GOTENBERG_API_BASIC_AUTH_USERNAME` and `GOTENBERG_API_BASIC_AUTH_PASSWORD` | Only callers that know the password render. Set the same as `USERNAME` and `PASSWORD`; staging and production warn without them (`documents.W001`). |
| `--api-tls-cert-file`, `--api-tls-key-file` | Gotenberg serves HTTPS: documents and the password are encrypted on the way. Staging and production refuse an `http://` URL to another host (`documents.E001`). |
| `--chromium-disable-javascript` | The scripts of a page do not run. The pages you render need none. |
| `--chromium-deny-private-ips` (8.32 and later) | A page cannot reach the private network: the cloud's metadata service, a database, an admin page. |
| `--chromium-deny-list`, kept as it is | Its default, `^file:(?!//\/tmp/).*`, keeps a page from reading the server's files. Keep it if you add to it. |
| `--chromium-allow-list` | Where every asset is sent with the page, an allow list of Gotenberg's working directory (`^file:///tmp/.*`) keeps pages off the network. Try it with your templates. |
| `--libreoffice-deny-private-ips` (8.32 and later) | A document converted by LibreOffice, which may link an image or a template, cannot reach the private network either. |
| `--libreoffice-deny-list` or `--libreoffice-allow-list` | What LibreOffice may fetch, by URL: deny `^https?://` where documents need nothing from outside, or allow only the hosts they do. Gotenberg's docs do not say that the lists cover a `file:` link, so refuse uploaded documents that link outside files. |
| `--api-disable-download-from` | No form makes Gotenberg download a URL. |
| `--webhook-disable` | No form makes Gotenberg send the result to a URL. |
| `--api-body-limit` | Bodies past a size (`10MB`) are refused before they are read. |

Leave these unset: `--api-enable-debug-route`, which shows the
configuration; `--libreoffice-enable-macros`, which runs a document's
macros; `--chromium-shared-browser-context`, which lets one conversion's
cookies and cache reach the next; and
`--chromium-allow-file-access-from-files`,
`--chromium-ignore-certificate-errors`, `--chromium-disable-web-security`,
and `--chromium-proxy-server`, which weaken Chromium's isolation.
`--chromium-disable-routes` and `--libreoffice-disable-routes` remove
the routes you do not use.

Run 8.40 or later. 8.31 fixed two ways around the deny lists of
`downloadFrom` and webhooks (CVE-2026-40280, CVE-2026-42596); 8.32 added
the `*-deny-private-ips` flags; 8.39 and 8.40 fixed more. In Compose:

```yaml
gotenberg:
  image: gotenberg/gotenberg:8.40.0
  command:
    - gotenberg
    - --api-enable-basic-auth
    - --api-tls-cert-file=/run/secrets/gotenberg.crt
    - --api-tls-key-file=/run/secrets/gotenberg.key
    - --chromium-disable-javascript
    - --chromium-deny-private-ips
    - --libreoffice-deny-private-ips
    - --libreoffice-deny-list=^https?://
    - --api-disable-download-from
    - --webhook-disable
    - --api-body-limit=20MB
  environment:
    GOTENBERG_API_BASIC_AUTH_USERNAME: shop
    GOTENBERG_API_BASIC_AUTH_PASSWORD: ${GOTENBERG_PASSWORD}
```

Where Gotenberg runs beside the service, on `localhost`, the URL may be
`http://`. In a network that encrypts by itself, a service mesh with
mutual TLS, set `ALLOW_HTTP = True`. If Gotenberg names the request's id
in another header, set `TRACE_HEADER` to it: its
`--api-correlation-id-header` (8.29 and later) replaced
`--api-trace-header`, which Gotenberg 9 removed. Gotenberg's own guide is
[Secure your deployment](https://gotenberg.dev/docs/operate/secure).

## Filling a Word document

`fill_docx(document, values)` takes a `.docx` and a mapping of names to
text, and returns the filled `.docx`:

- A placeholder is a name between double braces: `{{ tenant }}` or
  `{{tenant}}`. A name has letters (Arabic ones too), digits, and `_`, and
  starts with a letter or `_`. Dots join parts: `{{ tenant.name }}`.
- Word splits a paragraph's text into runs at will: a spelling mark, an
  edit, a change of language. `fill_docx` reads each paragraph across its
  runs. The value goes into the run where its placeholder starts, so it
  takes that run's formatting; the text around it keeps its own runs.
- The body, its tables, and its text boxes are filled, and so are the
  headers, footers, footnotes, and endnotes. A placeholder lives in one
  paragraph.
- A value is text: format numbers, dates, and money first, in the
  reader's language. `<`, `&`, and quotes are written as text, never as
  markup. A line break in a value becomes a line break in Word, and a tab
  a tab. A control character is refused. With `isolate=True`, each value
  is laid out in its own direction
  ([Arabic and other scripts](#arabic-and-other-scripts)).
- Every placeholder needs a value, and every value a placeholder. With
  `allow_unused=True`, values that no placeholder takes are fine, for one
  set of values that serves several templates. `{{` and `}}` are kept for
  placeholders: braces that do not make one, such as `{{ tenant name }}`,
  are refused.

Every part of the document but the filled ones is written back as it
was, in its order. The XML is read as UTF-8 with lxml (a part in UTF-16
or UTF-32 is refused, as Word writes UTF-8), without entities,
a DTD, or anything outside the part. A part that declares a DTD or an
entity is refused before it is parsed, since Word writes none: a
parser told not to load a DTD still opens an outside DTD subset or
parameter entity, which may be a file, or a pipe that never ends. The
parser also resolves any outside reference to nothing. The namespace
prefixes are kept, since Word reads `mc:Ignorable` by prefix. The text
is read in one walk of each part, so paragraphs nested in text boxes,
however deep, cost no more than the rest.

The archive is read within `ArchiveLimits`, so a zip bomb costs nothing,
and neither does XML made to cost memory once parsed:

| `ArchiveLimits` field | Default | Bounds |
| --- | --- | --- |
| `max_bytes` | 32 MiB | The document as given. |
| `max_parts` | 1000 | Files in the archive. |
| `max_part_bytes` | 64 MiB | One file, inflated. |
| `max_total_bytes` | 256 MiB | Every file, inflated. |
| `max_ratio` | 100 | A file past 100 KiB may inflate at most this many times its stored size, as Apache POI allows. pandoc writes a list's numbering part that inflates about 106 times: a document with lists from pandoc needs more. |
| `max_xml_bytes` | 12 MiB | The XML parsed, inflated, and the values `fill_docx` writes in it, in UTF-8, in all: the content types and the parts filled. *New in 2.8.* |
| `max_nodes` | 1,000,000 | The elements, texts, and attributes the XML parsed may make, the placeholders its paragraphs hold, and the elements its values add, in all. *New in 2.8.* |

Sizes are checked as the archive states them, before anything is
inflated. Then each file is inflated no further than its stated size, so
a file that states 10 bytes and inflates to gigabytes costs 10 bytes: it
fails its checksum or is cut to them. The count of files, and the size
of the list of them (1 KiB a file at most), are read from the end of the
archive before anything else. Files are stored or deflated, as Word writes
them; other methods (bzip2, LZMA) are refused. Each file is named by a
plain relative path (no `/` first, no `..`, `\`, or `:`), and no two
names are the same once case and Unicode forms are set aside.

### The XML parsed

*New in 2.8.* lxml keeps each element, text, and attribute of a part as
a node of its own: with what `fill_docx` keeps of it, 70 to 100 bytes a
node of the XML LibreOffice or pandoc writes, and up to 340 bytes for
XML written to cost (attributes with nothing in them, each of another
name). A Word document of 340 KB that `OfficeCheck` takes, holding 16
MiB of empty paragraphs, took 546 MiB of memory in 2.7's
`placeholders`, in the process that called it. So the XML is bounded in
all, before it is parsed, and so is what `fill_docx` writes in it:

- A part's size, as the archive states it, counts against
  `max_xml_bytes` before it is inflated; the content types count too.
- Its nodes are counted on its bytes before it is parsed: each `<`
  twice (a tag, and the text before it), each `=` once (an attribute).
  Nothing else makes a node with no DTD and no entity, so lxml never
  makes more than counted. Each `{{` of a paragraph's text counts once
  more before its placeholders are read, however its bytes wrote it
  (`&#123;` too).
- Each value `fill_docx` writes counts its bytes in UTF-8, and each of
  its line breaks and tabs three nodes (a break, the text after it, and
  that text's `xml:space`), before its paragraph is written: the template says how many times a
  value is written. A template of 50 KB that holds 480,000
  `{{ address }}`, filled with an address of four lines, is refused; it
  wrote 16 MB and took 1,075 MiB in the first cut of 2.8.
- Past either, the document is refused (`DocumentError`) at once
  ([ADR 0181](adr/0181-decide-a-body-limit-per-request-count-before-the-rules-hand-over-the-file-received-and-bound-the-xml-parsed.md)).

Measured at the defaults, a call took 340 MiB at most, on XML written to
cost the most (250 MiB for `fill_docx` writing a value of 333,000
lines, 200 MiB for one refused as it wrote); a document LibreOffice
wrote, at the bound, 66 MiB. Text with little formatting (LibreOffice's and
pandoc's, 140 to 330 nodes and 4 to 6 KB a page) reaches the bounds,
on bytes, at some 2,100 to 2,900 pages. Formatted text (bold, italics,
links, tables, lists: 3,000 to 3,700 nodes a page) reaches 1,000,000
nodes at some 270 to 330 pages. A larger template needs larger bounds,
and the memory for them, up to 340 bytes a node:
`ArchiveLimits(max_xml_bytes=24 * 1024 * 1024, max_nodes=2_000_000)`.

Every other file is checked a piece at a time, then inflated only as
it is written back, one at a time; `placeholders` inflates none of
them. Each call parses in a thread of its own, which ends with it: lxml
keeps every name a thread parses, for as long as the thread lives, so a
thread of a pool that read documents of 250,000 names each grew by 700
MiB over 80 of them. The thread costs about 0.4 ms a call.

To refuse at upload a template that `fill_docx` would refuse, read its
placeholders in the upload's check, in a process of its own
([Checks of your own](uploads.md#checks-of-your-own)):

```python
from typing import IO

from domainkit.documents import DocumentError, placeholders
from domainkit.http.uploads import DOCX, FileType
from domainkit.inspection import FileRefused, OfficeCheck


def template_check(file: IO[bytes]) -> None:
    """``OfficeCheck``, then the placeholders, read as ``fill_docx`` reads them."""
    OfficeCheck("docx")(file)
    file.seek(0)
    try:
        placeholders(file.read())
    except DocumentError as error:
        raise FileRefused(str(error)) from None


TEMPLATE = FileType(DOCX.content_type, ".docx", DOCX.matches, template_check)
```

`fill_docx` works on the CPU: in a request, await `afill_docx`, as the
first example does.

### Documents read at once

*New in 2.10.* The bounds hold one call. Calls at once add up:
`asyncio.to_thread` runs up to `min(32, os.cpu_count() + 4)` of them in a
worker, some 11 GiB at the bounds. So `afill_docx` and `aplaceholders`,
the async forms of `fill_docx` and `placeholders`, hold the calls at
once to `DOCUMENTS["DOCX_AT_ONCE"]` (2 by default: 680 MiB at most at the
default bounds) in the process, whichever event loop or thread made them:
a process that runs a loop per thread shares the one bound. The others
wait their turn, holding no thread:

```python
from domainkit.documents import afill_docx, aplaceholders

found = await aplaceholders(template)
filled = await afill_docx(template, {"tenant": "Salma"})
```

A call cancelled while it waits (its request gone, its deadline past)
never runs. One cancelled while it runs keeps its place until it ends,
as a thread cannot be stopped. Eight fills at once of a document of 3.4
MB of XML that LibreOffice wrote took 344 MiB of memory with
`asyncio.to_thread`, and 126 MiB with `afill_docx` at the default.
Size `DOCX_AT_ONCE` for the worker's memory: each call takes up to 340
MiB at the default `ArchiveLimits`, more with larger bounds. The sync
functions are unchanged, and hold no bound of their own: a call in a
thread of yours counts against none.

### Drafts

*New in 2.7.* A preview of a draft shows what is left to fill or to
fix where it is. `allow_missing=True` leaves a placeholder without a
value as it is written, `{{ tenant }}`; `allow_malformed=True` leaves
braces that make no placeholder as they are written, `{{ tenant name }}`.
Each allows its own kind only: what the other refuses is still refused.

```python
draft = await afill_docx(template, known, allow_missing=True, allow_malformed=True)
preview = await renderer().office_to_pdf(draft, filename="draft.docx")
```

Nothing marks the result as a draft. Keep it from being sent or signed:
fill the document that goes out with the defaults, which refuse both.

### Listing the placeholders

*New in 2.7.* `placeholders(document)` says what a template asks for,
before anything is filled, so a form can show its fields:

```python
from domainkit.documents import aplaceholders

found = await aplaceholders(template)
found.names  # ("tenant", "monthly_rent", "tenant.address")
found.malformed  # ("{{ tenant name }}",)
```

`names` holds each placeholder once, in the order written: the body
first, then the headers, footers, footnotes, and endnotes, each kind by
part name (`header2` before `header10`), whatever order the document's
content types list them in. `malformed`
holds the text of braces that make no placeholder, as
`PlaceholderError.malformed` quotes it. It reads the document as
`fill_docx` does, the same parts, paragraphs, and grammar, within the
same `ArchiveLimits` (`limits=`), so `fill_docx` asks a value for each
of `names`, and refuses each of `malformed`, and nothing else.

*New in 2.11.* `unseen` holds the names of `names` found where a reader
may never show them, though `fill_docx` fills them there as anywhere:

- in a part the document relates to nothing: a footer that its content
  types name but no relationship of the body does, or a second body;
- in one branch of an `mc:AlternateContent` and not in each of the
  others: Word writes a text box twice, its own and a fallback for older
  readers, and each reader shows one of them; *since 2.12*, in any
  branch of one with no `mc:Fallback`, which a reader that does not know
  what its choices require shows nothing of;
- in an element of a namespace an `mc:Ignorable` names, which a reader
  that does not know it skips: the part's root's, and *since 2.12* one
  declared on any element, for it and what it holds;
- *since 2.12*, in text its formatting hides: `w:vanish` (hidden text),
  `w:specVanish` or `w:webHidden`, set on its run, or through its
  character style, its paragraph's style (the default paragraph style
  without one), a style either is based on, or the document's default
  run properties. A run's own property decides what it sets (`<w:vanish
  w:val="false"/>` shows it); any style that turns one on hides it,
  though Word reads a toggle two styles turn on as off. *Since 2.16*
  the style of the table it sits in hides it too, a conditional part's
  (`w:tblStylePr`, the first row say) read as holding anywhere in the
  table. A placeholder split over runs is unseen if its first run, where
  `fill_docx` writes the value, is hidden (2.12 to 2.15: if any of them
  was). The styles are every part a reader may take for them, each read
  within `limits` of its own, so that the parts are counted as
  `fill_docx` counts them: each the body relates as its styles or, *since
  2.16*, its styles with effects (`stylesWithEffects`, which Word 2010
  reads instead), and `word/styles.xml` and `word/stylesWithEffects.xml`
  whatever the relationships say. Text any of them hides is unseen.

A value written there reaches whoever gets the file, unseen by whoever
reviewed it. Refuse a template a user uploaded with `unseen` names, as
you refuse one with `malformed`:

```python
from domainkit.documents import DocumentError, aplaceholders

found = await aplaceholders(template)
if found.unseen:
    raise DocumentError(f"Placeholders no reader may show: {found.unseen}")
```

A name shown in one place and hidden in another is in `unseen`. Without
the package's relationships (`_rels/.rels`), which every Word document
has, every part is taken as shown.

*Since 3.1* a placeholder in a field is in `unseen` too: in its code, or
in its shown result (between a `w:fldChar` `begin` and its `end`, nested
or across paragraphs, or in a `w:fldSimple`). A reader that updates the
field (a date, a page number, a cross-reference, an `IF`) shows its own
result there, so a value written in it is never seen.

What `unseen` does not read is the template's own check to make: text
hidden by a font's colour or size, or a drawing laid over it.

## Laying text over a PDF

A person uploads a contract as a PDF, and the service writes names and
dates onto its pages. pypdf moves drawings, but it does not lay out text,
so the text is rendered first, as a PDF of its own, by the browser:

1. `page_sizes(pdf)` gives each page's size as it is shown, in points.
2. The HTML has one page per page, of that size, with the text placed in
   it.
3. The renderer prints it: the overlay.
4. `overlay_pdf(pdf, overlay)` lays the overlay's page *i* over the
   document's page *i*.

```python
import asyncio

from domainkit.documents import PageOptions, overlay_pdf, page_sizes, renderer


async def signed_names(contract: bytes, name: str) -> bytes:
    sizes = await asyncio.to_thread(page_sizes, contract)
    pages = []
    for number, (width, height) in enumerate(sizes):
        pages.append(
            f"<style>@page p{number} {{ size: {width}pt {height}pt; margin: 0 }}</style>"
            f'<section style="page: p{number}; height: {height}pt; position: relative">'
            f'<p dir="rtl" style="position: absolute; top: 700pt; right: 72pt">{name}</p>'
            "</section>"
        )
    overlay = await renderer().html_to_pdf(
        "".join(pages), page=PageOptions(margin_top="0", margin_bottom="0")
    )
    return await asyncio.to_thread(overlay_pdf, contract, overlay)
```

Escape `name` with `html.escape` before you place it, or clean it with
`clean_html` if it is rich text. `page_sizes` and `overlay_pdf` work on
the CPU, so they run in a thread. If a section's text runs onto a second
page, the overlay has more pages than the contract, and `overlay_pdf`
refuses it. Since 2.16 it also refuses a page, of either PDF, whose
`/Contents` is no stream nor array of streams, or whose `/Resources` is
no dictionary, as it did on pypdf 6: pypdf 7 would lay it over without
what it cannot read. `PdfCheck` refuses such a page at upload. *Since
3.1* a null `/Resources` is read as none, as ISO 32000-1 reads a null
entry: the page inherits its page tree's resources, as one without the
entry does, where 2.16 refused it.

A page's shown size is its crop box (where it lies within the media box),
turned by its rotation: a portrait page rotated 90 degrees is shown, and
measured, as landscape. `overlay_pdf` turns and moves each overlay into
the page's own coordinates, so a rotated page or a crop box away from
the origin shifts nothing. The overlay's top-left corner meets the shown
page's, and its size may differ from the page's by 2 points, as browsers
round sizes; more than that is refused. The page's own content is left
as it was, in a graphics state of its own, and the overlay is drawn over
it. *Since 3.1* the overlay is drawn as a form XObject of its own, with
its own resources, under a name no one can guess: a page whose content
names a font or an image it never defines no longer draws it with the
overlay's, which share their names (`/F1`), so the contract shows the
page as a reader shows the template. The overlay's links are kept.

For some pages only, pass a mapping of page indexes to one-page PDFs:
`overlay_pdf(contract, {0: first, 3: fourth})`. An encrypted or
unreadable PDF is refused. Lay text over a PDF before it is signed: any
change breaks a signature.

A reader draws a page's annotations over its content, the overlay
included: a white square a person drew on the contract, or a form
field's white box, covers what the overlay wrote. *New in 2.11.*
`overlay_pdf(contract, overlay, annotations="drop")` drops the
annotations of the pages laid over, links and comments too, and the
document's form, so what the overlay wrote is what is shown. The
default, `"keep"`, keeps them.

### Where a value landed

*New in 3.2.* A document to sign made from a Word template or from HTML
has its signature spots in flowing text: where each lands is known only
once the renderer lays it out, and a visible signature needs its
rectangle. Reading the text back does not tell it (LibreOffice's Arabic
comes back without its spaces and colons, runs merged). A link does: a
renderer turns each into an annotation whose rectangle covers its text
as laid out.

`fill_docx(..., linked={name: url})` writes each value it names as the
shown text of a link (a `HYPERLINK` field, `w:fldSimple`), in a run of
its own with its placeholder's formatting. `link_rectangles(pdf, prefix)`
reads back the links to URLs under `prefix`, as `LinkArea`s:

```python
import asyncio
import secrets

from domainkit.documents import afill_docx, join_pdfs, link_rectangles, renderer

nonce = secrets.token_hex(8)
spots = f"https://spot.invalid/{nonce}/"
filled = await afill_docx(
    template,
    {"tenant": "سلمى حسن", "landlord": "Karim"},
    linked={"tenant": f"{spots}tenant", "landlord": f"{spots}landlord"},
)
pdf = await renderer().office_to_pdf(filled)
areas = await asyncio.to_thread(link_rectangles, pdf, spots)
clean = await asyncio.to_thread(join_pdfs, pdf, annotations="drop")
```

| `LinkArea` field | What it is |
| --- | --- |
| `uri` | The link's URL. |
| `page` | The page's index, from 0. |
| `left`, `top`, `right`, `bottom` | Fractions of the page as shown (its crop box, turned by its rotation), from its top-left corner, as an overlay at its size (`page_sizes`) places a box. |

- A value laid over two lines gives an area for each, from the
  annotation's `QuadPoints`; else its `Rect`. Areas come in page order.
- HTML needs nothing new: `<a href="https://spot.invalid/.../tenant">`
  around the spot, a labelled box with a size of its own if the
  signature needs room, comes back as its area.
- Give each link a URL no other link of the document holds, with a
  nonce, and drop the links once read (`join_pdfs(annotations="drop")`):
  a reader shows them as links.
- A URL is printable ASCII, up to 2,048 characters, without spaces,
  quotes, or backslashes, so a field's code holds it as it is; a name
  `linked` gives must have a value (`ValueError`).
- A linked placeholder inside a link or a field (its code or its shown
  result, one spanning paragraphs too), or in a run outside its
  paragraph's own (a tracked change, a smart tag), is refused
  (`DocumentError`): no link can be laid there. Plain values are filled
  there as before.
- What the links add is counted in `ArchiveLimits.max_nodes` before it
  is written. `link_rectangles` decodes within `max_decoded` as the
  other PDF functions do, and reads `MAX_LINKS` (10,000) annotations at
  most.

Measured on LibreOffice 24.2 and Chromium, the engines Gotenberg runs: each
area covers its value, an Arabic one in a right-to-left paragraph and a
value wrapped over two lines included.

### Joining PDFs

*New in 2.11.* `join_pdfs(first, second, ...)` makes one PDF of the
pages of several, in order: a contract's template rendered, then a page
of signatures rendered after it.

```python
from domainkit.documents import join_pdfs

contract = await asyncio.to_thread(join_pdfs, filled, signatures)
```

Each page is copied as it is: its content is not decoded, and its
rotation and boxes are kept. The documents' outlines (bookmarks) are
left out. `annotations="drop"` leaves out every page's annotations and
the forms, as `overlay_pdf`'s does. The object streams of the documents
are decoded within `max_decoded` in all, as `overlay_pdf`'s are, and an
encrypted or unreadable document is refused, named by its place
(`Document 2`).

### What a PDF may decode

A PDF keeps a page's drawing, and most of its objects, deflated. A page
of 8 KB may inflate to 8 MB, so a file of 170 KB can hold hundreds of
megabytes once it is read. pypdf bounds each stream it decodes (75 MB by
default), not what they come to together. So `overlay_pdf` and
`page_sizes` take `max_decoded`, the bytes they decode in all: 32 MiB by
default. *New in 2.7.*

- `page_sizes` counts the PDF's object streams, where it keeps its
  objects compressed.
- `overlay_pdf` counts the object streams of the document and of the
  overlays, and the content of each page it lays over, and of its
  overlay.

Each stream is decoded before it is used, under pypdf's limits lowered
to what is left, so a stream that deflate, LZW, run-length, or Brotli
would inflate past the budget stops there and is refused with a
`DocumentError`, not decoded whole. pypdf bounds what those filters
decode to, and no other. So a stream's filters are read first, and it is
refused, never decoded, unless:

- each filter is `FlateDecode`, `LZWDecode`, `RunLengthDecode`,
  `ASCIIHexDecode`, `ASCII85Decode`, or `BrotliDecode` (or a short name
  pypdf reads, such as `/A85`). An image's filter (`DCTDecode`,
  `JPXDecode`, `CCITTFaxDecode`, `JBIG2Decode`) or `/Crypt` has no place
  in a page's content or a PDF's objects.
- `LZWDecode`, `RunLengthDecode`, `ASCIIHexDecode`, or `ASCII85Decode`
  comes first, if at all, and only one of them. pypdf decodes these in
  Python: ASCII85's `z` costs it 94 MiB of memory for each MiB it reads,
  and LZW 0.6 seconds, or 11 of nothing but clear codes. First, they
  read the stream as it is stored, so
  `[/ASCII85Decode /FlateDecode]`, as ReportLab writes, is decoded; after
  deflate, they would read what deflate inflated, so
  `[/FlateDecode /ASCII85Decode]` is refused: a test PDF of 31 KB took
  2.8 GB that way.
- the streams decoded so store `max_decoded / 32` bytes in all, as the
  call counts them, and those decoded with LZW `max_decoded / 512`: 1
  MiB and 64 KiB by default, which pypdf decodes in about a second and
  100 MiB at worst. A file of 64 such streams, each under the bound, is
  refused once they pass it, in a fraction of a second, where each call
  took 17 seconds.
- no filter has a predictor (`/DecodeParms` with `/Predictor`). A
  predictor is for images and cross-reference streams; pypdf runs it in
  Python, at up to 0.3 seconds a megabyte.

A stream that cannot be decoded is refused too, even an object stream
nothing uses: skipped, it could cost what it decoded before it failed,
again for each such stream. The policy is `domainkit.inspection`'s
(`filters_refused`, `DecodeBudget`, `bounded_reader`): `PDF`
reads an upload by it too, within `max_content`
([Checking documents](uploads.md#checking-documents)), so a file the
check took is one `overlay_pdf` decodes the same way. A page's content is written back deflated:
the result is about the size of the document, not of what it decoded.

```python
laid = await asyncio.to_thread(
    overlay_pdf, drawing, overlay, max_decoded=128 * 1024 * 1024
)
```

The default holds a contract of hundreds of pages. Raise it for drawings
or maps of many megabytes a page, and keep it as low as your documents
allow: while the call runs, memory peaks at about three times what it
decodes (a page that decodes to 31 MiB peaks at 97 MiB, as Python's
`tracemalloc` counts it).

pypdf's limits are lowered for the call only. pypdf keeps them in a
context variable, so other threads, and the code around the call, keep
their own, and a limit lower than `max_decoded` that your code set with
`pypdf.apply_configuration` still holds.

Bounded otherwise:

- **The cross-reference sections**, which pypdf reads as it opens a
  file: one for the file and one for each save added to it, two in a
  hybrid file (a form filled or signed in Acrobat). pypdf follows any
  number, and took 47 seconds over 500 with predictors. They are counted
  where pypdf reads them, so no way of writing `/Prev` hides one, and a
  file that chains more than 32 is refused before pypdf reads the next.
  Their streams list 65,536 entries in all, or one for each 512 bytes of
  `max_decoded` where that is more, and each decodes to 8 bytes an entry
  at most (512 KiB by default); a predictor on each runs in Python.
  Thirty-two of them, each as large and slow as allowed, took 3.8
  seconds.
- **A damaged file**, whose table pypdf would rebuild by reading the
  whole file, decoding every object stream with whatever filters it has:
  1000 of them took 65 seconds. It is refused instead.
- **Object streams pypdf would decode on its own.** No object stream is
  decoded but within the budget: an object stream held in another, which
  PDF does not allow (pypdf decoded the other unchecked: 31 KB took 2.9
  GB), and an object held in one the budget did not decode, are refused.
  A cross-reference stream, which pypdf decodes as it opens the file,
  is decoded with `FlateDecode` only.
- **Searches for missing objects.** pypdf searches the whole file for
  each object its table lacks or misplaces, 20 ms for 5 MB: 20,000 took
  it 406 seconds. A file that needs more than 32 searches is refused.
- **Parsing the overlay.** pypdf reads the overlay's drawing into
  operators to move it onto the page, at far more than its bytes: 2 MiB
  of drawing operators took 8 seconds and 200 MiB, without a profiler.
  Its bytes count, its parsing does not, since the overlay is the
  renderer's output from your own HTML, a page of text a few kilobytes
  long. Never pass a PDF a person sent as the overlay.

A PDF a person uploads is checked before it is stored
([Uploads](uploads.md)); `max_decoded` bounds what is laid over later
all the same, whether it was stored before, or converted from a Word
document.

## Rich text from people

A person writes a contract's terms in an editor. Before the text goes
into a template, `clean_html` keeps it to an allowlist:

```python
from domainkit.documents import clean_html

terms = clean_html(contract.terms)
page = template.render(terms=terms)  # inserted as HTML, unescaped
```

It keeps paragraphs, headings, lists, tables, emphasis, direction
(`dir`, `lang`, `<bdi>`, `<bdo>`), and images given inline as data
(`data:image/png;base64,...`). It drops everything that makes the
renderer load or run anything: scripts, style sheets, frames, objects,
forms, SVG and MathML, event handlers, `class` and `id`, and every URL
to fetch, in `src` or in CSS (`url()`). A `style` keeps a list of
typographic properties (`color`, `font-weight`, `text-align`, margins,
...) with plain values, none negative. `vertical-align` keeps keywords
only, `line-height` is at least 1 (or 100%), and no `width`, `height`,
or `white-space` is kept, since a box too small for its text lets the
text run over the next. nh3 writes a style back as its CSS parser read
it (`0-500px` as `0 -500px`), so the text is cleaned twice, and the
second pass checks what the first wrote. Links are dropped, their text
kept; `clean_html(html, links=True)` keeps `https:` and `mailto:` links,
which a PDF shows and never loads. Comments are dropped.

That keeps out what most often lays text over text, not all of it. Text
made tiny or the colour of the page, and large text (a big font, wide
spacing) in a box your template made narrow, which runs over its
neighbour, are not stopped: show a preview of what is signed.

### A narrower allowlist

*New in 2.7.* An editor that needs less keeps less. An editor that
aligns text by class, as Quill does (`ql-align-right`), needs no
`style`, and without one, text cannot be made tiny or the page's colour:

```python
terms = clean_html(
    contract.terms,
    styles=False,
    images=False,
    classes={"*": {"ql-align-right", "ql-align-center", "ql-direction-rtl"}},
)
```

- `styles=False` keeps no `style`. A set keeps those properties only,
  `styles={"text-align", "direction"}`, each with the same checks of its
  value. A property `clean_html` does not keep is refused with a
  `ValueError`: the set narrows the list, never widens it.
- `images=False` keeps no image.
- `classes` maps a tag, or `*` for every tag kept, to the class names
  kept on it; any other class is dropped. A tag that is not kept, or a
  name that is not a plain CSS identifier, is a `ValueError`.

A class loads and runs nothing: it means what your template's style
sheet says. List only the classes whose rules move no text over other
text, such as alignment and direction.

### Why cleaning is not enough

The sanitizer is the first of two layers; Gotenberg's flags are the
second ([Hardening Gotenberg](#hardening-gotenberg)):

- The sanitizer reads HTML with its own parser, which may not read it as
  Chromium does (mutation XSS).
- The template around the clean text is yours, and may link what it
  likes.
- An allowlist changes with releases, and a bug in one is a hole.

Only the browser that would make a request can refuse it for sure. With
JavaScript off, the deny list kept, private addresses denied, and
downloads and webhooks off, what gets past the sanitizer still reaches
nothing.

## Arabic and other scripts

Arabic letters change shape with their neighbours, and Arabic runs from
right to left. Placing them takes a layout engine that shapes text, as
HarfBuzz does in Chromium and in LibreOffice. pypdf has none, and draws
no text here. So Arabic reaches a PDF through HTML or through a Word
document, rendered by Gotenberg:

- In HTML, write `dir="rtl"` and `lang="ar"`, and send the font as an
  asset (`@font-face { src: url("NotoNaskhArabic.ttf") }`), so the PDF
  does not depend on the fonts of Gotenberg's image.
- In Word, the template's runs carry the direction; `fill_docx` writes
  Arabic values and Arabic placeholder names as they are. A value of the
  other direction moves the words around it: a Latin name, then a number,
  in an Arabic sentence reads in the wrong order. *New in 2.11.*
  `fill_docx(template, values, isolate=True)` writes each line of each
  value between U+2068 FIRST STRONG ISOLATE and U+2069 POP DIRECTIONAL
  ISOLATE, as HTML's `<bdi>` does: the value is laid out alone, in the
  direction of its first strong letter, and a direction mark it holds
  ends with it. Word and LibreOffice read both marks. *Since 3.1* a
  value's own isolates are balanced first: a POP DIRECTIONAL ISOLATE it
  does not open is left out, as it would close the value's isolate early
  and let an override after it turn the rest of the paragraph around, and
  an isolate it leaves open is closed at its end. Its other marks are
  kept. A paragraph separator in a value ends every isolate, so each part
  it splits is isolated alone.
- Over a PDF, render the Arabic text as the overlay, as above.

## Errors and refusals

| What you see | Why | What to do |
| --- | --- | --- |
| `PlaceholderError` | Placeholders and values disagree; `missing`, `unused`, and `malformed` list each problem. | Fix the template or the values. For a template a user uploaded, answer 422 with the lists. |
| `DocumentError` | A document cannot be read (not a `.docx`, past `ArchiveLimits`, a DTD, an encrypted PDF, a PDF that decodes past `max_decoded` or with filters it does not decode), or overlays do not fit their pages. The base of `PlaceholderError` and `RenderingRefused`; also a `ValueError`. | Read its message. |
| `RenderingRefused` | Gotenberg refused the input: 400 (a form or a document it cannot read), 409 (a resource did not load), 413 (past its body limit). `status` and `trace` say which. | Fix the document; sending it again changes nothing. |
| 503 `renderer_unavailable` (`RendererUnavailable`) | Gotenberg could not be reached, failed once the retries were spent, refused the login, or answered something other than a PDF. | Try again later; check Gotenberg and its login. |
| 503 `upstream_unavailable`, 504 `upstream_timeout`, 502 `upstream_response_too_large` | The client's own: the circuit is open, `TIMEOUT` passed, or the PDF is past `MAX_RESPONSE_BYTES`. | See [outgoing calls](reference/http.md). |
| 503 `renderer_unavailable` (`RendererNotConfigured`) | `renderer()` with no `DOCUMENTS["RENDERER"]`; also an `ImproperlyConfigured`. It is logged as an error and sent to `ERROR_REPORTERS`, once a process. | Set it, or leave it unset where nothing is rendered. |
| `ImportError` | The `documents` extra is not installed. | `pip install "domainkit[documents]"`. |

## Testing

Tests never reach Gotenberg: the HTTP client's `stub` answers for it.

```python
import httpx2

from domainkit.documents import renderer
from domainkit.documents.gotenberg import LIBREOFFICE
from domainkit.outbound.client import stub


async def test_a_lease_is_converted() -> None:
    sent = []

    def gotenberg(request: httpx2.Request) -> httpx2.Response:
        sent.append(request.url.path)
        return httpx2.Response(200, content=b"%PDF-1.7 fake")

    with stub(gotenberg):
        pdf = await renderer().office_to_pdf(b"PK...", filename="lease.docx")

    assert sent == [LIBREOFFICE]
    assert pdf.startswith(b"%PDF-")
```

`fill_docx`, `overlay_pdf`, and `clean_html` need no server: test them on
small documents built in the test.

## Common mistakes

- **Rendering text a person wrote without `clean_html`.** The renderer
  prints and fetches what the HTML says.
- **Leaving Gotenberg's defaults.** It runs scripts and reaches every
  address. Set the flags of [Hardening Gotenberg](#hardening-gotenberg).
- **Drawing Arabic with a PDF library.** The letters come out unjoined
  and left to right. Render it.
- **Making an overlay for the page unrotated.** Use `page_sizes`: it
  gives the size as shown.
- **Calling `fill_docx` on the event loop.** A large document holds every
  request meanwhile; await `afill_docx`.
- **Many `asyncio.to_thread(fill_docx, ...)` at once.** Each holds its
  own memory; `afill_docx` holds them to `DOCUMENTS["DOCX_AT_ONCE"]`.
- **Raising `max_decoded` for every document.** Raise it where a kind of
  document needs it, not for files people upload.

## See also

- [Backends reference](reference/backends.md#documents): the `DOCUMENTS`
  settings.
- [Checks](reference/checks.md): `documents.E001`, `documents.W001`, and
  `documents.I001`.
- [Uploads](uploads.md): receiving the templates and PDFs people upload.
- [Gotenberg's documentation](https://gotenberg.dev/docs/8.x/getting-started/introduction):
  its routes and flags.
