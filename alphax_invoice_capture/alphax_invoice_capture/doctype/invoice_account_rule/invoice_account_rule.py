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
        if frappe.db.get_value("Account", self.account, "is_group"):
            frappe.throw(_("Account {0} is a group account").format(self.account))
