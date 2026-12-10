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
        if self.document == "Party Account":
            self.validate_party_rule()
            return
        if self.document == "Item":
            if not self.item:
                frappe.throw(_("Item is required"))
            if frappe.db.get_value("Item", self.item, "disabled"):
                frappe.throw(_("Item {0} is disabled").format(self.item))
            self.account = None
            return
        if not self.account:
            frappe.throw(_("Account is required"))
        is_group, account_type = frappe.db.get_value("Account", self.account, ["is_group", "account_type"])
        if is_group:
            frappe.throw(_("Account {0} is a group account").format(self.account))
        if self.document == "Payment Entry" and account_type not in ("Bank", "Cash"):
            frappe.throw(_("Payment Entry rules need a Bank or Cash account; {0} is {1}").format(
                self.account, account_type or _("not set")))

    def validate_party_rule(self):
        if not (self.party or self.account):
            frappe.throw(_("Set a Party, an Account, or both"))
        if self.party and not self.party_type:
            frappe.throw(_("Party Type is required"))
        if self.applies_to == "Both" and self.party_type:
            self.applies_to = "Sales" if self.party_type == "Customer" else "Purchase"
        if self.account:
            is_group, account_type = frappe.db.get_value("Account", self.account, ["is_group", "account_type"])
            expected = "Receivable" if self.party_type != "Supplier" and self.applies_to != "Purchase" else "Payable"
            if is_group or account_type != expected:
                frappe.throw(_("Account {0} must be a non-group {1} account").format(self.account, _(expected)))
