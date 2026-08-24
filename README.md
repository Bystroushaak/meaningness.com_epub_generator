# Meaningness.com ebook generator

Takes a local mirror of the [meaningness.com](https://meaningness.com/) online
book and converts it into a single epub, keeping the nested table of contents
and inlining every image.

## Requirements

[uv](https://docs.astral.sh/uv/) and `wget`. Everything else is handled by uv.

    curl -LsSf https://astral.sh/uv/install.sh | sh

Optionally `calibre` (for the `ebook-convert` post-processing step).

## How to use

    make epub

That mirrors the site into `./mirror/meaningness.com/` (only if the directory
doesn't exist yet) and writes `meaningness.epub`.

To run the generator on an existing mirror directly:

    uv run make.py mirror/meaningness.com -o meaningness.epub

Optionally post-process it with calibre:

    make polish

`make help` lists the rest of the targets, and `make tools` says which of
`uv`, `wget` and `calibre` you are missing.

## What it does

* `index.html` is parsed for `<nav class="book-tree">`, which gives both the
  chapter list and the nesting used for the epub TOC.
* Every linked page is stripped of site chrome (header, footer, navigation,
  search, comment widgets, scripts).
* Images are embedded into the epub; remote ones are downloaded and cached in
  `./tmp_images/`.
* Chapters are declared as `application/xhtml+xml` so that strict readers
  accept them.

## What to do when it breaks

This is a parser strapped to an epub generator with duct tape, twigs and mud,
so it breaks whenever the site changes. Two things go wrong most often:

* **`No <nav class='book-tree'> found ...`** — the site's markup changed and
  the TOC parser in `parse_book_contents()` / `parse_toc()` needs updating.
* **Missing chapters or empty pages** — the selectors in `remove_fluff()` are
  stripping too much (or too little).

Report the issue on github if you hit either.

## Development

    uv sync
    uv run ruff check make.py
    uv run black make.py
