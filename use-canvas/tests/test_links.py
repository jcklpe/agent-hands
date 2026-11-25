"""The offline link inventory over a synthetic export; it never opens an address."""
import json
import unittest

from canvas_fixture import ORIGIN
import test_cli

BODY = f"""<p>Read <a href="https://publisher.example/book?id=9&amp;token=secret"><em>Example</em> chapter</a> and <a href="/courses/123/files/900/download?verifier=ephemeral">the slides</a>.</p>
<ul><li><a href="/courses/123/assignments/456">the task</a></li><li><a href="https://proxy.example/login?url=https://journal.example/a">article</a></li></ul>
<table><tr><th>Week</th><th>Link</th></tr><tr><td>1</td><td><a href="/courses/123/external_tools/5">tool</a></td></tr></table>
<p><a href="mailto:teacher@example.edu">mail</a> <a href="#top">top</a> <a href="/courses/123/files/999">missing file</a> <a href="{ORIGIN}/about/1">profile</a></p>"""

WEEKS = """<p>Books are <a href="https://library.example/books">on this page</a>.</p>
<h3><strong>Week 2 - Methods</strong></h3>
<p><strong>AB</strong>.CH6 Micro approaches</p><ul><li><a href="https://zed.example/6-1">https://zed.example/6-1</a></li><li>video: <a href="https://alpha.example/v">https://alpha.example/v</a></li><li><a href="https://beta.example/b">https://beta.example/b</a></li></ul>
<p>Author, A. (2018). Methods. <em>Journal</em>, 3. <a href="https://doi.example/10.1">https://doi.example/10.1</a></p>
<h4>Extra</h4>
<p><a href="https://titled.example/t">Chapter 3</a> (pages 33-40)</p>
<p><a href="https://alone.example/x">https://alone.example/x</a></p>
<h3>Week 1 - Start</h3>
<p>Author, B. (2005). Typed. https://typed.example/a_(b)?id=1&amp;access_token=private.<br>Second line (see https://typed.example/c).</p>
<p><iframe src="https://video.example/embed"></iframe></p>
<table><tr><th>Topic</th><th>Link</th></tr><tr><td>Sampling</td><td><a href="https://table.example/s">https://table.example/s</a></td></tr><tr><td><a href="https://table.example/first">https://table.example/first</a></td><td>later</td></tr></table>"""


class LinksTest(unittest.TestCase):
    run_cli = test_cli.CliTest.run_cli

    def setUp(self):
        test_cli.CliTest.setUp(self)
        self.fixture.data["pages"][0]["body"] = BODY
        self.fixture.data["items"].append({"id": "199", "type": "ExternalUrl", "title": "Example publisher", "external_url": "https://publisher.example/chapter", "position": 9})
        self.fixture.data["items"].append({"id": "200", "type": "ExternalUrl", "title": "Week 2 readings", "external_url": f"{ORIGIN}/courses/123/pages/readings#week2", "position": 10})
        self.export = self.root / "snapshot"
        code, _, error = self.run_cli("export", "example", "--output", str(self.export))
        self.assertEqual(code, 0, error)
        self.before = {p: p.read_bytes() for p in self.export.rglob("*") if p.is_file()}
        self.sent = len(self.fixture.sent)

    def links(self, *args):
        code, output, error = self.run_cli("links", "--export", str(self.export), "--json", *args)
        self.assertEqual(code, 0, error)
        return json.loads(output)["courses"][0]

    def test_every_body_link_is_listed_with_its_category_and_place(self):
        rows = {r["title"]: r for r in self.links()["links"] if r["source"]["kind"] == "page"}
        self.assertEqual({t: r["category"] for t, r in rows.items()}, {"Example chapter": "external", "the slides": "canvas_file", "the task": "canvas_assignment", "article": "external", "tool": "external_tool", "mail": "other", "missing file": "canvas_file", "profile": "canvas_other"})
        self.assertEqual(rows["article"]["url"], "https://proxy.example/login?url=https%3A%2F%2Fjournal.example%2Fa")
        self.assertNotIn("secret", json.dumps(rows))
        self.assertNotIn("ephemeral", json.dumps(rows))
        self.assertEqual((rows["the slides"]["file"]["in_export"], rows["missing file"]["file"]), (True, {"id": "999", "in_export": False}))
        self.assertEqual((rows["article"]["source"]["title"], rows["article"]["source"]["modules"]), ("Overview", ["Week 1"]))

    def weeks(self):
        self.fixture.data["pages"][0]["body"] = WEEKS
        code, _, error = self.run_cli("export", "example", "--output", str(self.export))
        self.assertEqual(code, 0, error)
        return [r for r in self.links("--elsewhere")["links"] if r["source"]["kind"] == "page"]

    def test_links_keep_the_pages_order_headings_and_nearby_text(self):
        rows = {r["url"].removeprefix("https://"): r for r in self.weeks()}
        self.assertEqual(list(rows), ["library.example/books", "zed.example/6-1", "alpha.example/v", "beta.example/b", "doi.example/10.1", "titled.example/t", "alone.example/x", "typed.example/a_(b)?id=1", "typed.example/c", "table.example/s", "table.example/first"])
        near = {url: (r["headings"], r["beside"], r["above"]) for url, r in rows.items()}
        self.assertEqual(near["library.example/books"], ([], "Books are", None))
        self.assertEqual(near["zed.example/6-1"], (["Week 2 - Methods"], None, "AB.CH6 Micro approaches"))
        self.assertEqual(near["alpha.example/v"], (["Week 2 - Methods"], "video", None))
        self.assertEqual(near["beta.example/b"][2], "AB.CH6 Micro approaches")
        self.assertEqual(near["doi.example/10.1"], (["Week 2 - Methods"], "Author, A. (2018). Methods. Journal, 3.", None))
        self.assertEqual(near["titled.example/t"], (["Week 2 - Methods", "Extra"], "(pages 33-40)", None))
        self.assertEqual(near["alone.example/x"], (["Week 2 - Methods", "Extra"], None, None))
        self.assertEqual((near["table.example/s"], near["table.example/first"]), ((["Week 1 - Start"], None, "Sampling"), (["Week 1 - Start"], None, None)))

    def test_typed_addresses_are_listed_and_cleaned(self):
        rows = [r for r in self.weeks() if r["typed"]]
        self.assertEqual([(r["title"], r["url"], r["beside"]) for r in rows], [(None, "https://typed.example/a_(b)?id=1", "Author, B. (2005). Typed."), (None, "https://typed.example/c", "Second line (see")])
        self.assertTrue(all(r["headings"] == ["Week 1 - Start"] and r["category"] == "external" for r in rows))
        output = self.run_cli("links", "--export", str(self.export))[1]
        self.assertNotIn("private", output)
        self.assertNotIn("video.example", output)
        self.assertIn("### Week 2 - Methods › Extra\n- [external] Chapter 3 — (pages 33-40) — https://titled.example/t\n- [external] https://alone.example/x\n### Week 1 - Start\n- [external] Author, B. (2005). Typed. — https://typed.example/a_(b)?id=1 (typed as text)", output)
        self.assertIn("(under “AB.CH6 Micro approaches”) — https://zed.example/6-1", output)

    def test_module_links_and_the_elsewhere_filter(self):
        course = self.links("--elsewhere", "--course", "123")
        self.assertEqual({r["category"] for r in course["links"]}, {"external", "external_tool"})
        module = next(r for r in course["links"] if r["title"] == "Example publisher")
        self.assertEqual((module["url"], module["source"]["kind"], module["source"]["modules"]), ("https://publisher.example/chapter", "module_item", ["Week 1"]))
        self.assertNotIn("Week 2 readings", {r["title"] for r in course["links"]})
        self.assertEqual(next(r["category"] for r in self.links()["links"] if r["title"] == "Week 2 readings"), "canvas_page")
        self.assertGreater(course["counts"]["canvas_file"], 0)
        self.assertEqual(course["coverage"]["pages"], "complete")

    def test_it_reads_only_the_export_and_needs_no_account(self):
        (self.root / "canvas-accounts.json").unlink()
        self.env.unlink()
        first = self.links()
        self.assertEqual(first, self.links())
        self.assertEqual(len(self.fixture.sent), self.sent)
        self.assertEqual({p: p.read_bytes() for p in self.export.rglob("*") if p.is_file()}, self.before)
        readable = self.run_cli("links", "--export", str(self.export))[1]
        self.assertIn("A link is not the reading it points to", readable)

    def test_unrecognized_exports_and_courses_are_refused(self):
        self.assertEqual(self.run_cli("links", "--export", str(self.root))[0], 1)
        self.assertEqual(self.run_cli("links", "--export", str(self.root / "absent"))[0], 1)
        self.assertEqual(self.run_cli("links", "--export", str(self.export), "--course", "999")[0], 1)


if __name__ == "__main__":
    unittest.main()
