"""Core logic: read PDF -> fill Invoice Capture -> resolve accounts -> build Journal Entry."""

from __future__ import annotations

import re

import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, nowdate

from alphax_invoice_capture import targets
from alphax_invoice_capture.parser import extract_pdf_text, parse_invoice_text

HEADER_FIELDS = (
    "document_type", "invoice_no", "invoice_date", "note_date", "original_ref", "project_ref",
    "contract_no", "ipc_no", "seller_name", "seller_vat", "buyer_name", "buyer_vat",
    "total_excl_vat", "retention", "advance_recoupment", "other_deductions", "due_amount",
    "vat_amount", "prepayment_vat", "grand_total",
)
LINE_FIELDS = ("description", "qty", "rate", "discount", "taxable_amount", "tax_rate", "tax_amount", "line_total")


# --------------------------------------------------------------------------- settings
def get_settings(company: str | None):
    if company and frappe.db.exists("Invoice Capture Settings", company):
        return frappe.get_cached_doc("Invoice Capture Settings", company)
    return None


def tolerance(settings) -> float:
    return flt(settings.amount_tolerance) if settings and settings.amount_tolerance else 0.05


# --------------------------------------------------------------------------- reading
def read_pdf(doc) -> None:
    """Extract + parse the attached PDF into the capture (does not save)."""
    if not doc.pdf_file:
        frappe.throw(_("Attach the invoice PDF first"))
    file_doc = frappe.get_doc("File", {"file_url": doc.pdf_file})
    text = extract_pdf_text(file_doc.get_content())
    doc.raw_text = text
    if len(re.sub(r"\s", "", text)) < 40:
        raise frappe.ValidationError(
            _("The PDF has no readable text layer (scanned image). Enter the values manually or use a text PDF.")
        )

    data = parse_invoice_text(text)
    for key in HEADER_FIELDS:
        doc.set(key, data.get(key))
    doc.set("lines", [])
    for ln in data["lines"]:
        doc.append("lines", {k: ln.get(k) for k in LINE_FIELDS})
    doc.flags.lines_from_summary = data.get("lines_from_summary")
    doc.flags.is_draft = data.get("is_draft")
    doc.source_kind = data.get("document_kind") or "Invoice"

    detect_company_and_direction(doc)
    settings = get_settings(doc.company)
    doc.posting_date = pick_posting_date(doc, settings)
    if not (doc.target_name or doc.journal_entry):
        doc.target_doctype = targets.suggest_target(doc, settings)
    resolve_party(doc, settings)
    resolve_accounts(doc, settings, overwrite=True)


def detect_company_and_direction(doc) -> None:
    if not doc.company:
        for vat, direction in ((doc.seller_vat, "Sales"), (doc.buyer_vat, "Purchase")):
            company = vat and frappe.db.get_value("Company", {"tax_id": vat})
            if company:
                doc.company, doc.direction = company, direction
                return
        enabled = frappe.get_all("Invoice Capture Settings", filters={"enabled": 1}, pluck="name")
        if len(enabled) == 1:
            doc.company = enabled[0]
        else:
            frappe.throw(_("Could not detect the company from the VAT numbers. Set Company and read again."))

    tax_id = cstr(frappe.db.get_value("Company", doc.company, "tax_id")).strip()
    if tax_id and tax_id == cstr(doc.seller_vat):
        doc.direction = "Sales"
    elif tax_id and tax_id == cstr(doc.buyer_vat):
        doc.direction = "Purchase"
    elif not doc.direction:
        settings = get_settings(doc.company)
        doc.direction = (settings and settings.default_direction) or "Sales"
        doc.flags.direction_guessed = True


def pick_posting_date(doc, settings):
    source = (settings and settings.posting_date_source) or "Date of Supply"
    if source == "Note Date" and doc.note_date:
        return doc.note_date
    if source == "Upload Date":
        return nowdate()
    return doc.invoice_date or doc.note_date or nowdate()


def counterparty(doc) -> tuple[str | None, str | None]:
    if doc.direction == "Purchase":
        return doc.seller_name, doc.seller_vat
    return doc.buyer_name, doc.buyer_vat


# --------------------------------------------------------------------------- party
def resolve_party(doc, settings) -> None:
    """Party Account rules first, then exact name, then VAT (only when one party owns it).

    Group companies often share one VAT number across several buyer names (e.g. holding + divisions),
    so VAT alone cannot pick the customer.
    """
    doc.party_type = "Supplier" if doc.direction == "Purchase" else "Customer"
    name, vat = counterparty(doc)
    name_field = "supplier_name" if doc.party_type == "Supplier" else "customer_name"

    party, account = None, None
    doc.party_rule = None
    for rule in _rules(doc, "Party Account"):
        if rule.party_type and rule.party_type != doc.party_type:
            continue
        values = [l.description for l in doc.lines] if rule.match_on == "Item Description" \
            else _header_value(doc, rule.match_on)
        if any(_matches(rule, v) for v in values):
            party, account, doc.party_rule = rule.party, rule.account, rule.name
            break

    if not party and name:
        party = frappe.db.get_value(doc.party_type, {name_field: name, "disabled": 0}) or \
            frappe.db.get_value(doc.party_type, {"name": name, "disabled": 0})
    if not party and vat:
        owners = frappe.get_all(doc.party_type, filters={"tax_id": vat, "disabled": 0}, pluck="name", limit=2)
        if len(owners) == 1:
            party = owners[0]
        elif len(owners) > 1:
            doc.flags.shared_vat = vat
    if not party and name and settings and settings.auto_create_party:
        party = create_party(doc.party_type, name, vat)
        record_created(doc, doc.party_type, party,
                       _("from invoice {0} (VAT {1})").format(doc.invoice_no, vat or _("none")))

    doc.party = party
    doc.party_account = account
    if party and not account:
        from erpnext.accounts.party import get_party_account

        doc.party_account = get_party_account(doc.party_type, party, doc.company)


def _leaf(doctype: str, single: str, field: str) -> str | None:
    value = frappe.db.get_single_value(single, field)
    if value:
        return value
    return frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="lft asc")


def create_party(party_type: str, name: str, vat: str | None) -> str:
    if party_type == "Customer":
        values = {
            "customer_name": name, "customer_type": "Company",
            "customer_group": _leaf("Customer Group", "Selling Settings", "customer_group"),
            "territory": _leaf("Territory", "Selling Settings", "territory"),
        }
    else:
        values = {
            "supplier_name": name, "supplier_type": "Company",
            "supplier_group": _leaf("Supplier Group", "Buying Settings", "supplier_group"),
        }
    party = frappe.get_doc({"doctype": party_type, "tax_id": vat, **values})
    party.flags.ignore_permissions = True
    party.insert()
    return party.name


# --------------------------------------------------------------------------- created-record notices
def record_created(doc, doctype: str, name: str, detail: str = "") -> None:
    """Keep a trail of masters the app creates by itself: on the capture, on the new record, and in the bell."""
    line = f"{doctype}: {name}" + (f" | {detail}" if detail else "")
    doc.new_records = "\n".join(filter(None, [doc.new_records, line]))

    try:
        frappe.get_doc(doctype, name).add_comment(
            "Info", _("Created automatically by Invoice Capture {0} {1}").format(doc.name or "", detail))
    except Exception:
        frappe.log_error(title=f"Invoice Capture: comment on {doctype} {name}")

    settings = get_settings(doc.company)
    if not (settings and settings.notify_new_records):
        return
    users = recipients(settings.notify_role or "Accounts Manager")
    if not users:
        return
    from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

    enqueue_create_notification(users, {
        "type": "Alert",
        "document_type": doctype,
        "document_name": name,
        "subject": _("New {0} <b>{1}</b> created automatically from invoice {2} - please review").format(
            _(doctype), frappe.utils.escape_html(name), doc.invoice_no or doc.name),
        "email_content": _("Invoice Capture {0} created {1} {2}. {3}").format(doc.name, _(doctype), name, detail),
        "from_user": "Administrator",
    })


def recipients(role: str) -> list[str]:
    users = frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent", distinct=True)
    if not users:
        return []
    return frappe.get_all(
        "User", filters={"name": ("in", users), "enabled": 1, "user_type": "System User"}, pluck="name"
    )


# --------------------------------------------------------------------------- accounts
def _rules(doc, document="Journal Entry"):
    return frappe.get_all(
        "Invoice Account Rule",
        filters={"company": doc.company, "enabled": 1, "document": document,
                 "applies_to": ("in", ("Both", doc.direction))},
        fields=["name", "match_on", "match_type", "pattern", "account", "cost_center", "project",
                "party_type", "party", "item"],
        order_by="priority desc, creation asc",
    )


def _matches(rule, value: str | None) -> bool:
    if not value:
        return False
    v, p = cstr(value).strip().lower(), cstr(rule.pattern).strip().lower()
    if rule.match_type == "Equals":
        return v == p
    if rule.match_type == "Starts With":
        return v.startswith(p)
    if rule.match_type == "Regex":
        try:
            return bool(re.search(rule.pattern, cstr(value), re.I))
        except re.error:
            return False
    return p in v


def _header_value(doc, match_on: str) -> list[str]:
    name, vat = counterparty(doc)
    return {
        "Party Name": [name, doc.party],
        "Party VAT": [vat],
        "Project": [doc.project_ref],
        "Contract": [doc.contract_no],
    }.get(match_on, [])


def resolve_accounts(doc, settings, overwrite: bool = False) -> None:
    rules = _rules(doc)
    sales = doc.direction != "Purchase"
    default_acc = settings and (settings.income_account if sales else settings.expense_account)
    default_cc = (settings and settings.default_cost_center) or frappe.get_cached_value(
        "Company", doc.company, "cost_center"
    )
    doc.cost_center = doc.cost_center or default_cc

    for line in doc.lines:
        if line.account and not overwrite:
            continue
        line.account, line.rule, line.project = None, None, None
        for rule in rules:
            values = [line.description] if rule.match_on == "Item Description" else _header_value(doc, rule.match_on)
            if any(_matches(rule, v) for v in values):
                line.account, line.rule, line.project = rule.account, rule.name, rule.project
                line.cost_center = rule.cost_center or line.cost_center
                break
        line.account = line.account or default_acc
        line.cost_center = line.cost_center or default_cc
        line.currency = doc.currency

    if settings:
        if overwrite or not doc.vat_account:
            doc.vat_account = settings.vat_output_account if sales else settings.vat_input_account
        if overwrite or not doc.retention_account:
            doc.retention_account = (
                settings.retention_receivable_account if sales else settings.retention_payable_account
            )
        if overwrite or not doc.advance_account:
            doc.advance_account = settings.customer_advance_account if sales else settings.supplier_advance_account
        if overwrite or not doc.deduction_account:
            doc.deduction_account = settings.sales_deduction_account if sales else settings.purchase_deduction_account
    resolve_payment_account(doc, settings, overwrite)
    targets.resolve_items(doc, _rules(doc, "Item"), overwrite)


def is_receipt(doc) -> bool:
    """Money comes in for a sales invoice / purchase credit note."""
    return (doc.direction != "Purchase") != (doc.document_type == "Credit Note")


def resolve_payment_account(doc, settings, overwrite: bool = False) -> None:
    if doc.payment_account and not overwrite:
        return
    doc.payment_account, doc.payment_rule = None, None
    for rule in _rules(doc, "Payment Entry"):
        if rule.match_on == "Item Description":
            values = [l.description for l in doc.lines]
        else:
            values = _header_value(doc, rule.match_on)
        if any(_matches(rule, v) for v in values):
            doc.payment_account, doc.payment_rule = rule.account, rule.name
            break
    if settings:
        doc.payment_account = doc.payment_account or (
            settings.receipt_account if is_receipt(doc) else settings.payment_account
        )
        doc.mode_of_payment = doc.mode_of_payment or settings.mode_of_payment


# --------------------------------------------------------------------------- review
WARN = "⚠ "


def find_duplicate(doc) -> str | None:
    """Same invoice no. from the same seller, captured earlier (or already posted)."""
    if not doc.invoice_no:
        return None
    base = {
        "name": ("!=", doc.name or ""), "company": doc.company, "direction": doc.direction,
        "invoice_no": doc.invoice_no, "seller_vat": doc.seller_vat or "", "document_type": doc.document_type,
        "status": ("not in", ("Error", "Duplicate")),
    }
    posted = frappe.db.get_value("Invoice Capture", {**base, "journal_entry": ("is", "set")})
    if posted:
        return posted
    if doc.creation:
        return frappe.db.get_value("Invoice Capture", {**base, "creation": ("<", doc.creation)})
    return None


def find_same_amount(doc) -> str | None:
    """A different invoice no. for the same party and the same total - often a double billing."""
    if not (doc.party and flt(doc.grand_total)):
        return None
    return frappe.db.get_value("Invoice Capture", {
        "name": ("!=", doc.name or ""), "company": doc.company, "party": doc.party,
        "grand_total": flt(doc.grand_total), "invoice_no": ("!=", doc.invoice_no or ""),
        "status": ("not in", ("Error", "Duplicate")),
    }, "invoice_no")


def find_posted_elsewhere(doc) -> list[str]:
    """Documents already in ERPNext (entered by hand or by another tool) that carry this invoice no.

    Checks the field each document type uses for the external number. Returned as names; shown as a
    warning because a manual receipt JE may legitimately reuse the invoice no. as its reference.
    """
    if not (doc.invoice_no and doc.company):
        return []
    found = []
    mine = doc.name or ""
    je = frappe.db.sql(
        """select distinct je.name from `tabJournal Entry` je
        join `tabJournal Entry Account` jea on jea.parent = je.name
        where je.docstatus < 2 and je.company = %(company)s and je.cheque_no = %(no)s
          and ifnull(je.invoice_capture, '') != %(mine)s
          and (%(party)s = '' or jea.party = %(party)s)""",
        {"company": doc.company, "no": doc.invoice_no, "mine": mine, "party": doc.party or ""},
        pluck=True,
    )
    found += [f"Journal Entry {n}" for n in je]
    checks = [
        ("Purchase Invoice", "bill_no", "supplier"),
        ("Sales Order", "po_no", "customer"),
        ("Delivery Note", "po_no", "customer"),
        ("Purchase Receipt", "supplier_delivery_note", "supplier"),
    ]
    for dt, field, party_field in checks:
        filters = {"company": doc.company, field: doc.invoice_no, "docstatus": ("<", 2)}
        if doc.party and doc.party_type == ("Supplier" if party_field == "supplier" else "Customer"):
            filters[party_field] = doc.party
        rows = frappe.get_all(dt, filters=filters, fields=["name", "invoice_capture"], limit=10)
        found += [f"{dt} {r.name}" for r in rows if (r.invoice_capture or "") != mine][:5]
    return found


def split_notes(notes: list[str]) -> tuple[list[str], list[str]]:
    warnings = [n for n in notes if n.startswith(WARN)]
    return [n for n in notes if not n.startswith(WARN)], warnings


def review(doc) -> list[str]:
    settings = get_settings(doc.company)
    tol = tolerance(settings)
    notes = []
    if not settings:
        notes.append(_("No Invoice Capture Settings for company {0}").format(doc.company))
    if doc.flags.direction_guessed:
        notes.append(WARN + _("Company Tax ID matches neither seller nor buyer VAT; direction set to {0}").format(
            doc.direction))
    if doc.flags.lines_from_summary:
        notes.append(WARN + _("Line table not recognised - one summary line was created from the totals"))
    if not doc.invoice_no:
        notes.append(_("Invoice number not found"))
    elif doc.flags.is_draft or re.search(r"[Xx]{3,}", doc.invoice_no):
        notes.append(_("Invoice number {0} is a placeholder - this looks like a draft / calculation sheet").format(
            doc.invoice_no))
    if doc.flags.shared_vat:
        notes.append(_("VAT {0} belongs to several {1}s - add a Party Account rule for '{2}'").format(
            doc.flags.shared_vat, _(doc.party_type), counterparty(doc)[0]))
    target = doc.target_doctype or "Journal Entry"
    is_je = target == "Journal Entry"
    if targets.needs_party(target):
        if not doc.party:
            name, vat = counterparty(doc)
            notes.append(_("{0} not found for {1} (VAT {2})").format(_(doc.party_type or "Party"), name, vat))
        elif not doc.party_account and target in ("Journal Entry", "Sales Invoice", "Purchase Invoice"):
            notes.append(_("No receivable/payable account for {0}").format(doc.party))
    if is_je:
        for line in doc.lines:
            if not line.account:
                notes.append(_("Row {0} ({1}): no account").format(line.idx, line.description))
    notes += targets.review_target(doc, settings)

    line_taxable = sum(flt(l.taxable_amount) for l in doc.lines)
    line_tax = sum(flt(l.tax_amount) for l in doc.lines)
    if abs(line_taxable - flt(doc.total_excl_vat)) > tol:
        notes.append(_("Lines taxable {0} ≠ invoice total {1}").format(line_taxable, doc.total_excl_vat))
    if abs(line_tax - flt(doc.vat_amount)) > tol:
        notes.append(_("Lines VAT {0} ≠ invoice VAT {1}").format(line_tax, doc.vat_amount))
    expected = flt(doc.total_excl_vat) - flt(doc.retention) - flt(doc.advance_recoupment) \
        - flt(doc.other_deductions) + flt(doc.vat_amount) - flt(doc.prepayment_vat)
    if abs(expected - flt(doc.grand_total)) > tol:
        notes.append(_("Totals don't add up: expected {0}, invoice shows {1}").format(expected, doc.grand_total))

    for amount, acc, label in () if not is_je else (
        (doc.vat_amount, doc.vat_account, _("VAT Account")),
        (doc.retention, doc.retention_account, _("Retention Account")),
        (doc.advance_recoupment, doc.advance_account, _("Advance Account")),
        (doc.other_deductions, doc.deduction_account, _("Deductions Account")),
    ):
        if flt(amount) and not acc:
            notes.append(_("{0} is required").format(label))

    elsewhere = [] if (doc.journal_entry or doc.target_name) else find_posted_elsewhere(doc)
    if elsewhere:
        notes.append(WARN + _("Invoice no. {0} already appears in: {1} - check it is not booked twice").format(
            doc.invoice_no, ", ".join(elsewhere)))

    same = find_same_amount(doc)
    if same:
        notes.append(WARN + _("Same party and amount as invoice {0} - confirm it is not billed twice").format(same))

    dup = find_duplicate(doc)
    if dup:
        notes.insert(0, _("Duplicate of {0}").format(dup))
    return notes


def set_status(doc, notes: list[str]) -> None:
    doc.review_notes = "\n".join(notes) or None
    if doc.payment_entry:
        doc.status = "Paid"
    elif doc.journal_entry:
        doc.status = "JE Created"
    elif doc.target_name:
        doc.status = "Created"
    elif notes and notes[0].startswith(_("Duplicate of")):
        doc.status = "Duplicate"
    else:
        errors, warnings = split_notes(notes)
        doc.status = "Needs Review" if errors or (warnings and not doc.accept_warnings) else "Parsed"


# --------------------------------------------------------------------------- naming series
SERIES_PERIOD_FIELD = "custom_posting_period"


def apply_series_fields(voucher) -> None:
    """Fill custom_posting_period when the voucher's naming series uses it.

    Sites that name JE / PE by period (e.g. ``JV-.custom_posting_period.-.####``) set this
    field in the browser; vouchers created server-side would otherwise fail to name.
    """
    series_field = voucher.meta.get_field("naming_series")
    if not series_field:
        return
    series = voucher.get("naming_series") or series_field.default or ""
    tokens = {t.strip("{}") for t in re.split(r"[.]", series)}
    if SERIES_PERIOD_FIELD not in tokens:
        return
    if not voucher.meta.has_field(SERIES_PERIOD_FIELD):
        frappe.throw(_("The {0} naming series {1} needs the field {2}, which does not exist.").format(
            _(voucher.doctype), series, SERIES_PERIOD_FIELD))
    if not voucher.get(SERIES_PERIOD_FIELD):
        voucher.set(SERIES_PERIOD_FIELD, getdate(voucher.posting_date).strftime("%Y-%m"))
    voucher.naming_series = series


# --------------------------------------------------------------------------- journal entry
def _flip(doc) -> bool:
    """Rows are written in 'sales invoice' orientation; flip for purchase and credit notes."""
    return (doc.direction == "Purchase") != (doc.document_type == "Credit Note")


def _party_for(account: str, doc) -> dict:
    if frappe.get_cached_value("Account", account, "account_type") in ("Receivable", "Payable"):
        return {"party_type": doc.party_type, "party": doc.party}
    return {}


def build_je_rows(doc) -> list[dict]:
    settings = get_settings(doc.company)
    flip = _flip(doc)
    rows: list[dict] = []

    def add(account, amount, natural_debit, cost_center=None, project=None, party=None):
        amount = abs(flt(amount, 2))
        if not amount:
            return
        debit = natural_debit != flip
        row = {
            "account": account,
            "debit_in_account_currency": amount if debit else 0,
            "credit_in_account_currency": 0 if debit else amount,
            "cost_center": cost_center or doc.cost_center,
        }
        if project:
            row["project"] = project
        row.update(party or {})
        rows.append(row)

    add(doc.party_account, doc.grand_total, True, party={"party_type": doc.party_type, "party": doc.party})
    add(doc.retention_account, doc.retention, True, party=_party_for(doc.retention_account, doc) if doc.retention else {})
    add(doc.advance_account, doc.advance_recoupment, True,
        party=_party_for(doc.advance_account, doc) if doc.advance_recoupment else {})
    add(doc.deduction_account, doc.other_deductions, True)

    grouped: dict[tuple, float] = {}
    for line in doc.lines:
        key = (line.account, line.cost_center, line.project)
        grouped[key] = grouped.get(key, 0) + flt(line.taxable_amount)
    for (account, cc, project), amount in grouped.items():
        add(account, amount, False, cost_center=cc, project=project)
    add(doc.vat_account, flt(doc.vat_amount) - flt(doc.prepayment_vat), False)

    diff = flt(sum(r["debit_in_account_currency"] - r["credit_in_account_currency"] for r in rows), 2)
    if diff:
        if abs(diff) > tolerance(settings):
            frappe.throw(_("Journal Entry would be out of balance by {0}. Check the lines and totals.").format(diff))
        round_off, round_cc = frappe.get_cached_value(
            "Company", doc.company, ["round_off_account", "round_off_cost_center"]
        )
        if not round_off:
            frappe.throw(_("Set a Round Off Account on company {0}").format(doc.company))
        rows.append({
            "account": round_off, "cost_center": round_cc or doc.cost_center,
            "debit_in_account_currency": -diff if diff < 0 else 0,
            "credit_in_account_currency": diff if diff > 0 else 0,
        })
    return rows


def _gate(doc) -> None:
    """Stop when the capture still has errors, or warnings nobody accepted."""
    notes = review(doc)
    errors, warnings = split_notes(notes)
    if errors or (warnings and not doc.accept_warnings):
        set_status(doc, notes)
        doc.save()
        frappe.throw(_("Resolve these first:") + "<br>" + "<br>".join(errors or warnings)
                     + ("" if errors else "<br>" + _("Tick Accept Warnings if they are expected.")))


def create_document(doc, submit: bool = False) -> str:
    """Create whatever the capture's 'Create' field asks for."""
    target = doc.target_doctype or "Journal Entry"
    if target == "Journal Entry":
        return create_journal_entry(doc, submit)
    if doc.target_name:
        frappe.throw(_("{0} {1} already exists").format(_(target), doc.target_name))
    _gate(doc)
    settings = get_settings(doc.company)
    name = targets.create(doc, settings, submit=submit)
    if settings and settings.attach_pdf_to_je:
        attach_pdf(doc, name, target)
    save_learned_rules(doc)
    doc.target_name = name
    doc.status = "Created"
    doc.save()
    if submit and settings and settings.auto_create_pe and targets.TARGETS[target].get("pay"):
        create_payment_entry(doc, submit=bool(settings.auto_submit_pe))
    return name


def je_remark(doc) -> str:
    remark = _("{0} {1} - {2} ({3})").format(
        _(doc.document_type), doc.invoice_no, counterparty(doc)[0], doc.direction
    )
    if doc.original_ref:
        remark += " | " + _("Ref") + " " + doc.original_ref
    remark += " | " + "; ".join(f"{l.description} {flt(l.taxable_amount):,.2f}" for l in doc.lines)
    return remark[:1000]


# --------------------------------------------------------------------------- keep created drafts in step
SYNC_FIELDS = (
    "party", "party_account", "posting_date", "invoice_no", "invoice_date", "original_ref", "cost_center",
    "vat_account", "retention_account", "advance_account", "deduction_account", "total_excl_vat", "retention",
    "advance_recoupment", "other_deductions", "vat_amount", "prepayment_vat", "grand_total", "warehouse",
    "schedule_date", "document_type",
)
SYNC_LINE_FIELDS = ("description", "qty", "taxable_amount", "tax_rate", "tax_amount", "account", "cost_center",
                    "project", "item_code", "uom")


def fingerprint(doc) -> tuple:
    head = tuple(cstr(doc.get(f)) for f in SYNC_FIELDS)
    lines = tuple(tuple(cstr(l.get(f)) for f in SYNC_LINE_FIELDS) for l in doc.get("lines") or [])
    return head, lines


def created_document(doc) -> tuple[str, str] | tuple[None, None]:
    if doc.journal_entry:
        return "Journal Entry", doc.journal_entry
    if doc.target_name:
        return doc.target_doctype, doc.target_name
    return None, None


def update_draft(doc) -> None:
    """Rebuild a still-draft created document from the capture, keeping its name."""
    dt, dn = created_document(doc)
    target = frappe.get_doc(dt, dn)
    if target.docstatus != 0:
        frappe.throw(_("{0} {1} is submitted and cannot be changed").format(_(dt), dn))
    errors, _warnings = split_notes(review(doc))
    if errors:
        frappe.throw(_("Draft {0} {1} not updated - resolve these first:").format(_(dt), dn) + "<br>"
                     + "<br>".join(errors))
    settings = get_settings(doc.company)
    if dt == "Journal Entry":
        target.posting_date = doc.posting_date or target.posting_date
        target.cheque_no = doc.invoice_no
        target.cheque_date = doc.invoice_date or doc.posting_date
        target.user_remark = je_remark(doc)
        target.set("accounts", build_je_rows(doc))
    else:
        targets.ensure_items(doc, settings)
        fresh = targets.build(doc, settings)
        skip = {"name", "parent", "parenttype", "parentfield", "idx", "docstatus", "creation", "modified",
                "owner", "modified_by", "doctype"}
        for field in targets.HEADER_SYNC:
            if fresh.meta.has_field(field) and fresh.get(field) is not None:
                target.set(field, fresh.get(field))
        for table in ("items", "taxes"):
            if target.meta.has_field(table):
                target.set(table, [{k: v for k, v in r.as_dict().items() if k not in skip}
                                   for r in fresh.get(table) or []])
        for method in ("set_missing_values", "calculate_taxes_and_totals"):
            if hasattr(target, method):
                target.run_method(method)
    apply_series_fields(target)
    target.save()
    doc.add_comment("Info", _("Draft {0} {1} updated from this capture").format(_(dt), dn))


def create_journal_entry(doc, submit: bool = False) -> str:
    if doc.journal_entry:
        frappe.throw(_("Journal Entry {0} already exists").format(doc.journal_entry))
    _gate(doc)

    remark = je_remark(doc)

    je = frappe.get_doc({
        "doctype": "Journal Entry",
        "voucher_type": "Credit Note" if doc.document_type == "Credit Note" else
        ("Debit Note" if doc.document_type == "Debit Note" else "Journal Entry"),
        "company": doc.company,
        "posting_date": doc.posting_date or pick_posting_date(doc, get_settings(doc.company)),
        "cheque_no": doc.invoice_no,
        "cheque_date": doc.invoice_date or doc.posting_date,
        "user_remark": remark[:1000],
        "invoice_capture": doc.name,
        "accounts": build_je_rows(doc),
    })
    apply_series_fields(je)
    je.insert()

    settings = get_settings(doc.company)
    if settings and settings.attach_pdf_to_je:
        attach_pdf(doc, je.name)
    if submit:
        je.submit()

    save_learned_rules(doc)
    doc.journal_entry = je.name
    doc.target_doctype, doc.target_name = "Journal Entry", je.name
    doc.status = "JE Created"
    doc.save()

    if submit and settings and settings.auto_create_pe:
        create_payment_entry(doc, submit=bool(settings.auto_submit_pe))
    return je.name


# --------------------------------------------------------------------------- payment entry
def create_payment_entry(doc, submit: bool = False) -> str:
    if doc.payment_entry:
        frappe.throw(_("Payment Entry {0} already exists").format(doc.payment_entry))
    ref_dt = doc.target_doctype or "Journal Entry"
    ref_dn = doc.journal_entry if ref_dt == "Journal Entry" else doc.target_name
    if ref_dt != "Journal Entry" and not targets.TARGETS.get(ref_dt, {}).get("pay"):
        frappe.throw(_("Payment Entry is not available for {0}").format(_(ref_dt)))
    if not ref_dn:
        frappe.throw(_("Create the {0} first").format(_(ref_dt)))
    if frappe.db.get_value(ref_dt, ref_dn, "docstatus") != 1:
        frappe.throw(_("Submit {0} {1} first, so the payment can be allocated against it").format(_(ref_dt), ref_dn))
    party_account = targets.party_account_of(doc)
    if not party_account:
        from erpnext.accounts.party import get_party_account

        party_account = get_party_account(doc.party_type, doc.party, doc.company)

    settings = get_settings(doc.company)
    if not doc.payment_account:
        resolve_payment_account(doc, settings)
    if not doc.payment_account:
        frappe.throw(_("Set the Bank / Cash Account (Payment section) or add a Payment Entry rule"))

    amount = flt(doc.payment_amount) or abs(flt(doc.grand_total))
    if amount <= 0:
        frappe.throw(_("Payment amount must be greater than zero"))
    if amount - abs(flt(doc.grand_total)) > tolerance(settings):
        frappe.throw(_("Payment amount {0} is more than the invoice amount {1}").format(amount, doc.grand_total))

    pay_date = doc.payment_date or (
        nowdate() if settings and settings.payment_date_source == "Today" else doc.posting_date
    ) or nowdate()
    receipt = is_receipt(doc)

    pe = frappe.new_doc("Payment Entry")
    pe.update({
        "payment_type": "Receive" if receipt else "Pay",
        "company": doc.company,
        "posting_date": pay_date,
        "mode_of_payment": doc.mode_of_payment,
        "party_type": doc.party_type,
        "party": doc.party,
        "paid_from": party_account if receipt else doc.payment_account,
        "paid_to": doc.payment_account if receipt else party_account,
        "paid_amount": amount,
        "received_amount": amount,
        "source_exchange_rate": 1,
        "target_exchange_rate": 1,
        "reference_no": doc.invoice_no,
        "reference_date": pay_date,
        "cost_center": doc.cost_center,
        "remarks": _("Payment for {0} {1} - {2}").format(_(doc.document_type), doc.invoice_no, counterparty(doc)[0]),
        "invoice_capture": doc.name,
    })
    pe.append("references", {
        "reference_doctype": ref_dt,
        "reference_name": ref_dn,
        "allocated_amount": amount,
    })
    apply_series_fields(pe)
    pe.insert()  # validate() fills account currencies, balances and reference outstanding
    if submit:
        pe.submit()

    doc.payment_amount = amount
    doc.payment_date = pay_date
    doc.payment_entry = pe.name
    doc.status = "Paid"
    doc.save()
    return pe.name


def on_payment_entry_cancel(pe, method=None) -> None:
    for name in frappe.get_all("Invoice Capture", filters={"payment_entry": pe.name}, pluck="name"):
        doc = frappe.get_doc("Invoice Capture", name)
        doc.db_set({"payment_entry": None, "status": "JE Created" if doc.journal_entry else "Created"})


def attach_pdf(doc, je_name: str, doctype: str = "Journal Entry") -> None:
    src = frappe.db.get_value("File", {"file_url": doc.pdf_file}, ["file_name", "is_private"], as_dict=True) or {}
    frappe.get_doc({
        "doctype": "File", "file_url": doc.pdf_file, "file_name": src.get("file_name"),
        "is_private": src.get("is_private", 1), "attached_to_doctype": doctype,
        "attached_to_name": je_name,
    }).insert(ignore_permissions=True)


def save_learned_rules(doc) -> None:
    for line in doc.lines:
        if not line.remember:
            continue
        filters = {
            "company": doc.company, "document": "Journal Entry", "match_on": "Item Description",
            "match_type": "Equals", "pattern": line.description, "applies_to": ("in", ("Both", doc.direction)),
        }
        if line.account and not frappe.db.exists("Invoice Account Rule", filters):
            rule = frappe.get_doc({
                "doctype": "Invoice Account Rule", "company": doc.company, "applies_to": doc.direction,
                "document": "Journal Entry",
                "match_on": "Item Description", "match_type": "Equals", "pattern": line.description,
                "account": line.account, "cost_center": line.cost_center, "project": line.project,
                "priority": 20, "remarks": _("Saved from {0}").format(doc.name),
            }).insert()
            record_created(doc, "Invoice Account Rule", rule.name,
                           _("'{0}' → {1}").format(line.description, line.account))
        if line.item_code and not frappe.db.exists("Invoice Account Rule", {
            "company": doc.company, "document": "Item", "match_on": "Item Description",
            "match_type": "Equals", "pattern": line.description,
        }):
            item_rule = frappe.get_doc({
                "doctype": "Invoice Account Rule", "company": doc.company, "applies_to": "Both",
                "document": "Item", "match_on": "Item Description", "match_type": "Equals",
                "pattern": line.description, "item": line.item_code, "priority": 20,
                "remarks": _("Saved from {0}").format(doc.name),
            }).insert()
            record_created(doc, "Invoice Account Rule", item_rule.name,
                           _("'{0}' → Item {1}").format(line.description, line.item_code))
        line.remember = 0


# --------------------------------------------------------------------------- orchestration
def process(name: str) -> None:
    """Background job: read the PDF, review, optionally create the JE."""
    doc = frappe.get_doc("Invoice Capture", name)
    try:
        doc.error = None
        read_pdf(doc)
        set_status(doc, review(doc))
        doc.save()
    except Exception as e:
        frappe.db.rollback()
        doc = frappe.get_doc("Invoice Capture", name)
        doc.db_set({"status": "Error", "error": cstr(e)[:1000]})
        if not isinstance(e, frappe.ValidationError):
            frappe.log_error(title=f"Invoice Capture {name}")
        return

    settings = get_settings(doc.company)
    if settings and settings.auto_create_je and doc.status == "Parsed":
        try:
            create_document(doc, submit=bool(settings.auto_submit_je))
        except Exception as e:
            frappe.db.rollback()
            frappe.get_doc("Invoice Capture", name).db_set({"status": "Needs Review", "error": cstr(e)[:1000]})


def on_target_cancel(voucher, method=None) -> None:
    """A created document was cancelled or deleted: free the capture so it can be created again."""
    names = set(frappe.get_all("Invoice Capture", filters={"target_doctype": voucher.doctype,
                                                          "target_name": voucher.name}, pluck="name"))
    if voucher.doctype == "Journal Entry":
        names |= set(frappe.get_all("Invoice Capture", filters={"journal_entry": voucher.name}, pluck="name"))
    for name in names:
        frappe.get_doc("Invoice Capture", name).add_comment(
            "Info", _("{0} {1} was {2} by {3}").format(
                _(voucher.doctype), voucher.name, _("deleted") if method == "on_trash" else _("cancelled"),
                frappe.session.user))
        frappe.db.set_value("Invoice Capture", name, {
            "journal_entry": None, "target_name": None, "status": "Needs Review",
            "review_notes": _("{0} {1} was cancelled/deleted").format(_(voucher.doctype), voucher.name),
        })


on_journal_entry_cancel = on_target_cancel  # kept for hooks of earlier versions
