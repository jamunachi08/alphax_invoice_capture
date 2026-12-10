"""Idempotent setup, safe to run on every migrate."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

TARGET_DOCTYPES = [
    "Journal Entry", "Payment Entry", "Sales Invoice", "Sales Order", "Quotation", "Delivery Note",
    "Purchase Invoice", "Purchase Order", "Purchase Receipt", "Supplier Quotation", "Material Request",
]
INSERT_AFTER = {"Journal Entry": "cheque_date", "Payment Entry": "reference_date"}


def _link_field(doctype: str) -> dict:
    field = {
        "fieldname": "invoice_capture",
        "label": "Invoice Capture",
        "fieldtype": "Link",
        "options": "Invoice Capture",
        "read_only": 1,
        "no_copy": 1,
        "print_hide": 1,
        "search_index": 1,
    }
    if doctype in INSERT_AFTER:
        field["insert_after"] = INSERT_AFTER[doctype]
    return field


CUSTOM_FIELDS = {dt: [_link_field(dt)] for dt in TARGET_DOCTYPES}


def after_install():
    after_migrate()


def after_migrate():
    # ignore_validate: adding our field must not re-validate the whole Journal Entry meta,
    # otherwise unrelated site customizations (e.g. a naming_series Property Setter whose
    # default is not in its options) block the install.
    create_custom_fields(CUSTOM_FIELDS, ignore_validate=True, update=True)
    seed_settings()


def seed_settings():
    """One Settings record per company, pre-filled with what ERPNext already knows."""
    for company in frappe.get_all("Company", fields=["name", "default_income_account", "default_expense_account",
                                                     "cost_center"]):
        if frappe.db.exists("Invoice Capture Settings", company.name):
            continue
        try:
            _seed_company(company)
        except Exception:
            frappe.log_error(title=f"Invoice Capture: could not seed settings for {company.name}")


def _seed_company(company):
    frappe.get_doc({
        "doctype": "Invoice Capture Settings",
        "company": company.name,
        "income_account": company.default_income_account,
        "expense_account": company.default_expense_account,
        "default_cost_center": company.cost_center,
        "attach_pdf_to_je": 1,
    }).insert(ignore_permissions=True, ignore_mandatory=True)
