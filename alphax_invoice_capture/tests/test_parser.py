import os
import unittest

from alphax_invoice_capture.parser.zatca_text import parse_invoice_text

HERE = os.path.dirname(__file__)


class TestParser(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(HERE, "fixture_ksa_invoice.txt"), encoding="utf-8") as fh:
            self.data = parse_invoice_text(fh.read())

    def test_header(self):
        d = self.data
        self.assertEqual(d["invoice_no"], "6020000008")
        self.assertEqual(d["invoice_date"], "2024-02-11")
        self.assertEqual(d["note_date"], "2025-07-28")
        self.assertEqual(d["seller_vat"], "311705508200003")
        self.assertEqual(d["buyer_vat"], "310526216710003")
        self.assertEqual(d["document_type"], "Invoice")

    def test_lines_and_totals(self):
        d = self.data
        self.assertEqual([l["description"] for l in d["lines"]],
                         ["Videographer", "Photographer", "Assistant", "Editing"])
        self.assertEqual(sum(l["taxable_amount"] for l in d["lines"]), 3500)
        self.assertEqual(d["vat_amount"], 525)
        self.assertEqual(d["due_amount"], 3500)
        self.assertEqual(d["grand_total"], 4025)

    def test_summary_fallback(self):
        d = parse_invoice_text("Tax Invoice\nInvoice # INV-9\nVat # 300000000000003\nVat # 311111111111113\n"
                               "Total (Excluding Vat) 1,000.00\nVAT Amount 150.00\nGrand Total 1,150.00\n")
        self.assertTrue(d.get("lines_from_summary"))
        self.assertEqual(d["lines"][0]["taxable_amount"], 1000)
        self.assertEqual(d["grand_total"], 1150)


if __name__ == "__main__":
    unittest.main()
