"""The project reader must expose only the edited public material."""

import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "_data/aincrad_notes.json"


class NoteBody(HTMLParser):
    """Bodies are trusted HTML in Liquid. Keep all media and links in dedicated fields."""

    tags = set("p h4 h5 ul ol li em strong code pre table thead tbody tr th td br".split())

    def handle_starttag(self, tag, attrs):
        if tag not in self.tags or attrs:
            raise ValueError(f"Unexpected markup in note body: {tag}, {attrs}")


class ProjectNotesTest(unittest.TestCase):
    def setUp(self):
        self.text = CONTENT.read_text(encoding="utf-8")
        self.chapters = json.loads(self.text)

    def test_public_sources_and_bodies(self):
        self.assertNotRegex(self.text, re.compile(
            r"file:|data:image|[a-z]:\\\\|(?<!\w)[a-z]:/|localhost|127\.0\.0\.1|chatgpt\.com/c/",
            re.IGNORECASE,
        ))
        ids = set()
        for chapter in self.chapters:
            self.assertRegex(chapter["id"], r"^group-\d+$")
            self.assertNotIn(chapter["id"], ids)
            ids.add(chapter["id"])
            for kind in ("notes", "resources"):
                for item in chapter[kind]:
                    key = (kind, item["n"])
                    self.assertNotIn(key, ids)
                    ids.add(key)
                    if kind == "notes":
                        parser = NoteBody()
                        parser.feed(item["body"])
                        parser.close()
                    for link in item["links"]:
                        url = urlsplit(link["url"])
                        self.assertTrue(link["label"] and url.hostname)
                        self.assertEqual(url.scheme, "https")
                        self.assertIsNone(url.username)

    def test_only_reviewed_diagram(self):
        images = [n["diagram"] for c in self.chapters for n in c["notes"] if "diagram" in n]
        self.assertEqual(images, ["/images/aincrad-gait.svg"])
        tree = ElementTree.parse(ROOT / images[0].lstrip("/"))
        for node in tree.iter():
            self.assertIn(node.tag.split("}")[-1], ("svg", "g", "rect", "path", "circle", "text", "title", "desc"))
            for key in node.attrib:
                self.assertFalse(key.lower().startswith("on") or key.endswith("href"))
