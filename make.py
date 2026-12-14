#! /usr/bin/env python3
"""
Convert a local mirror of meaningness.com into an epub.

The site is downloaded by `make download` (wget) and this script turns the
resulting pile of .html files into a single epub, preserving the nested table
of contents and inlining all images.
"""

import argparse
import hashlib
import logging
import posixpath
import re
import sys
import uuid
from datetime import UTC
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

import dhtmlparser3
import requests
from dhtmlparser3.tags.tag import Tag
from ebooklib import epub

PROJECT_URL = "https://github.com/Bystroushaak/meaningness.com_epub_generator"
SOURCE_URL = "https://meaningness.com/"

BOOK_TITLE = "Meaningness"
BOOK_AUTHOR = "David Chapman"
BOOK_AUTHOR_FILE_AS = "Chapman, David"
BOOK_LANGUAGE = "en"
BOOK_PUBLISHER = "meaningness.com"
BOOK_DESCRIPTION = (
    "Unofficial epub conversion of the hypertext book published at "
    "meaningness.com, generated from a local mirror of the web edition."
)
BOOK_RIGHTS = (
    f"Copyright {BOOK_AUTHOR}. Converted from {SOURCE_URL} for personal "
    f"offline reading; all rights remain with the author."
)

#: Derived from the source URL instead of being random, so that rebuilding
#: the book updates the existing title in a reader's library rather than
#: showing up next to it as a second, unrelated book.
BOOK_IDENTIFIER = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, SOURCE_URL)}"

#: Site furniture wrapped around every chapter. `aside.sidebar` renders the
#: whole book's table of contents on each page and accounts for ~98% of the
#: markup; the rest is either older markup or things no reader wants offline.
FRAME_SELECTORS = [
    ("aside", {"id": "sidebar"}),
    ("aside", {"class": "sidebar"}),
    ("nav", {"id": "next-page"}),
    ("nav", {"class": "next-page"}),
    ("div", {"id": "comment_bubble_wrapper"}),
    ("header", None),
    ("footer", None),
    ("script", None),
    ("noscript", None),
    ("nav", {"class": "clearfix"}),
    ("div", {"class": "nocontent"}),
    ("div", {"class": "tertiary-content-wrapper"}),
    ("div", {"id": "tertiary-content-wrapper"}),
    ("div", {"class": "more-link"}),
    ("div", {"class": "view-content"}),
    ("div", {"class": "block-content content"}),
    ("div", {"class": "region region-content-aside"}),
    ("div", {"role": "search"}),
    ("div", {"class": "comment_bubble_wrapper"}),
]

#: XML names have to start with a letter, underscore or colon. Hand-written
#: markup on the site occasionally produces attribute "names" like `1x,` that
#: no serialiser can turn into valid XHTML.
XML_NAME = re.compile(r"[A-Za-z_:][A-Za-z0-9._:-]*")

#: Bare `&` is legal in HTML attribute values but not in XML.
BARE_AMPERSAND = re.compile(r"&(?![a-zA-Z#][a-zA-Z0-9]*;)")

#: Glossary popups carry the target element's ID in the handler, separately
#: from the link's fragment. Renamed IDs have to be changed here as well.
GLOSS_POP = re.compile(r"(glosspop\(.*,\s*)(['\"])([^'\"]+)\2")

#: HTML allows these without a value; XHTML wants `checked="checked"`.
BOOLEAN_ATTRIBUTES = frozenset(
    [
        "allowfullscreen",
        "async",
        "autofocus",
        "checked",
        "controls",
        "default",
        "defer",
        "disabled",
        "hidden",
        "ismap",
        "loop",
        "mozallowfullscreen",
        "multiple",
        "muted",
        "novalidate",
        "open",
        "playsinline",
        "readonly",
        "required",
        "reversed",
        "selected",
        "webkitallowfullscreen",
    ]
)

#: Pages are merged until a part holds at least this much text. Most of the
#: book's pages are only a few paragraphs long, and a reader in continuous
#: flow mode shows a gap at every document boundary.
MIN_PART_CHARS = 6000

#: The site logo is a 960x140 banner, which is useless as cover art, so the
#: cover is drawn instead. SVG keeps it sharp at any size and needs no
#: image library.
COVER_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 2400"
     width="1600" height="2400">
  <rect width="1600" height="2400" fill="#f3eee3"/>
  <rect x="88" y="88" width="1424" height="2224" fill="none"
        stroke="#2c2a25" stroke-width="5"/>
  <text x="800" y="880" text-anchor="middle" fill="#2c2a25"
        font-family="Georgia, serif" font-size="196">Meaningness</text>
  <line x1="430" y1="1000" x2="1170" y2="1000" stroke="#8a3324" stroke-width="7"/>
  <text x="800" y="1150" text-anchor="middle" fill="#4a453b"
        font-family="Georgia, serif" font-size="88">David Chapman</text>
  <text x="800" y="2190" text-anchor="middle" fill="#6d685c"
        font-family="Georgia, serif" font-size="50">meaningness.com</text>
</svg>
"""

#: Containers holding the book's table of contents, newest markup first.
#: The site has changed its structure several times over the years.
TOC_SELECTORS = [
    ("nav", {"class": "book-tree"}),
    ("ul", {"class": "book-toc"}),
]

DEFAULT_OUTPUT = Path("meaningness.epub")
DEFAULT_IMAGE_CACHE = Path("tmp_images")

READER_CSS = """
body { margin: 0.5em; }
img { max-width: 100%; height: auto; }
pre { white-space: pre-wrap; }
"""

logger = logging.getLogger("convertor")


def _setup_logging() -> None:
    """
    Send debug-level logs to stderr.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)


class BookGenerator:
    """
    Thin wrapper over `ebooklib` keeping track of chapters and the TOC.
    """

    def __init__(self, title: str):
        """
        Args:
            title: Title stored in the epub metadata.
        """
        self.book = epub.EpubBook()
        self.title = title
        self.chapters: list[epub.EpubHtml] = []
        self.toc: list = []
        self.has_cover = False

        self.book.set_title(self.title)

    def generate_ebook(self, path: Path) -> None:
        """
        Write the assembled book to disk.

        Args:
            path: Destination .epub path.
        """
        self._add_css()
        self._add_toc()

        epub.write_epub(str(path), self.book, {})

    def set_language(self, lang: str):
        return self.book.set_language(lang)

    def set_identifier(self, uid: str):
        return self.book.set_identifier(uid)

    def set_direction(self, direction: str):
        return self.book.set_direction(direction)

    def set_cover(self, file_name: str, content: bytes) -> None:
        self.book.set_cover(file_name, content)
        self.has_cover = True

    def add_metadata(self, namespace: str, name: str, value: str, others=None):
        return self.book.add_metadata(namespace, name, value, others)

    def add_chapter(self, chapter: epub.EpubHtml) -> None:
        self.book.add_item(chapter)
        self.chapters.append(chapter)

    def add_image(self, image: epub.EpubImage) -> None:
        self.book.add_item(image)

    def add_author(
        self, author: str, file_as: str | None = None, role: str | None = None
    ) -> None:
        self.book.add_author(author, file_as=file_as, role=role)

    def _add_toc(self) -> None:
        if self.toc:
            self.book.toc = self.toc
        else:
            self.book.toc = ((epub.Section(self.title), self.chapters),)

        self.book.add_item(epub.EpubNcx())
        self.book.add_item(epub.EpubNav())

        spine = ["nav"] + self.chapters
        if self.has_cover:
            spine.insert(0, "cover")

        self.book.spine = spine

    def _add_css(self) -> None:
        style = epub.EpubItem(
            uid="style_nav",
            file_name="style/nav.css",
            media_type="text/css",
            content=READER_CSS,
        )

        self.book.add_item(style)


def _anchor_for(href: str) -> str:
    """
    Turn a page's path into an id usable as a link target.

    Args:
        href: Page path as written in the navigation.

    Returns:
        An XML name unique to that page.
    """
    return "s-" + re.sub(r"[^A-Za-z0-9_-]", "-", href.removesuffix(".html"))


def _rewrite_gloss_ids(onclick: str, anchors: dict[str, str]) -> str:
    """
    Point glossary popup handlers at their target's prefixed ID.

    Args:
        onclick: The element's handler, if it has one.
        anchors: Map from original IDs/names to their book values.

    Returns:
        The handler with any `glosspop` ID argument remapped.
    """

    def replace(match: re.Match) -> str:
        anchor = anchors.get(match.group(3), match.group(3))
        return match.group(1) + match.group(2) + anchor + match.group(2)

    return GLOSS_POP.sub(replace, onclick)


def _nodes_to_toc(nodes: list) -> list:
    """
    Convert the intermediate navigation tree into ebooklib's TOC format.

    Args:
        nodes: Nodes holding a title, a target and their children.

    Returns:
        Nested list of `epub.Link` and `(epub.Section, children)` pairs.
    """
    toc = []
    for node in nodes:
        if node["children"]:
            toc.append(
                (
                    epub.Section(node["title"], href=node["href"]),
                    _nodes_to_toc(node["children"]),
                )
            )
            continue

        toc.append(epub.Link(node["href"], node["title"], uid=node["href"]))

    return toc


class MeaningnessEbook:
    """
    Parse a downloaded meaningness.com mirror and build the book out of it.
    """

    def __init__(self, html_root: Path, image_cache: Path):
        """
        Args:
            html_root: Directory holding the wget mirror (contains index.html).
            image_cache: Directory used to cache remotely hosted images.
        """
        self.html_root = html_root
        self.image_cache = image_cache
        self._added_images: set[str] = set()
        self.link_map: dict[str, str] = {}

        self.book = BookGenerator(BOOK_TITLE)
        self._add_metadata()
        self._add_cover()

        entries = self.parse_toc_entries()
        pages = self._convert_pages(entries)
        parts = self._group_into_parts(entries, pages)

        self._assign_targets(parts)
        self._rewrite_links(pages)
        self._build_documents(parts, pages)

        self.book.toc = self._build_toc(entries)

    def _add_metadata(self) -> None:
        """
        Fill in the metadata a complete epub is expected to carry.

        Note that the old code emitted a `dc:generator` element, which is not
        part of Dublin Core at all; the generator belongs in a plain `<meta>`.
        """
        self.book.set_identifier(BOOK_IDENTIFIER)
        self.book.set_language(BOOK_LANGUAGE)
        self.book.set_direction("ltr")
        self.book.add_author(BOOK_AUTHOR, file_as=BOOK_AUTHOR_FILE_AS, role="aut")

        self.book.add_metadata("DC", "publisher", BOOK_PUBLISHER)
        self.book.add_metadata("DC", "source", SOURCE_URL)
        self.book.add_metadata("DC", "rights", BOOK_RIGHTS)
        self.book.add_metadata("DC", "description", BOOK_DESCRIPTION)
        self.book.add_metadata("DC", "date", self._mirror_date())
        self.book.add_metadata(
            None, "meta", "", {"name": "generator", "content": PROJECT_URL}
        )

    def _mirror_date(self) -> str:
        """
        Return the date the mirror was downloaded.

        wget rewrites index.html once the whole run finishes, so its timestamp
        is a good proxy for when the snapshot was taken.

        Returns:
            The timestamp formatted as `YYYY-MM-DDThh:mm:ssZ`.
        """
        mtime = (self.html_root / "index.html").stat().st_mtime
        stamp = datetime.fromtimestamp(mtime, tz=UTC)

        return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _add_cover(self) -> None:
        """
        Draw the cover instead of reusing the site's banner logo.
        """
        self.book.set_cover("cover.svg", COVER_SVG.encode("utf-8"))

    def _parse_index(self) -> Tag:
        """
        Parse index.html and return the element holding the table of contents.

        Returns:
            The first tag matching any of `TOC_SELECTORS`.

        Raises:
            ValueError: When the navigation element is not present, which means
                the site structure changed and the parser needs an update.
        """
        index_path = self.html_root / "index.html"
        dom = dhtmlparser3.parse(index_path.read_text(encoding="utf-8"))

        for name, params in TOC_SELECTORS:
            hits = dom.find(name, params)
            if hits:
                logger.info("Table of contents found as <%s %s>", name, params)
                return hits[0]

        expected = ", ".join(f"<{n} {p}>" for n, p in TOC_SELECTORS)
        raise ValueError(
            f"No table of contents ({expected}) found in {index_path}; the "
            f"site structure has changed and make.py needs to be updated."
        )

    def parse_toc_entries(self) -> list[tuple[int, str, str]]:
        """
        Read the book's reading order out of the navigation tree.

        Depth is taken from how many lists an entry sits inside, and the order
        is the order the links appear in; deriving both from the markup rather
        than from CSS classes survives the site's periodic redesigns.

        Returns:
            One `(depth, href, title)` per navigation entry, in reading order.
        """
        logger.info("Parsing book contents..")

        nav = self._parse_index()
        nav.double_link()

        entries = []
        seen = set()
        for a_el in nav.find("a"):
            href = a_el.parameters.get("href")
            if not href or href in seen:
                continue

            seen.add(href)

            depth = 0
            node = a_el.parent
            while node is not None and node is not nav:
                if getattr(node, "name", None) in ("ul", "ol"):
                    depth += 1
                node = node.parent

            title = a_el.content_without_tags().strip() or href
            entries.append((depth, href, title))

        logger.info("Found %d entries in the navigation", len(entries))

        return entries

    def convert_page(self, article_path: str) -> dict | None:
        """
        Turn a single downloaded page into a fragment of the book.

        Args:
            article_path: Relative path of the .html file inside the mirror.

        Returns:
            A dict with the page's title, its content tree and the length of
            its plain text, or None when the file is missing.
        """
        full_path = self.html_root / article_path
        if not full_path.is_file():
            logger.error("%s is not a file, skipping!", full_path)
            return None

        logger.info("Converting %s", article_path)

        dom = dhtmlparser3.parse(
            full_path.read_text(encoding="utf-8", errors="replace")
        )

        titles = dom.find("title")
        title = article_path
        if titles:
            title = titles[0].content_str().replace(" | Meaningness", "", 1).strip()

        bodies = dom.find("body")
        if not bodies:
            logger.error("No <body> in %s, skipping!", full_path)
            return None

        content = self.extract_content(bodies[0], full_path)
        self._sanitize_attributes(content)
        self._inline_images(content, article_path)
        anchors = self._namespace_anchors(content, article_path)

        return {
            "title": title,
            "tag": content,
            "length": len(content.content_without_tags().strip()),
            "anchors": anchors,
        }

    @staticmethod
    def _namespace_anchors(content: Tag, article_path: str) -> dict[str, str]:
        """
        Prefix all IDs and named anchors on a page so pages can share a document.

        Pages are later concatenated into one XHTML file, so an ID such as
        `fn_1` would otherwise recur in every merged page and fragment links
        would resolve to the first page's element. Existing links are rewritten
        from the returned original-to-prefixed map.

        Args:
            content: Parsed page content, modified in place.
            article_path: Relative path of the page inside the mirror.

        Returns:
            Map from each original ID/name to its prefixed value in the book.
        """
        prefix = _anchor_for(article_path) + "--"
        anchors: dict[str, str] = {}
        used: set[str] = set()

        def unique_anchor(original: str) -> str:
            candidate = prefix + original
            suffix = 2
            while candidate in used:
                candidate = f"{prefix}{original}-{suffix}"
                suffix += 1
            used.add(candidate)
            return candidate

        for element in content.depth_first_iterator():
            if not isinstance(element, Tag):
                continue

            assigned: dict[str, str] = {}
            attributes = ["id", "name"] if element.name == "a" else ["id"]
            for attribute in attributes:
                original = element.parameters.get(attribute)
                if not original:
                    continue
                if original in assigned:
                    prefixed = assigned[original]
                elif original not in anchors:
                    prefixed = unique_anchor(original)
                    anchors[original] = prefixed
                    assigned[original] = prefixed
                else:
                    prefixed = unique_anchor(original)
                    assigned[original] = prefixed
                element.parameters[attribute] = prefixed

        return anchors

    def _convert_pages(self, entries: list[tuple[int, str, str]]) -> dict:
        """
        Convert every page named by the navigation.

        Args:
            entries: Navigation entries as returned by `parse_toc_entries()`.

        Returns:
            Maps the page's href to its fragment.
        """
        pages = {}
        for _depth, href, _title in entries:
            page = self.convert_page(href)
            if page is not None:
                pages[href] = page

        return pages

    def _group_into_parts(
        self, entries: list[tuple[int, str, str]], pages: dict
    ) -> list[list[str]]:
        """
        Merge consecutive pages into parts big enough to read continuously.

        Most pages hold only a few paragraphs, and every separate document is a
        visible break in a reader's continuous flow mode. A part is closed only
        once it holds `MIN_PART_CHARS` and the next entry starts a new
        top-level section, so merging never runs across a section boundary.

        Args:
            entries: Navigation entries, in reading order.
            pages: Converted fragments, keyed by href.

        Returns:
            One list of hrefs per generated document.
        """
        parts = []
        current: list[str] = []
        length = 0

        for depth, href, _title in entries:
            page = pages.get(href)
            if page is None:
                continue

            if current and depth == 0 and length >= MIN_PART_CHARS:
                parts.append(current)
                current = []
                length = 0

            current.append(href)
            length += page["length"]

        if current:
            parts.append(current)

        return parts

    def _assign_targets(self, parts: list[list[str]]) -> None:
        """
        Work out where each original page ends up inside the merged book.

        Args:
            parts: Grouped hrefs, one list per generated document.
        """
        for index, part in enumerate(parts):
            file_name = f"part-{index:03d}.xhtml"
            for href in part:
                self.link_map[href] = f"{file_name}#{_anchor_for(href)}"

    def _rewrite_links(self, pages: dict) -> None:
        """
        Point every link at its new home, inside the book or out on the web.

        Args:
            pages: Converted fragments, modified in place.
        """
        rewritten = 0
        externalised = 0
        glosses = 0

        for href, page in pages.items():
            base = posixpath.dirname(href)
            for a_el in page["tag"].find("a"):
                target = a_el.parameters.get("href")
                if not target or target.startswith(("http", "mailto:")):
                    continue

                if target.startswith("#"):
                    fragment = unquote(target[1:])
                    a_el.parameters["href"] = "#" + page["anchors"].get(
                        fragment, fragment
                    )
                    continue

                path, _, fragment = target.partition("#")
                if not path:
                    continue

                resolved = posixpath.normpath(posixpath.join(base, unquote(path)))
                if resolved in self.link_map:
                    document = self.link_map[resolved].split("#", 1)[0]
                    fragment = unquote(fragment)
                    anchor = (
                        pages[resolved]["anchors"].get(fragment, _anchor_for(resolved))
                        if fragment
                        else _anchor_for(resolved)
                    )
                    a_el.parameters["href"] = f"{document}#{anchor}"
                    rewritten += 1
                    continue

                a_el.parameters["href"] = SOURCE_URL + resolved.removesuffix(".html")
                externalised += 1

            for tag in page["tag"].depth_first_iterator():
                if not isinstance(tag, Tag):
                    continue
                onclick = tag.parameters.get("onclick")
                if not onclick:
                    continue
                updated = _rewrite_gloss_ids(onclick, page["anchors"])
                if updated != onclick:
                    tag.parameters["onclick"] = updated
                    glosses += 1

        logger.info(
            "Rewrote %d internal links and %d glossary references, sent %d to the web",
            rewritten,
            glosses,
            externalised,
        )

    def _build_documents(self, parts: list[list[str]], pages: dict) -> None:
        """
        Turn each group of pages into one epub document.

        Args:
            parts: Grouped hrefs, one list per document.
            pages: Converted fragments, keyed by href.
        """
        for index, part in enumerate(parts):
            sections = []
            for href in part:
                page = pages[href]
                sections.append(
                    '<section id="{}">\n{}\n</section>'.format(
                        _anchor_for(href), page["tag"].content_str()
                    )
                )

            document = epub.EpubHtml(
                title=pages[part[0]]["title"], file_name=f"part-{index:03d}.xhtml"
            )
            document.media_type = "application/xhtml+xml"
            document.content = "\n".join(sections)

            self.book.add_chapter(document)

        logger.info("Merged %d pages into %d documents", len(pages), len(parts))

    def _build_toc(self, entries: list[tuple[int, str, str]]) -> list:
        """
        Rebuild the navigation tree over the merged documents.

        Args:
            entries: Navigation entries, in reading order.

        Returns:
            Nested structure accepted by ebooklib as `book.toc`.
        """
        root: list = []
        stack: list = [(-1, root)]

        for depth, href, title in entries:
            if href not in self.link_map:
                continue

            node = {"title": title, "href": self.link_map[href], "children": []}
            while len(stack) > 1 and stack[-1][0] >= depth:
                stack.pop()

            stack[-1][1].append(node)
            stack.append((depth, node["children"]))

        return _nodes_to_toc(root)

    def extract_content(self, body: Tag, source: Path) -> Tag:
        """
        Return the chapter's own content, with the site frame taken out.

        Args:
            body: The page's `<body>`, modified in place.
            source: Path of the page, used for reporting.

        Returns:
            The `<main>` element when the page has one, otherwise the whole
            body with the frame elements removed.
        """
        for name, params in FRAME_SELECTORS:
            for element in body.find(name, params):
                element.replace_with(Tag(""))

        mains = body.find("main")
        if mains:
            return mains[0]

        logger.warning("No <main> in %s, falling back to <body>", source)

        return body

    def _sanitize_attributes(self, root: Tag) -> None:
        """
        Make every attribute in the tree expressible as XHTML.

        The site's markup is hand-written and occasionally malformed, which
        leaves the parser holding attributes that cannot be serialised into
        well-formed XML: names that are not XML names, values holding a bare
        `&`, and valueless attributes that would be written out bare.

        Args:
            root: Subtree to clean up, modified in place.
        """
        for tag in root.depth_first_iterator():
            if not isinstance(tag, Tag) or not tag.parameters:
                continue

            cleaned = {}
            for name, value in tag.parameters.items():
                if not XML_NAME.fullmatch(name):
                    logger.debug("Dropping malformed attribute %r", name)
                    continue

                if value == "":
                    if name.lower() not in BOOLEAN_ATTRIBUTES:
                        continue

                    value = name

                cleaned[name] = BARE_AMPERSAND.sub("&amp;", value).replace("<", "&lt;")

            tag.parameters.clear()
            tag.parameters.update(cleaned)

    def _inline_images(self, body: Tag, article_path: str) -> None:
        """
        Replace every `<img>` source with an image embedded into the epub.

        Args:
            body: Page body, modified in place.
            article_path: Relative path of the page, used to fix relative links.
        """
        for img in body.find("img"):
            src = img.parameters.get("src")
            if not src:
                continue

            if src.startswith("../"):
                src = src.replace("../", "")

            if src.startswith("http://") or src.startswith("https://"):
                epub_img = self._inline_remote_image(src)
            else:
                epub_img = self._inline_local_image(img, src)

            if epub_img is None:
                img.replace_with(Tag(""))
                continue

            if epub_img.file_name not in self._added_images:
                self._added_images.add(epub_img.file_name)
                self.book.add_image(epub_img)

            img.parameters["src"] = epub_img.file_name

    def _inline_remote_image(self, src: str) -> epub.EpubImage | None:
        """
        Download a remotely hosted image and cache it on disk.

        Args:
            src: Absolute image URL.

        Returns:
            The epub image, or None when the download failed.
        """
        digest = hashlib.sha256(src.encode("utf-8")).hexdigest()
        suffix = src.rsplit(".", 1)[-1].split("?")[0][:8]
        cached_path = self.image_cache / f"{digest}.{suffix}"

        if not cached_path.exists():
            logger.info("Downloading remote image %s", src)

            resp = requests.get(src, timeout=30)
            if not resp.ok:
                logger.error("Failed to download %s: HTTP %s", src, resp.status_code)
                return None

            cached_path.write_bytes(resp.content)

        epub_img = epub.EpubImage()
        epub_img.file_name = str(cached_path)
        epub_img.content = cached_path.read_bytes()

        logger.info("Remote image %s added as %s", src, epub_img.file_name)

        return epub_img

    def _inline_local_image(self, img: Tag, src: str) -> epub.EpubImage | None:
        """
        Embed an image that is part of the downloaded mirror.

        Args:
            img: The `<img>` tag, modified in place.
            src: Relative path of the image inside the mirror.

        Returns:
            The epub image, or None when the file is missing.
        """
        image_path = self.html_root / src.lstrip("/")
        if not image_path.is_file():
            logger.error("File %s doesn't exist, skipping!", image_path)
            return None

        epub_img = epub.EpubImage()
        epub_img.file_name = src
        epub_img.content = image_path.read_bytes()

        if "style" in img.parameters:
            del img.parameters["style"]

        logger.info("Local image %s added", epub_img.file_name)

        return epub_img

    def generate_ebook(self, path: Path) -> None:
        return self.book.generate_ebook(path)


def put_ebook_together(html_path: Path, output: Path, image_cache: Path) -> None:
    """
    Build the epub out of a downloaded mirror.

    Args:
        html_path: Directory with the wget mirror.
        output: Destination .epub path.
        image_cache: Directory used to cache remote images.
    """
    image_cache.mkdir(parents=True, exist_ok=True)

    book = MeaningnessEbook(html_path, image_cache)
    book.generate_ebook(output)

    logger.info("Written %s (%d bytes)", output, output.stat().st_size)


def main() -> None:
    """
    Command line entrypoint.
    """
    _setup_logging()

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "PATH",
        type=Path,
        help="Path to the directory with the downloaded meaningness.com mirror.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Path of the generated epub. Default `{DEFAULT_OUTPUT}`.",
    )
    parser.add_argument(
        "--image-cache",
        type=Path,
        default=DEFAULT_IMAGE_CACHE,
        help=f"Where to cache remote images. Default `{DEFAULT_IMAGE_CACHE}`.",
    )
    args = parser.parse_args()

    put_ebook_together(args.PATH, args.output, args.image_cache)


if __name__ == "__main__":
    main()
