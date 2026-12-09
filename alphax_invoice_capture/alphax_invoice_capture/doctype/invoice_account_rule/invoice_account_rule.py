import re

import frappe
from frappe import _
from frappe.model.document import Document


class InvoiceAccountRule(Document):
    def validate(self):
        if self.match_type == "Regex":
            try:
                re.compile(self.pattern)
            except re.error as e:
                frappe.throw(_("Invalid regular expression: {0}").format(e))
        for dt, val in (("Account", self.account), ("Cost Center", self.cost_center)):
            if val and frappe.db.get_value(dt, val, "company") != self.company:
                frappe.throw(_("{0} {1} does not belong to {2}").format(_(dt), val, self.company))
        is_group, account_type = frappe.db.get_value("Account", self.account, ["is_group", "account_type"])
        if is_group:
            frappe.throw(_("Account {0} is a group account").format(self.account))
        if self.document == "Payment Entry" and account_type not in ("Bank", "Cash"):
            frappe.throw(_("Payment Entry rules need a Bank or Cash account; {0} is {1}").format(
                self.account, account_type or _("not set")))
