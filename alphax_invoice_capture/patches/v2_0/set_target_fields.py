import frappe


def execute():
    """Captures from v1 always posted Journal Entries: record that in the new Create / Created Document fields."""
    frappe.db.sql(
        """update `tabInvoice Capture`
        set target_doctype = 'Journal Entry'
        where ifnull(target_doctype, '') = ''"""
    )
    frappe.db.sql(
        """update `tabInvoice Capture`
        set target_name = journal_entry
        where ifnull(journal_entry, '') != '' and ifnull(target_name, '') = ''"""
    )
    frappe.db.sql(
        """update `tabInvoice Capture` set source_kind = document_type
        where ifnull(source_kind, '') = ''"""
    )
