import frappe
from frappe import _
from frappe.model.document import Document


class InvoiceCapture(Document):
    def validate(self):
        for line in self.lines:
            line.currency = self.currency
        if self.status in ("Parsed", "Needs Review", "Duplicate") and not self.flags.from_engine:
            from alphax_invoice_capture import engine

            if self.company and self.direction:
                engine.set_status(self, engine.review(self))

    def after_insert(self):
        if self.pdf_file:
            frappe.enqueue(
                "alphax_invoice_capture.api.run_process", name=self.name,
                queue="short", enqueue_after_commit=True,
            )

    def on_trash(self):
        if self.journal_entry and frappe.db.get_value("Journal Entry", self.journal_entry, "docstatus") == 1:
            frappe.throw(_("Cancel Journal Entry {0} before deleting").format(self.journal_entry))
