from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from openpyxl import Workbook

from geoview.src.table_preview import table_preview


class TablePreviewTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_full_well_export(self):
        path = self.root / "wells.csv"
        header = "WELL,DATE,WBHP,WOPR,WWPR,WGPR,WWIR,WGIR\n"
        path.write_text(header + "".join(f"PROD{i},2021-04-23,395,1,0,0,0,0\n" for i in range(1452)))
        view = table_preview(path)
        self.assertEqual(view.count("<th>"), 8)
        self.assertEqual(view.count("<td>"), 1452 * 8)
        self.assertIn("PROD1451", view)
        self.assertNotIn("Next", view)

    def test_pagination_keeps_wide_rows_and_theme(self):
        path = self.root / "data.tsv"
        path.write_text("\t".join(f"col{i}" for i in range(100)) + "\n"
                        + "".join(f"{row}\t" + "0\t" * 98 + f"end{row}\n" for row in range(501)))
        first = table_preview(path, dark=True)
        self.assertIn("end499", first)
        self.assertNotIn("end500", first)
        self.assertIn("?page=1&amp;dark", first)
        last = table_preview(path, page=1)
        self.assertEqual(last.count("<td>"), 100)
        self.assertIn("end500", last)
        self.assertIn("Previous", last)

    def test_multiline_csv_preserves_identifiers_and_escapes_html(self):
        path = self.root / "readings.csv"
        path.write_bytes(b'code;note\n001;"<tag>\ntext"\n')
        view = table_preview(path)
        self.assertIn("<td>001</td>", view)
        self.assertIn("&lt;tag&gt;\ntext", view)

    def test_excel_wide_sheet(self):
        path = self.root / "data.xlsx"
        book = Workbook()
        book.active.append([f"C{i}" for i in range(85)])
        book.active.append([None] * 84 + ["001"])
        book.save(path)
        book.close()
        view = table_preview(path)
        self.assertIn("<th>C84</th>", view)
        self.assertIn("<td>001</td>", view)
