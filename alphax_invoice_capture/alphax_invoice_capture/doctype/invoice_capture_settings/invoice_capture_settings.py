import frappe
from frappe import _
from frappe.model.document import Document

ACCOUNT_FIELDS = (
    "income_account", "vat_output_account", "retention_receivable_account", "customer_advance_account",
    "sales_deduction_account", "expense_account", "vat_input_account", "retention_payable_account",
    "supplier_advance_account", "purchase_deduction_account", "receipt_account", "payment_account",
)


class InvoiceCaptureSettings(Document):
    def validate(self):
        for field in ACCOUNT_FIELDS:
            acc = self.get(field)
            if acc and frappe.db.get_value("Account", acc, "company") != self.company:
                frappe.throw(_("{0}: account {1} does not belong to {2}").format(
                    _(self.meta.get_label(field)), acc, self.company))
        for field in ("receipt_account", "payment_account"):
            acc = self.get(field)
            if acc and frappe.db.get_value("Account", acc, "account_type") not in ("Bank", "Cash"):
                frappe.throw(_("{0} must be a Bank or Cash account").format(_(self.meta.get_label(field))))
        if self.default_cost_center and frappe.db.get_value(
            "Cost Center", self.default_cost_center, "company"
        ) != self.company:
            frappe.throw(_("Cost Center {0} does not belong to {1}").format(self.default_cost_center, self.company))
        if not frappe.db.get_value("Company", self.company, "tax_id"):
            frappe.msgprint(_("Company {0} has no Tax ID. Set it so invoices can be matched to this company "
                              "and sales/purchase detected automatically.").format(self.company), indicator="orange")
