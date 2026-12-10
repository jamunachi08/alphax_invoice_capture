import frappe
from frappe import _
from frappe.model.document import Document


class InvoiceCapture(Document):
    def validate(self):
        for line in self.lines:
            line.currency = self.currency
        from alphax_invoice_capture import engine

        if self.status in ("Parsed", "Needs Review", "Duplicate") and self.company and self.direction:
            engine.set_status(self, engine.review(self))
        self.check_created_document(engine)

    def check_created_document(self, engine):
        """Edits after a document exists: update it while draft, refuse once submitted."""
        before = self.get_doc_before_save()
        dt, dn = engine.created_document(self)
        if not (before and dn) or engine.created_document(before) != (dt, dn):
            return  # nothing created yet, or the document was created in this very save
        if engine.fingerprint(before) == engine.fingerprint(self):
            return
        if self.payment_entry:
            frappe.throw(_("Payment Entry {0} exists. Cancel it before changing this capture.").format(
                self.payment_entry))
        docstatus = frappe.db.get_value(dt, dn, "docstatus")
        if docstatus == 1:
            frappe.throw(_("{0} {1} is already submitted, so these changes cannot reach it. "
                           "Use Actions → Cancel {0} & Edit, then create it again.").format(_(dt), dn))
        if docstatus == 0:
            self.flags.update_draft = True

    def on_update(self):
        if self.flags.update_draft:
            self.flags.update_draft = False
            from alphax_invoice_capture import engine

            engine.update_draft(self)

    def after_insert(self):
        if self.pdf_file:
            frappe.enqueue(
                "alphax_invoice_capture.api.run_process", name=self.name,
                queue="short", enqueue_after_commit=True,
            )

    def on_trash(self):
        if self.journal_entry and frappe.db.get_value("Journal Entry", self.journal_entry, "docstatus") == 1:
            frappe.throw(_("Cancel Journal Entry {0} before deleting").format(self.journal_entry))
        if self.target_name and frappe.db.get_value(self.target_doctype, self.target_name, "docstatus") == 1:
            frappe.throw(_("Cancel {0} {1} before deleting").format(_(self.target_doctype), self.target_name))
