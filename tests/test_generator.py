import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

from make import MeaningnessEbook


class GeneratorTests(unittest.TestCase):
    def test_merged_pages_namespace_ids_and_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text(
                '<nav class="book-tree"><ul>'
                '<li><a href="first.html">First</a></li>'
                '<li><a href="second.html">Second</a></li></ul></nav>',
                encoding="utf-8",
            )
            (root / "first.html").write_text(
                "<html><head><title>First | Meaningness</title></head><body><main>"
                '<h1>First</h1><p id="detail">First text'
                '<a id="fn_mark_1" href="#fn_1">1</a></p>'
                '<p><span id="gloss0">First gloss '
                "<a href=\"#detail\" onclick=\"glosspop('term', 'gloss0'); "
                'return false;">term</a></span></p>'
                '<ol><li id="fn_1">First note <a href="#fn_mark_1">back</a></li></ol>'
                '<a name="legacy">Named</a><a href="#legacy">Go named</a>'
                '<a href="second.html#missing">Missing target fragment</a>'
                "</main></body></html>",
                encoding="utf-8",
            )
            (root / "second.html").write_text(
                "<html><head><title>Second | Meaningness</title></head><body><main>"
                '<h1>Second</h1><p id="detail">Second text'
                '<a id="fn_mark_1" href="#fn_1">1</a></p>'
                '<p><span id="gloss0">Second gloss '
                "<a href=\"#detail\" onclick=\"glosspop('term', 'gloss0'); "
                'return false;">term</a></span></p>'
                '<ol><li id="fn_1">Second note <a href="#fn_mark_1">back</a></li></ol>'
                '<a href="first.html#fn_mark_1">Cross-page note</a>'
                "</main></body></html>",
                encoding="utf-8",
            )
            book = MeaningnessEbook(root, root / "cache")
            output = root / "test.epub"
            book.generate_ebook(output)
            with ZipFile(output) as archive:
                doc = ET.fromstring(archive.read("EPUB/part-000.xhtml"))

            ids = [element.get("id") for element in doc.iter() if element.get("id")]
            names = [
                element.get("name") for element in doc.iter() if element.get("name")
            ]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertTrue(set(ids).isdisjoint(names))
            self.assertIn("s-first--fn_1", ids)
            self.assertIn("s-second--fn_1", ids)
            self.assertIn("s-first--fn_mark_1", ids)
            self.assertIn("s-second--fn_mark_1", ids)
            self.assertIn("s-first--legacy", names)

            hrefs = [
                element.get("href") for element in doc.iter() if element.get("href")
            ]
            self.assertIn("#s-first--fn_1", hrefs)
            self.assertIn("#s-second--fn_1", hrefs)
            self.assertIn("#s-first--fn_mark_1", hrefs)
            self.assertIn("#s-second--fn_mark_1", hrefs)
            self.assertIn("#s-first--legacy", hrefs)
            self.assertIn("part-000.xhtml#s-second", hrefs)

            onclicks = [
                element.get("onclick")
                for element in doc.iter()
                if element.get("onclick")
            ]
            self.assertIn(
                "glosspop('term', 's-first--gloss0'); return false;", onclicks
            )
            self.assertIn(
                "glosspop('term', 's-second--gloss0'); return false;", onclicks
            )
            self.assertNotIn("glosspop('term', 'gloss0'); return false;", onclicks)


if __name__ == "__main__":
    unittest.main()
