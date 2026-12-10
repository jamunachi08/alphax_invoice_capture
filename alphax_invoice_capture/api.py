import json

import frappe
from frappe import _

from alphax_invoice_capture import engine


def _names(value) -> list[str]:
    if isinstance(value, str):
        value = json.loads(value) if value.strip().startswith("[") else [value]
    return list(value or [])


@frappe.whitelist()
def upload(file_urls, company=None):
    """Create one Invoice Capture per PDF (ZIP files are expanded). Reading runs in the background."""
    frappe.has_permission("Invoice Capture", "create", throw=True)
    created = []
    for url in _names(file_urls):
        file_doc = frappe.get_doc("File", {"file_url": url})
        if (file_doc.file_name or url).lower().endswith(".zip"):
            files = [f for f in file_doc.unzip() if (f.file_name or "").lower().endswith(".pdf")]
        else:
            files = [file_doc]
        for f in files:
            if not (f.file_name or f.file_url).lower().endswith(".pdf"):
                continue
            doc = frappe.get_doc({"doctype": "Invoice Capture", "pdf_file": f.file_url, "company": company or None})
            doc.insert()
            f.db_set({"attached_to_doctype": "Invoice Capture", "attached_to_name": doc.name,
                      "attached_to_field": "pdf_file"})
            created.append(doc.name)
    return created


@frappe.whitelist()
def read_again(name):
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    if doc.journal_entry:
        frappe.throw(_("Cancel Journal Entry {0} first").format(doc.journal_entry))
    engine.process(name)
    return frappe.get_doc("Invoice Capture", name).status


@frappe.whitelist()
def apply_rules(name, overwrite=0):
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    settings = engine.get_settings(doc.company)
    if int(overwrite) or not doc.party:
        engine.resolve_party(doc, settings)
    engine.resolve_accounts(doc, settings, overwrite=bool(int(overwrite)))
    engine.set_status(doc, engine.review(doc))
    doc.save()
    return doc.status


@frappe.whitelist()
def make_journal_entry(name, submit=0):
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    frappe.has_permission("Journal Entry", "create", throw=True)
    return engine.create_journal_entry(doc, submit=bool(int(submit)))


@frappe.whitelist()
def bulk_make_journal_entries(names, submit=0):
    frappe.has_permission("Journal Entry", "create", throw=True)
    names = _names(names)
    frappe.enqueue(
        "alphax_invoice_capture.api.run_bulk", names=names, submit=int(submit), user=frappe.session.user,
        queue="long", timeout=3600, enqueue_after_commit=True,
    )
    return len(names)


def run_bulk(names, submit=0, user=None):
    done, failed = 0, []
    for name in names:
        try:
            doc = frappe.get_doc("Invoice Capture", name)
            if doc.journal_entry:
                continue
            engine.create_journal_entry(doc, submit=bool(submit))
            frappe.db.commit()
            done += 1
        except Exception as e:
            frappe.db.rollback()
            failed.append(f"{name}: {frappe.utils.strip_html(str(e))[:200]}")
    frappe.publish_realtime(
        "msgprint",
        _("Journal Entries created: {0}. Not created: {1}").format(done, len(failed))
        + ("<br>" + "<br>".join(failed[:20]) if failed else ""),
        user=user,
    )
    frappe.publish_realtime("list_update", {"doctype": "Invoice Capture"}, user=user)


def run_process(name):
    engine.process(name)


@frappe.whitelist()
def make_payment_entry(name, submit=0):
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    frappe.has_permission("Payment Entry", "create", throw=True)
    return engine.create_payment_entry(doc, submit=bool(int(submit)))


@frappe.whitelist()
def bulk_make_payment_entries(names, submit=0):
    frappe.has_permission("Payment Entry", "create", throw=True)
    names = _names(names)
    frappe.enqueue(
        "alphax_invoice_capture.api.run_bulk_payments", names=names, submit=int(submit),
        user=frappe.session.user, queue="long", timeout=3600, enqueue_after_commit=True,
    )
    return len(names)


def run_bulk_payments(names, submit=0, user=None):
    done, failed = 0, []
    for name in names:
        try:
            doc = frappe.get_doc("Invoice Capture", name)
            if doc.payment_entry:
                continue
            engine.create_payment_entry(doc, submit=bool(submit))
            frappe.db.commit()
            done += 1
        except Exception as e:
            frappe.db.rollback()
            failed.append(f"{name}: {frappe.utils.strip_html(str(e))[:200]}")
    frappe.publish_realtime(
        "msgprint",
        _("Payment Entries created: {0}. Not created: {1}").format(done, len(failed))
        + ("<br>" + "<br>".join(failed[:20]) if failed else ""),
        user=user,
    )
    frappe.publish_realtime("list_update", {"doctype": "Invoice Capture"}, user=user)
