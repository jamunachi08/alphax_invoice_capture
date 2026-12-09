import frappe


def execute():
    """Rules created before v1.1 had no 'Create' value: they were all Journal Entry rules."""
    frappe.db.sql(
        """update `tabInvoice Account Rule` set document = 'Journal Entry'
        where ifnull(document, '') = ''"""
    )
    frappe.db.sql(
        """update `tabInvoice Account Rule` set applies_to = 'Both'
        where ifnull(applies_to, '') = ''"""
    )
