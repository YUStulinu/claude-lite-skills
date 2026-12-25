"""python test_pdftables.py: the tests, on PDFs that this file writes itself."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "scripts"))
import pdftables as T  # noqa: E402


def pdf(*pages: list[tuple[float, float, str]], image: bool = False) -> bytes:
    """Pages of (x, y from the top, text) in 10 point Courier, 6 points a letter. x < 0: the text ends at -x."""
    objects = ["<</Type/Catalog/Pages 2 0 R>>", None, "<</Type/Font/Subtype/Type1/BaseFont/Courier/Encoding/WinAnsiEncoding>>",
               "<</Type/XObject/Subtype/Image/Width 1/Height 1/ColorSpace/DeviceGray/BitsPerComponent 8/Length 1>>stream\nA\nendstream"]
    kids = []
    for items in pages:
        text = "q 500 0 0 700 40 40 cm /I Do Q\n" if image else ""
        for x, y, s in items:
            left = x if x >= 0 else -x - 6 * len(s)
            text += "BT /F 10 Tf %g %g Td (%s) Tj ET\n" % (left, 842 - y, s.replace("(", "\\(").replace(")", "\\)"))
        objects.append(f"<</Length {len(text)}>>stream\n{text}endstream")
        objects.append(f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents {len(objects)} 0 R/Resources<</Font<</F 3 0 R>>/XObject<</I 4 0 R>>>>>>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<</Type/Pages/Count {len(kids)}/Kids[{' '.join(kids)}]>>"
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objects, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(at) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010} 00000 n \n" for a in at)
    return (out + f"trailer<</Size {len(at) + 1}/Root 1 0 R>>\nstartxref\n{start}\n%%EOF").encode("cp1252")


def table(rows, y=100, step=20, xs=(50, -300, -400, -500)):
    return [(x, y + i * step, c) for i, r in enumerate(rows) for x, c in zip(xs, r) if c]


SALES = [["Item", "Qty", "Price", "Amount"], ["Bolt", "10", "1.50", "15.00"], ["Panel, large", "2", "1,200.00", "2,400.00"],
         ["Hinge", "4", "", "8.25"], ["Total", "16", "", "2,423.25"]]


class Tables(unittest.TestCase):
    def rows(self, *pages, **more):
        found, _ = T.find_tables(pdf(*pages), **more)
        return [t.rows for t in found]

    def test_simple(self):
        self.assertEqual(self.rows([(50, 60, "Sales in March"), *table(SALES)]), [SALES])

    def test_wrapped_cell(self):
        page = table(SALES[:2]) + [(50, 151, "Panel, large"), (50, 163, "and heavy"), (-300, 151, "2"), (-400, 151, "9.00"), (-500, 151, "18.00")] + table(SALES[3:], 192)
        self.assertEqual(self.rows(page)[0][2], ["Panel, large and heavy", "2", "9.00", "18.00"])

    def test_over_two_pages(self):
        first = [SALES[0]] + [["Bolt", str(i), "1.00", f"{i}.00"] for i in range(30)]
        second = [["Nut", str(i), "2.00", f"{2 * i}.00"] for i in range(9)]
        self.assertEqual(self.rows(table(first), table([SALES[0], *second], 60)), [first + second])
        self.assertEqual(self.rows(table(first), table(second, 60)), [first + second])
        self.assertEqual(len(self.rows(table(first), table(second, 60), join=False)), 2)

    def test_two_tables(self):
        other = [["Month", "Rent"], ["May", "5.00"], ["June", "6.00"], ["July", "7.00"]]
        got = self.rows(table(SALES) + [(50, 215, "Rent")] + table(other, 235, xs=(50, -200)))
        self.assertEqual(got, [SALES, other])

    def test_text_is_no_table(self):
        line = "the quick brown fox jumps over the lazy dog"
        self.assertEqual(self.rows([(50, 60 + 12 * i, line + " again and again") for i in range(30)]), [])
        self.assertEqual(self.rows([(x, 60 + 12 * i, line[i % 5:][:38]) for i in range(30) for x in (50, 310)]), [])

    def test_forced_columns(self):
        close = [(50, 100 + 20 * i, a) for i, a in enumerate(["AB 12", "CD 34", "EF 56"])]
        self.assertEqual(self.rows(close, forced={1: [65]}), [[["AB", "12"], ["CD", "34"], ["EF", "56"]]])

    def test_scan(self):
        found, facts = T.find_tables(pdf([], image=True))
        self.assertEqual((found, facts["scanned_pages"]), ([], [1]))


class RealDocuments(unittest.TestCase):
    """What manuals, listings and statistics reports got wrong."""

    def test_header_with_one_space_between_columns(self):
        rows = [["", "Murder", "Assault", "UrbanPop", "Rape"], ["Alabama", "13.2", "236", "58", "21.2"], ["Alaska", "10.0", "263", "48", "44.5"],
                ["Arizona", "8.1", "294", "80", "31.0"], ["Arkansas", "8.8", "190", "50", "19.5"]]
        found, _ = T.find_tables(pdf(table(rows, xs=(50, -186, -234, -288, -318))))
        self.assertEqual(found[0].rows, rows)

    def test_left_headings_over_right_numbers(self):
        items = [(50, 100, "Item"), (120, 100, "Quantity"), (180, 100, "Unit price"), (260, 100, "Value")]
        rows = [["Bolt", "10", "1.50", "15.00"], ["Hinge", "2", "4.10", "8.20"], ["Pump", "4", "9.90", "39.60"], ["Valve", "3", "2.00", "6.00"]]
        found, _ = T.find_tables(pdf(items + table(rows, y=120, xs=(50, -168, -254, -320))))
        self.assertEqual(found[0].rows, [["Item", "Quantity", "Unit price", "Value"], *rows])

    def test_numbers_against_the_words_of_the_next_column(self):
        rows = [["Item", "Balance", "City"], ["Bolt", "1,250.00", "Leeds"], ["Hinge", "20.10", "New York"], ["Pump", "9.90", "Cluj"], ["Valve", "302.00", "Leeds"], ["Tray", "7.00", "Cluj"]]
        found, _ = T.find_tables(pdf(table(rows[:1], xs=(50, 140, 206)) + table(rows[1:], y=120, xs=(50, -200, 206))))
        self.assertEqual(found[0].rows, rows)

    def test_thousands_with_a_space_stay_one_number(self):
        found, _ = T.find_tables(pdf(table([["Item", "2026"], ["Sales", "48 210"], ["Costs", "29 114"], ["Other", "19 096"], ["Rent", "11 402"]])))
        self.assertEqual(found[0].rows[1], ["Sales", "48 210"])

    def test_lists_and_code_are_no_tables(self):
        for first in ("+", "-", "1."):
            found, _ = T.find_tables(pdf(table([[first, f"plot{i} = make({i})"] for i in range(8)])))
            self.assertEqual(found, [], first)


class Numbers(unittest.TestCase):
    def test_values(self):
        for text, decimal, value in [("1,234.50", ".", "1234.5"), ("1.234,50", ",", "1234.5"), ("(29 114)", None, "-29114"), ("$1,200", ".", "1200"),
                                     ("12,5 %", ",", "0.125"), ("-3", None, "-3"), ("3-", None, "-3"), ("1 200,00 EUR", ",", "1200"), ("12,34,567.00", ".", "1234567"), ("0", None, "0")]:
            self.assertEqual(T.to_number(text, decimal)[0], value, text)

    def test_text_stays_text(self):
        for text in ("007", "12.05.2026", "2026-05-12", "1234567890123456", "192.168.1.1", "07 11 22 33", "12 34 567", "INV-1", "3 x 4", "", "5.00 CR", "1.2.3"):
            self.assertIsNone(T.to_number(text, None), text)

    def test_two_readings(self):
        self.assertRaises(ValueError, T.to_number, "1.234", None)
        t = T.Table(1, [["A", "B"], ["x", "1.234"], ["y", "5.678"]], [10], 0, 0)
        self.assertEqual(T.typed([t])[0][1][1], "1.234")
        self.assertIn("--decimal", t.notes[0])
        t = T.Table(1, [["A", "B"], ["x", "1.234"], ["y", "5,50"]], [10], 0, 0)
        self.assertEqual(T.typed([t])[0][1][1][0], "1234")

    def test_totals(self):
        t = T.Table(1, SALES, [10, 20, 30], 0, 0)
        self.assertTrue(all(x.startswith("ok") for x in T.check_totals(T.typed([t])[0])))
        wrong = [r[:] for r in SALES]
        wrong[-1][3] = "2,432.25"
        found = T.check_totals(T.typed([T.Table(1, wrong, [10, 20, 30], 0, 0)])[0])
        self.assertEqual([x[:7] for x in found], ["ok: row", "DIFFERS"])


class Command(unittest.TestCase):
    def test_extract(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            rows = [r[:] for r in SALES]
            rows[1][0] = "=1+1"
            (d / "a.pdf").write_bytes(pdf(table(rows)))
            run = lambda *a: subprocess.run([sys.executable, "-I", str(HERE / "scripts/pdftables.py"), *map(str, a)], capture_output=True, text=True, encoding="utf-8")
            done = run("extract", d / "a.pdf", "--csv", d / "csv")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["tables"][0]["rows"], 5)
            with zipfile.ZipFile(d / "a.xlsx") as z:
                for name in z.namelist():
                    ET.fromstring(z.read(name))
                sheet = z.read("xl/worksheets/sheet1.xml").decode()
            self.assertIn("<v>2423.25</v>", sheet)
            self.assertNotIn("<f>", sheet)
            with (d / "csv/table-1.csv").open(encoding="utf-8-sig", newline="") as f:
                self.assertEqual(list(csv.reader(f))[1], ["'=1+1", "10", "1.5", "15"])
            again = run("extract", d / "a.pdf")
            self.assertEqual((again.returncode, "already there" in again.stderr), (2, True))
            self.assertIn("[50-", run("show", d / "a.pdf", "--page", 1).stdout)
            (d / "eye.csv").write_text('Item,Amount\nA,"1,200.50"\nB,300.00\nTotal,"1,500.60"\n', encoding="utf-8")
            eye = run("build", d / "eye.csv", "-o", d / "eye.xlsx")
            self.assertEqual((eye.returncode, (d / "eye.xlsx").exists()), (0, True), eye.stderr)
            self.assertTrue(json.loads(eye.stdout)["tables"][0]["totals"][0].startswith("DIFFERS"))
            (d / "eye.csv").write_text("Item,Amount\nA,1,200.50\n", encoding="utf-8")
            self.assertEqual(run("build", d / "eye.csv", "--force").returncode, 2)
            (d / "b.pdf").write_bytes(b"no pdf")
            self.assertEqual(run("list", d / "b.pdf").returncode, 2)


if __name__ == "__main__":
    unittest.main()
