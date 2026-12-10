"""Build ERPNext transactions other than Journal Entry from an Invoice Capture.

Supported: Sales Invoice, Sales Order, Quotation, Delivery Note, Purchase Invoice, Purchase Order,
Purchase Receipt, Supplier Quotation, Material Request.
"""

from __future__ import annotations

from collections import Counter

import frappe
from frappe import _
from frappe.utils import cstr, flt, nowdate

# side: which direction the document belongs to (None = internal, no party)
# dated: posting_date (accounting / stock) or transaction_date (orders, quotes, requests)
TARGETS = {
    "Sales Invoice": {"side": "Sales", "dated": "posting_date", "taxes": "Sales Taxes and Charges", "pay": True},
    "Sales Order": {"side": "Sales", "dated": "transaction_date", "taxes": "Sales Taxes and Charges", "pay": True},
    "Quotation": {"side": "Sales", "dated": "transaction_date", "taxes": "Sales Taxes and Charges"},
    "Delivery Note": {"side": "Sales", "dated": "posting_date", "taxes": "Sales Taxes and Charges", "stock": True},
    "Purchase Invoice": {"side": "Purchase", "dated": "posting_date", "taxes": "Purchase Taxes and Charges",
                         "pay": True},
    "Purchase Order": {"side": "Purchase", "dated": "transaction_date", "taxes": "Purchase Taxes and Charges",
                       "pay": True},
    "Purchase Receipt": {"side": "Purchase", "dated": "posting_date", "taxes": "Purchase Taxes and Charges",
                         "stock": True},
    "Supplier Quotation": {"side": "Purchase", "dated": "transaction_date", "taxes": "Purchase Taxes and Charges"},
    "Material Request": {"side": None, "dated": "transaction_date", "taxes": None, "stock": True},
}
ALL_TARGETS = ["Journal Entry", *TARGETS]
HEADER_SYNC = (  # header fields refreshed when a draft is updated from its capture
    "customer", "supplier", "party_name", "posting_date", "transaction_date", "debit_to", "credit_to",
    "bill_no", "bill_date", "due_date", "po_no", "po_date", "delivery_date", "schedule_date",
    "supplier_delivery_note", "currency", "remarks", "remark",
)

# (document kind on the PDF, direction) -> what to create
KIND_TO_TARGET = {
    ("Purchase Order", "Sales"): "Sales Order",        # a customer's PO to us
    ("Purchase Order", "Purchase"): "Purchase Order",  # our own PO, kept as a PDF
    ("Quotation", "Sales"): "Quotation",
    ("Quotation", "Purchase"): "Supplier Quotation",
    ("Delivery Note", "Sales"): "Delivery Note",
    ("Delivery Note", "Purchase"): "Purchase Receipt",
    ("Material Request", "Sales"): "Material Request",
    ("Material Request", "Purchase"): "Material Request",
}


def suggest_target(doc, settings) -> str:
    kind = doc.source_kind or "Invoice"
    if kind in ("Credit Note", "Debit Note"):
        return "Journal Entry"
    if kind == "Invoice":
        if doc.direction == "Purchase":
            return (settings and settings.purchase_invoice_target) or "Journal Entry"
        return (settings and settings.sales_invoice_target) or "Journal Entry"
    return KIND_TO_TARGET.get((kind, doc.direction), "Journal Entry")


def needs_party(target: str) -> bool:
    return target == "Journal Entry" or bool(TARGETS.get(target, {}).get("side"))


# --------------------------------------------------------------------------- items
def resolve_items(doc, rules, overwrite: bool = False) -> None:
    """Item rules first, then an Item whose code or name equals the description."""
    for line in doc.lines:
        if line.item_code and not overwrite:
            continue
        line.item_code, line.item_rule = None, None
        for rule in rules:
            from alphax_invoice_capture.engine import _header_value, _matches

            values = [line.description] if rule.match_on == "Item Description" else _header_value(doc, rule.match_on)
            if any(_matches(rule, v) for v in values):
                line.item_code, line.item_rule = rule.item, rule.name
                break
        if not line.item_code and line.description:
            desc = line.description.strip()
            line.item_code = frappe.db.get_value("Item", {"name": desc, "disabled": 0}) or \
                frappe.db.get_value("Item", {"item_name": desc, "disabled": 0})


def ensure_items(doc, settings) -> None:
    """Create missing Items at document-creation time (never just for reading a PDF)."""
    from alphax_invoice_capture.engine import record_created

    for line in doc.lines:
        if line.item_code:
            continue
        if not (settings and settings.auto_create_item):
            frappe.throw(_("Row {0}: no Item for '{1}'. Add an Item rule, pick the Item, or turn on "
                           "Auto-create Items.").format(line.idx, line.description))
        code = _unique_item_code(line.description)
        item = frappe.get_doc({
            "doctype": "Item",
            "item_code": code,
            "item_name": line.description[:140],
            "description": line.description,
            "item_group": settings.default_item_group or _leaf_group(),
            "stock_uom": settings.default_uom or "Nos",
            "is_stock_item": 1 if settings.new_items_are_stock else 0,
            "include_item_in_manufacturing": 0,
            "is_sales_item": 1,
            "is_purchase_item": 1,
        })
        item.flags.ignore_permissions = True
        item.insert()
        line.item_code = item.name
        record_created(doc, "Item", item.name, _("from line '{0}'").format(line.description[:80]))


def _unique_item_code(description: str) -> str:
    base = cstr(description).strip()[:120] or "Item"
    code, n = base, 1
    while frappe.db.exists("Item", code):
        n += 1
        code = f"{base}-{n}"
    return code


def _leaf_group() -> str:
    return frappe.db.get_single_value("Stock Settings", "item_group") or frappe.db.get_value(
        "Item Group", {"is_group": 0}, "name", order_by="lft asc")


# --------------------------------------------------------------------------- review
def review_target(doc, settings) -> list[str]:
    target = doc.target_doctype or "Journal Entry"
    if target == "Journal Entry":
        return []
    spec = TARGETS[target]
    notes = []
    if doc.document_type in ("Credit Note", "Debit Note"):
        notes.append(_("{0} can only be posted as a Journal Entry").format(_(doc.document_type)))
    if spec["side"] and spec["side"] != doc.direction:
        notes.append(_("{0} is a {1} document but this capture is {2}").format(
            _(target), _(spec["side"]), _(doc.direction)))
    if flt(doc.retention) or flt(doc.advance_recoupment) or flt(doc.other_deductions) or flt(doc.prepayment_vat):
        notes.append(_("Retention / advance / deductions are only supported on Journal Entry"))
    auto_items = settings and settings.auto_create_item
    for line in doc.lines:
        if not line.item_code and not auto_items:
            notes.append(_("Row {0} ({1}): no Item").format(line.idx, line.description))
        if not flt(line.qty) and target != "Material Request":
            notes.append(_("Row {0}: quantity is zero").format(line.idx))
    if spec.get("stock") and not (doc.warehouse or (settings and settings.default_warehouse)):
        if _any_stock_item(doc):
            notes.append(_("Warehouse is required for stock items"))
    if spec["taxes"] and flt(doc.vat_amount) and not doc.vat_account:
        notes.append(_("VAT Account is required"))
    return notes


def _any_stock_item(doc) -> bool:
    codes = [l.item_code for l in doc.lines if l.item_code]
    return bool(codes and frappe.db.exists("Item", {"name": ("in", codes), "is_stock_item": 1}))


# --------------------------------------------------------------------------- build
def build(doc, settings):
    target = doc.target_doctype
    spec = TARGETS[target]
    date = doc.posting_date or nowdate()
    need_by = doc.schedule_date or date
    warehouse = doc.warehouse or (settings and settings.default_warehouse)

    v = frappe.new_doc(target)
    v.company = doc.company
    v.set(spec["dated"], date)
    if spec["dated"] == "posting_date":
        v.set_posting_time = 1
    if v.meta.has_field("invoice_capture"):
        v.invoice_capture = doc.name

    if spec["side"] == "Sales":
        if target == "Quotation":
            v.quotation_to, v.party_name = "Customer", doc.party
        else:
            v.customer = doc.party
    elif spec["side"] == "Purchase":
        v.supplier = doc.party

    if spec["side"]:
        v.currency = doc.currency
        v.ignore_pricing_rule = 1
        if v.meta.has_field("disable_rounded_total"):
            v.disable_rounded_total = 1

    if target == "Sales Invoice":
        v.debit_to = doc.party_account
        v.due_date = date
    elif target == "Purchase Invoice":
        v.credit_to = doc.party_account
        v.bill_no, v.bill_date, v.due_date = doc.invoice_no, doc.invoice_date or date, date
    elif target == "Sales Order":
        v.po_no, v.po_date, v.delivery_date = doc.invoice_no, doc.invoice_date, need_by
    elif target == "Purchase Order":
        v.schedule_date = need_by
    elif target == "Purchase Receipt":
        v.supplier_delivery_note = doc.invoice_no
    elif target == "Delivery Note":
        v.po_no = doc.invoice_no
    elif target == "Material Request":
        v.material_request_type = "Purchase"
        v.schedule_date = need_by

    remark = _("From {0} {1} ({2})").format(_(doc.source_kind or "document"), doc.invoice_no or "", doc.name)
    for field in ("remarks", "remark"):  # never 'terms' - it prints on the customer copy
        if v.meta.has_field(field) and v.meta.get_field(field).fieldtype in ("Small Text", "Text", "Text Editor"):
            v.set(field, remark)
            break

    for line in doc.lines:
        qty = flt(line.qty) or 1
        row = {
            "item_code": line.item_code,
            "description": line.description,
            "qty": qty,
            "cost_center": line.cost_center or doc.cost_center,
        }
        if line.uom:
            row["uom"] = line.uom
        if target != "Material Request":
            row["rate"] = flt(line.taxable_amount) / qty
        if line.project:
            row["project"] = line.project
        if target == "Sales Invoice" and line.account:
            row["income_account"] = line.account
        if target == "Purchase Invoice" and line.account:
            row["expense_account"] = line.account
        if target in ("Sales Order",):
            row["delivery_date"] = need_by
        if target in ("Purchase Order", "Material Request"):
            row["schedule_date"] = need_by
        if warehouse and (spec.get("stock") or target in ("Sales Order", "Purchase Order", "Sales Invoice",
                                                          "Purchase Invoice")):
            row["warehouse"] = warehouse
        v.append("items", row)

    vat = flt(doc.vat_amount)
    if spec["taxes"] and vat:
        rates = Counter(flt(l.tax_rate) for l in doc.lines if flt(l.taxable_amount))
        single_rate = len(rates) == 1 and next(iter(rates))
        tax = {
            "account_head": doc.vat_account,
            "description": _("VAT {0}%").format(single_rate) if single_rate else _("VAT"),
            "cost_center": doc.cost_center,
        }
        if single_rate:
            tax.update({"charge_type": "On Net Total", "rate": single_rate})
        else:
            tax.update({"charge_type": "Actual", "tax_amount": vat})
        if spec["side"] == "Purchase":
            tax.update({"category": "Total", "add_deduct_tax": "Add"})
        v.append("taxes", tax)

    for method in ("set_missing_values", "calculate_taxes_and_totals"):
        if hasattr(v, method):
            v.run_method(method)
    return v


def create(doc, settings, submit: bool = False) -> str:
    from alphax_invoice_capture.engine import apply_series_fields, tolerance

    ensure_items(doc, settings)
    v = build(doc, settings)

    if TARGETS[doc.target_doctype]["side"] and flt(doc.grand_total):
        diff = flt(v.grand_total) - flt(doc.grand_total)
        if abs(diff) > max(tolerance(settings), 1.0):
            frappe.throw(_("{0} total {1} differs from the PDF total {2}. Check item rates and VAT.").format(
                _(doc.target_doctype), flt(v.grand_total, 2), flt(doc.grand_total, 2)))

    apply_series_fields(v)
    v.insert()
    if submit:
        v.submit()
    return v.name


def party_account_of(doc) -> str | None:
    """Receivable / payable account the target posts to (for Payment Entry)."""
    if doc.target_doctype == "Sales Invoice":
        return frappe.db.get_value("Sales Invoice", doc.target_name, "debit_to")
    if doc.target_doctype == "Purchase Invoice":
        return frappe.db.get_value("Purchase Invoice", doc.target_name, "credit_to")
    return doc.party_account
