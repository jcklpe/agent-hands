"""Structure and cell detail over synthetic Sheets responses; no account or network."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import detail


def run(view, *args):
    name = "sheet-structure.json" if view == "inspect" else "sheet-cells.json"
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = detail.main([view, "example", "synthetic-sheet", str(ROOT / "tests" / "fixtures" / name), "--range", "'Budget'!B3:C6", *args])
    return code, out.getvalue()


class Structure(unittest.TestCase):
    def test_tabs_ranges_and_features(self):
        value = json.loads(run("inspect", "--json")[1])
        self.assertEqual(value["named_ranges"], [{"name": "Totals", "range": "'It''s data'!B2:B4"}])
        data, hidden, chart_tab = value["tabs"]
        self.assertEqual((data["rows"], data["columns"], data["frozen_rows"], data["hidden"]), (100, 30, 1, False))
        self.assertEqual((data["merged"], data["filter"], data["banded"]), (["A1:C1"], "A1:C10", []))
        self.assertEqual(data["conditional_formats"], [{"ranges": ["AA2:AB9"], "rule": "NUMBER_GREATER(5)"}, {"ranges": ["B"], "rule": "color scale"}])
        self.assertEqual(data["protected"], [{"range": "'It''s data'", "description": "Whole tab", "warning_only": True}])
        self.assertEqual(data["tables"][0]["columns"], [{"name": "Item", "type": None}, {"name": "Cost", "type": "CURRENCY"}])
        self.assertEqual((data["grouped_rows"], data["grouped_columns"], data["slicers"][0]["range"]), (["3:5"], ["D:E"], "A1:B4"))
        self.assertEqual((hidden["hidden"], chart_tab["type"], chart_tab["rows"]), (True, "OBJECT", None))

    def test_charts_name_their_type_place_and_sources(self):
        column, pie = json.loads(run("inspect", "--json")[1])["tabs"][0]["charts"]
        self.assertEqual((column["title"], column["kind"], column["type"], column["at"], column["axes"]), ("Costs by item", "basicChart", "COLUMN", "E3", [{"position": "BOTTOM_AXIS", "title": "Item"}]))
        self.assertEqual(column["sources"], [{"role": "domain", "ranges": ["'It''s data'!A1:A4"]}, {"role": "series", "ranges": ["'Hidden'!B1:B4"]}])
        self.assertEqual((pie["kind"], pie["sources"], pie["at"]), ("pieChart", [{"role": "series", "ranges": ["'It''s data'!B"]}], None))

    def test_text_names_what_it_leaves_out(self):
        text = run("inspect")[1]
        for expected in ("Connected data sources: 1", "## Hidden\n- 5 rows × 2 columns, hidden", "## Chart tab\n- object", "- Chart 5 “Costs by item” (COLUMN basicChart) at E3; domain: 'It''s data'!A1:A4; series: 'Hidden'!B1:B4; alt text: Bars", "Protected: 'It''s data' (warning only) — Whole tab", "comments and edit history are not requested"):
            self.assertIn(expected, text)


class Cells(unittest.TestCase):
    def cells(self, *args):
        value = json.loads(run("cells", "--json", *args)[1])
        return value, {c["cell"]: c for c in value["tabs"][0]["cells"]}

    def test_formulas_values_formats_and_errors(self):
        _, found = self.cells()
        self.assertEqual(found["B3"], {"cell": "B3", "formula": "=SUM(A1:A2)", "shown": "$1,234.50", "value": 1234.5, "number_format": '"$"#,##0.00', "style": ["bold", "text accent1", "fill #ff0000"], "note": "Check\nthis"})
        self.assertEqual(found["C3"]["error"], {"type": "DIVIDE_BY_ZERO", "message": "Division by zero"})

    def test_part_styles_count_utf16_and_links_chips_and_rules_are_kept(self):
        _, found = self.cells()
        self.assertEqual(found["B4"]["text_runs"], [{"text": "bold", "style": ["bold"], "link": None}, {"text": "link", "style": [], "link": "https://example.com/a"}])
        self.assertEqual(found["B5"]["validation"], {"rule": "ONE_OF_LIST(Yes, No)", "strict": True, "message": None})
        self.assertEqual((found["C5"]["chips"], found["C5"]["link"]), (["https://docs.example/plan"], "https://docs.example/plan"))
        self.assertEqual(found["B6"]["pivot_table"], {"source": "'Budget'!A1:D9", "rows": 1, "columns": 0, "values": ["SUM of source column 3"]})

    def test_formatting_alone_is_not_content_and_hidden_and_merged_areas_are_named(self):
        value, found = self.cells()
        tab = value["tabs"][0]
        self.assertNotIn("C4", found)
        self.assertEqual((tab["returned"], tab["hidden_rows"], tab["hidden_columns"], tab["merged"]), (["B3:C6"], ["4:5"], ["C"], ["A5:B5"]))
        self.assertEqual((value["cells_with_content"], value["cells_shown"], value["range"]), (6, 6, "'Budget'!B3:C6"))

    def test_the_limit_is_stated(self):
        value, found = self.cells("--limit", "2")
        self.assertEqual((value["cells_with_content"], value["cells_shown"], list(found)), (6, 2, ["B3", "C3"]))
        self.assertIn("2 of 6 cells with content shown; narrow the range or raise --limit", run("cells", "--limit", "2")[1])
        text = run("cells")[1]
        self.assertIn('- B3: `=SUM(A1:A2)` → "$1,234.50" value 1234.5 [bold; text accent1; fill #ff0000] format "\\"$\\"#,##0.00" note "Check\\nthis"', text)
        self.assertIn("part \"bold\" (bold)", text)

    def test_unexpected_responses_are_refused(self):
        path = ROOT / "tests" / "fixtures" / "sheet-values.json"
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(detail.main(["cells", "example", "x", str(path)]), 1)


if __name__ == "__main__":
    unittest.main()
