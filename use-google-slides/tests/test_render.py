"""The Slides reader over one synthetic presentation; no account or network."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import render

FIXTURE = ROOT / "tests" / "fixtures" / "presentation.json"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = render.main([args[0], "example", "synthetic-deck", "--data", str(FIXTURE), *args[1:]])
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


class Slides(unittest.TestCase):
    def value(self, *args):
        code, out, _ = run("read", "--json", *args)
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_title_comes_first_and_the_rest_follows_position(self):
        first = self.value()["slides"][0]
        self.assertEqual([e["id"] for e in first["elements"]], ["title", "rule", "image", "body"])
        self.assertEqual((first["title"], first["layout"], first["skipped"]), ("Welcome", "Title and body", False))
        self.assertEqual(first["elements"][3]["position"], {"x": 20.0, "y": 100.0, "width": 236.2, "height": 236.2})

    def test_rotation_and_groups_give_positions_on_the_slide(self):
        first, second = self.value()["slides"]
        self.assertEqual(next(e for e in first["elements"] if e["id"] == "image")["position"], {"x": 350.0, "y": 10.0, "width": 50.0, "height": 100.0})
        group = next(e for e in second["elements"] if e["id"] == "group")
        self.assertEqual([c["position"]["x"] for c in group["elements"][:2]], [160.0, 110.0])

    def test_text_keeps_lists_links_styles_and_line_breaks(self):
        body = self.value()["slides"][0]["elements"][3]["paragraphs"]
        self.assertEqual([(p["text"], p.get("level")) for p in body], [("Read the guide today", 0), ("then see the table", 1), ("One\nline below", None)])
        self.assertEqual(body[0]["runs"], [{"start": 9, "text": "guide", "style": ["bold"], "link": "https://example.com/guide"}])
        text = run("read")[1]
        self.assertIn("- Read the [guide](https://example.com/guide) today\n  - then see the table (to slide 2)\nOne\nline below\n", text)

    def test_notes_tables_media_and_unknown_content(self):
        text = run("read")[1]
        self.assertIn("Speaker notes:\n> Say hello first.\n", text)
        self.assertIn("| Wide \\| head |  |\n| --- | --- |\n| a |  |\nMerged cells: row 1 column 1 spans 1 × 2", text)
        self.assertLess(text.index("first"), text.index("second"))
        for expected in ("[image: Logo — A round mark]", "[video https://www.youtube.com/watch?v=abc123]", "[chart 7 from spreadsheet synthetic-sheet]", "[word art: Wow]", "[content this reader does not recognize]", "[1 shapes or lines without text]", "(skipped when presenting)", "not a declared reading order"):
            self.assertIn(expected, text)

    def test_temporary_and_source_addresses_never_appear(self):
        for output in (run("read")[1], json.dumps(self.value()), run("outline", "--json")[1]):
            self.assertNotIn("secret", output)

    def test_outline_and_slide_selection(self):
        code, text, _ = run("outline")
        self.assertIn("\n\n- 1. Welcome (Title and body) — notes: 3 words\n- 2. (no title; starts “second”) (skipped when presenting)\n", text.replace("first", "second"))
        self.assertEqual([s["number"] for s in self.value("--slide", "2")["slides"]], [2])
        self.assertEqual(run("read", "--slide", "3")[0], 1)
        self.assertEqual(run("read", "--slide", "0")[0], 2)
        self.assertEqual(run("outline", "--slide", "1")[0], 2)


if __name__ == "__main__":
    unittest.main()
