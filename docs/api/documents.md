# Public API: documents

Documents (`domainkit.documents`): HTML and Office documents turned into
PDFs by a renderer, placeholders listed and filled in Word documents,
rendered pages laid over a PDF's, PDFs joined, links found where they landed, and rich text kept to an
allowlist. Part of the [public API](../api.md), under its compatibility
policy. The guide is [documents.md](../documents.md).

## `domainkit.documents`

Documents: HTML and Office documents to PDF, Word placeholders, PDF overlays.

- `ArchiveLimits`: How much of a Word document is read: a zip bomb is refused within these.
- `DocumentError`: A document, or what was given to fill it, cannot be used.
- `LinkArea`: Where a link's area lies on a page as it is shown (`link_rectangles`).
- `PageOptions`: How a browser prints HTML; None leaves the renderer's default.
- `PlaceholderError`: A Word document's placeholders and the values given do not agree.
- `Placeholders`: What a Word document holds to fill, as `fill_docx` reads it.
- `Renderer`: Turns HTML, or an Office document, into a PDF (`GotenbergRenderer`).
- `RendererNotConfigured`: No renderer is set: `DOCUMENTS["RENDERER"]` is None.
- `RendererUnavailable`: The renderer could not render now: unreachable, failing, or refusing the login.
- `RenderingRefused`: The renderer refused what it was sent: the document cannot be rendered.
- `afill_docx`: `fill_docx`, once one of the process's places to read a document is free.
- `aplaceholders`: `placeholders`, once one of the process's places to read a document is free.
- `clean_html`: `html`, a fragment of rich text, kept to the module's allowlist, or less.
- `fill_docx`: `document` (a .docx) with each `{{ name }}` replaced by `values[name]`.
- `join_pdfs`: One PDF of the pages of `documents`, in order (since 2.11).
- `link_rectangles`: Where the links of `pdf` to URIs under `prefix` lie (since 3.2).
- `overlay_pdf`: `document` with overlays drawn over its pages.
- `page_sizes`: Each page's width and height as it is shown, in points (1/72 inch).
- `placeholders`: The placeholders of `document` (a .docx), and the braces that make none.
- `renderer`: The `DOCUMENTS["RENDERER"]` Gotenberg server, made once per configuration.

## `domainkit.documents.gotenberg`

The renderer on Gotenberg: HTML by Chromium, Office documents by LibreOffice.

- `CHROMIUM_HTML`: Gotenberg's route that prints `index.html` with Chromium.
- `LIBREOFFICE`: Gotenberg's route that converts Office documents with LibreOffice.
- `GotenbergRenderer`: A `Renderer` on a Gotenberg 8 or 9 server, with basic auth if it asks.
