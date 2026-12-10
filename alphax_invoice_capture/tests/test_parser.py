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

    def test_wrapped_descriptions(self):
        with open(os.path.join(HERE, "fixture_wrapped_lines.txt"), encoding="utf-8") as fh:
            d = parse_invoice_text(fh.read())
        self.assertEqual(len(d["lines"]), 10)
        self.assertEqual(d["lines"][0]["description"],
                         "Creative concept and branding for CPC day including graphical theme")
        self.assertEqual(round(sum(l["taxable_amount"] for l in d["lines"]), 2), d["total_excl_vat"])
        self.assertFalse(d.get("lines_from_summary"))

    def test_dedupe_and_draft(self):
        from alphax_invoice_capture.parser.zatca_text import dedupe

        self.assertEqual(dedupe("C/HARAM/CONT/2024/7428 C/HARAM/CONT/2024/7428"), "C/HARAM/CONT/2024/7428")
        self.assertEqual(dedupe("Drone Polite Drone Polite"), "Drone Polite")
        d = parse_invoice_text("Tax Invoice\nInvoice # 6020XXXXXX\nTotal (Excluding Vat) 10.00\n")
        self.assertTrue(d["is_draft"])

    def test_document_kind(self):
        from alphax_invoice_capture.parser.zatca_text import detect_document_kind

        self.assertEqual(self.data["document_kind"], "Invoice")
        self.assertEqual(detect_document_kind("PURCHASE ORDER\nPO No: 55"), "Purchase Order")
        self.assertEqual(detect_document_kind("Delivery Note DN-9"), "Delivery Note")
        self.assertEqual(detect_document_kind("عرض سعر"), "Quotation")
        self.assertEqual(detect_document_kind("Credit Note\nInvoice ref"), "Credit Note")

    def test_arabic_only_descriptions(self):
        with open(os.path.join(HERE, "fixture_arabic_lines.txt"), encoding="utf-8") as fh:
            d = parse_invoice_text(fh.read())
        self.assertEqual(len(d["lines"]), 9)
        self.assertEqual(d["lines"][0]["description"], "تصوير جوي درون")
        self.assertNotIn("Item", [l["description"] for l in d["lines"]])
        self.assertEqual(d["original_ref"], "11111-11532-0930024162")


if __name__ == "__main__":
    unittest.main()
