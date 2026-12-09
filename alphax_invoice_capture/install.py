"""Idempotent setup, safe to run on every migrate."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

CUSTOM_FIELDS = {
    "Journal Entry": [
        {
            "fieldname": "invoice_capture",
            "label": "Invoice Capture",
            "fieldtype": "Link",
            "options": "Invoice Capture",
            "insert_after": "cheque_date",
            "read_only": 1,
            "no_copy": 1,
            "print_hide": 1,
            "search_index": 1,
        }
    ]
}


def after_install():
    after_migrate()


def after_migrate():
    create_custom_fields(CUSTOM_FIELDS, update=True)
    seed_settings()


def seed_settings():
    """One Settings record per company, pre-filled with what ERPNext already knows."""
    for company in frappe.get_all("Company", fields=["name", "default_income_account", "default_expense_account",
                                                     "cost_center"]):
        if frappe.db.exists("Invoice Capture Settings", company.name):
            continue
        frappe.get_doc({
            "doctype": "Invoice Capture Settings",
            "company": company.name,
            "income_account": company.default_income_account,
            "expense_account": company.default_expense_account,
            "default_cost_center": company.cost_center,
            "attach_pdf_to_je": 1,
        }).insert(ignore_permissions=True)
