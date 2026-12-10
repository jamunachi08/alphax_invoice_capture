import frappe
from frappe import _


def execute(filters=None):
    filters = frappe._dict(filters or {})
    cond = {}
    for key in ("company", "status", "party", "direction"):
        if filters.get(key):
            cond[key] = filters[key]
    if filters.get("from_date"):
        cond["creation"] = (">=", filters.from_date)
    if filters.get("only_new_records"):
        cond["new_records"] = ("is", "set")
    if filters.get("only_open"):
        cond["status"] = ("in", ("Pending", "Parsed", "Needs Review", "Duplicate", "Error"))
    if filters.get("target_doctype"):
        cond["target_doctype"] = filters.target_doctype

    rows = frappe.get_all(
        "Invoice Capture", filters=cond, order_by="invoice_no asc",
        fields=["name", "source_file", "invoice_no", "invoice_date", "party", "buyer_name", "seller_name",
                "direction", "total_excl_vat", "vat_amount", "grand_total", "status", "review_notes",
                "error", "journal_entry", "payment_entry", "accept_warnings", "new_records",
                "target_doctype", "target_name", "source_kind"],
    )
    for r in rows:
        notes = [n for n in (r.review_notes or "").split("\n") if n] + ([r.error] if r.error else [])
        r.errors = sum(1 for n in notes if not n.startswith("⚠"))
        r.warnings = sum(1 for n in notes if n.startswith("⚠"))
        r.notes = " | ".join(notes)
        r.counterparty = r.buyer_name if r.direction != "Purchase" else r.seller_name
    return columns(), rows, None, chart(rows)


def columns():
    c = lambda label, fieldname, fieldtype="Data", width=120, options=None: {
        "label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width, "options": options}
    return [
        c("Capture", "name", "Link", 140, "Invoice Capture"),
        c("Status", "status", width=110),
        c("Invoice No", "invoice_no", width=120),
        c("Date", "invoice_date", "Date", 100),
        c("Party", "party", "Data", 180),
        c("Name on Invoice", "counterparty", width=200),
        c("Net", "total_excl_vat", "Currency", 120),
        c("VAT", "vat_amount", "Currency", 110),
        c("Total", "grand_total", "Currency", 130),
        c("Errors", "errors", "Int", 70),
        c("Warnings", "warnings", "Int", 80),
        c("Notes", "notes", width=420),
        c("Created Automatically", "new_records", width=280),
        c("Detected", "source_kind", width=110),
        c("Create", "target_doctype", width=130),
        c("Created Document", "target_name", "Dynamic Link", 160, "target_doctype"),
        c("Payment Entry", "payment_entry", "Link", 150, "Payment Entry"),
        c("Source File", "source_file", width=220),
    ]


def chart(rows):
    counts = {}
    for r in rows:
        counts[r.status] = counts.get(r.status, 0) + 1
    return {"data": {"labels": list(counts), "datasets": [{"values": list(counts.values())}]}, "type": "bar"}
