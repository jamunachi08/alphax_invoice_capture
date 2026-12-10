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
    """Accepts PDFs and ZIP / 7z archives as they are (nested folders, mixed files).

    Returns {created, already_uploaded, skipped}. Reading runs in the background.
    """
    frappe.has_permission("Invoice Capture", "create", throw=True)
    from alphax_invoice_capture.intake import intake

    summary = {"created": [], "already_uploaded": [], "skipped": []}
    for url in _names(file_urls):
        part = intake(url, company)
        for key in summary:
            summary[key] += part[key]
    return summary


@frappe.whitelist()
def read_again(name):
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    dt, dn = engine.created_document(doc)
    if dn and frappe.db.get_value(dt, dn, "docstatus") == 1:
        frappe.throw(_("{0} {1} is submitted. Use Actions → Cancel {0} & Edit first.").format(_(dt), dn))
    engine.process(name)  # a draft document is rebuilt from the fresh reading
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
def make_document(name, submit=0):
    """Create the document chosen in the capture's 'Create' field."""
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    frappe.has_permission(doc.target_doctype or "Journal Entry", "create", throw=True)
    return engine.create_document(doc, submit=bool(int(submit)))


make_journal_entry = make_document  # earlier versions' button


@frappe.whitelist()
def set_target(names, target):
    """Change the 'Create' field on many captures at once (list view action)."""
    from alphax_invoice_capture.targets import ALL_TARGETS

    if target not in ALL_TARGETS:
        frappe.throw(_("Unsupported document {0}").format(target))
    changed = 0
    for name in _names(names):
        doc = frappe.get_doc("Invoice Capture", name)
        doc.check_permission("write")
        if doc.target_name or doc.journal_entry:
            continue
        doc.target_doctype = target
        engine.set_status(doc, engine.review(doc))
        doc.save()
        changed += 1
    return changed


@frappe.whitelist()
def bulk_make_journal_entries(names, submit=0):
    """Creates each capture's chosen document (Journal Entry, Sales Invoice, Purchase Receipt, ...)."""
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
            if doc.journal_entry or doc.target_name:
                continue
            frappe.has_permission(doc.target_doctype or "Journal Entry", "create", throw=True, user=user)
            engine.create_document(doc, submit=bool(submit))
            frappe.db.commit()
            done += 1
        except Exception as e:
            frappe.db.rollback()
            failed.append(f"{name}: {frappe.utils.strip_html(str(e))[:200]}")
    frappe.publish_realtime(
        "msgprint",
        _("Documents created: {0}. Not created: {1}").format(done, len(failed))
        + ("<br>" + "<br>".join(failed[:20]) if failed else ""),
        user=user,
    )
    frappe.publish_realtime("list_update", {"doctype": "Invoice Capture"}, user=user)


def run_process(name):
    engine.process(name)


@frappe.whitelist()
def cancel_and_edit(name):
    """Cancel the submitted document created from this capture so the capture can be corrected and re-created."""
    doc = frappe.get_doc("Invoice Capture", name)
    doc.check_permission("write")
    dt, dn = engine.created_document(doc)
    if not dn:
        frappe.throw(_("No document has been created from this capture"))
    if doc.payment_entry and frappe.db.get_value("Payment Entry", doc.payment_entry, "docstatus") == 1:
        frappe.throw(_("Cancel Payment Entry {0} first").format(doc.payment_entry))
    target = frappe.get_doc(dt, dn)
    target.check_permission("cancel")
    if target.docstatus == 1:
        target.cancel()  # on_cancel hook frees the capture and records who did it
    return dn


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
