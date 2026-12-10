"""Text parser for KSA (ZATCA-style) bilingual tax invoices.

Pure Python - no Frappe imports - so it can be unit-tested in isolation.
Input is the text layer extracted from the PDF; output is a plain dict.
"""

from __future__ import annotations

import re
import unicodedata

AR_RANGE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]+")
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
AMT = r"-?[\d,]+\.\d{1,3}"
VAT_RE = re.compile(r"\b3\d{13}3\b")
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})|(\d{2}[/-]\d{2}[/-]\d{4})")


# label -> output key. Number may appear before or after the label.
TOTAL_LABELS = [
    ("total_excl_vat", r"Total\s*\(Excluding\s*Vat\)|Total\s+Excluding\s+VAT|Total\s+Taxable\s+Amount"),
    ("retention", r"Retention"),
    ("advance_recoupment", r"Advance\s+Recoupment"),
    ("other_deductions", r"Other\s+Deductions"),
    ("due_amount", r"Due\s+Amount(?!\s*\(Including)"),
    ("vat_amount", r"Tax\s+Amount\s+of\s+invoice|Total\s+VAT|VAT\s+Amount"),
    ("prepayment_vat", r"Tax\s+Amount\s+of\s+Prepayment"),
    ("grand_total", r"Due\s+Amount\s*\(Including\s*Vat\)|Total\s*\(Including\s*VAT\)|Grand\s+Total|Total\s+Amount\s+Due"),
]


NUMS_RE = re.compile(
    rf"(?P<rate>{AMT})\s+(?P<qty>{AMT})\s+(?P<disc>{AMT})\s+(?P<taxable>{AMT})\s+"
    rf"(?P<tax_rate>\d+(?:\.\d+)?)%?\s+(?P<tax>{AMT})\s+(?P<total>{AMT})"
)
# Arabic amounts are stripped by _clean(), leaving runs like ". , . . ." - they close each item row
JUNK_TAIL = re.compile(r"(?:\s*[.,]){3,}\s*$")
HEADER_END = re.compile(r"^\(?Include\s+Vat\)?$", re.I)
TABLE_END = re.compile(r"^(Total\s+Amounts|Total\s*\(Excluding|Sub\s*Total)", re.I)


def dedupe(text: str | None) -> str | None:
    """Bilingual layouts often print the English value twice: 'X Y X Y' -> 'X Y'."""
    if not text:
        return text
    words = text.split()
    n = len(words)
    if n % 2 == 0 and n and words[: n // 2] == words[n // 2:]:
        return " ".join(words[: n // 2])
    return text


def _clean_desc(desc: str) -> str:
    desc = dedupe(re.sub(r"\s+", " ", desc).strip(" -#/,.")) or ""
    if desc.count("(") > desc.count(")"):
        desc += ")"
    elif desc.count(")") > desc.count("("):
        desc = desc.rstrip(")").strip()
    return desc or "Item"


def _item(desc: str, m: re.Match) -> dict:
    return {
        "description": _clean_desc(desc),
        "rate": _flt(m["rate"]), "qty": _flt(m["qty"]), "discount": _flt(m["disc"]),
        "taxable_amount": _flt(m["taxable"]), "tax_rate": _flt(m["tax_rate"]),
        "tax_amount": _flt(m["tax"]), "line_total": _flt(m["total"]),
    }


def _segment_items(text: str) -> list[dict]:
    """One table segment may hold one or more numeric groups; text around them is the description."""
    matches = list(NUMS_RE.finditer(text))
    if not matches:
        return []
    if len(matches) == 1:
        m = matches[0]
        return [_item(text[:m.start()] + " " + text[m.end():], m)]
    out, prev = [], 0
    for m in matches:  # description precedes its numbers
        out.append(_item(text[prev:m.start()], m))
        prev = m.end()
    return out


def parse_line_items(lines: list[str]) -> list[dict]:
    start = next((i + 1 for i, l in enumerate(lines) if HEADER_END.match(l)), None)
    if start is None:
        start = next((i + 1 for i, l in enumerate(lines) if re.match(r"^Item of good", l, re.I)), 0)
    items, seg = [], []
    for ln in lines[start:]:
        if TABLE_END.match(ln):
            break
        ended = bool(JUNK_TAIL.search(ln))
        ln = JUNK_TAIL.sub("", ln).strip()
        if ln and not re.fullmatch(r"[\s/()#.,|-]*", ln):
            seg.append(ln)
        if ended and seg:
            items += _segment_items(" ".join(seg))
            seg = []
    if seg:
        items += _segment_items(" ".join(seg))
    return items


def _flt(s: str | None) -> float:
    if not s:
        return 0.0
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return 0.0


def _clean(line: str) -> str:
    """Drop Arabic script and collapse whitespace, keep latin text and numbers."""
    line = AR_RANGE.sub(" ", line)
    line = line.replace("(", "(").replace(")", ")")
    return re.sub(r"\s+", " ", line).strip(" :")


def _norm_date(m: re.Match | None) -> str | None:
    if not m:
        return None
    if m.group(1):
        return m.group(1)
    d, mth, y = re.split(r"[/-]", m.group(2))
    return f"{y}-{mth}-{d}"


def _after_label(lines: list[str], label: str) -> str | None:
    rx = re.compile(rf"^{label}\s*#?\s*:?\s*(.*)$", re.I)
    for ln in lines:
        m = rx.match(ln)
        if m:
            val = dedupe(m.group(1).strip(" -#:"))
            return val or None
    return None


def _date_after(lines: list[str], label: str) -> str | None:
    rx = re.compile(label, re.I)
    for ln in lines:
        if rx.search(ln):
            return _norm_date(DATE_RE.search(ln))
    return None


def _section(lines: list[str], start: str, end: str) -> list[str]:
    out, on = [], False
    for ln in lines:
        if re.match(rf"^{start}\b", ln, re.I):
            on = True
        elif on and re.match(rf"^{end}\b", ln, re.I):
            break
        if on:
            out.append(ln)
    return out


def _party(section: list[str], keyword: str) -> tuple[str | None, str | None]:
    name = None
    for ln in section:
        m = re.match(rf"^(?:{keyword}|Name)\s+(.+)$", ln, re.I)
        if m and not re.match(r"^(Street|Building|Additional|Postal|Vat|CR)\b", m.group(1), re.I):
            name = dedupe(m.group(1).strip())
            break
    vat = None
    for ln in section:
        m = re.search(r"Vat\s*#?\s*:?\s*(\d{15})", ln, re.I) or VAT_RE.search(ln)
        if m:
            vat = m.group(1) if m.lastindex else m.group(0)
            break
    return name, vat


def _amount_for(lines: list[str], label: str) -> float | None:
    rx_after = re.compile(rf"({AMT})\s+(?:{label})", re.I)
    rx_before = re.compile(rf"(?:{label})\s*:?\s*(?:SAR|SR)?\s*({AMT})", re.I)
    for ln in lines:
        m = rx_after.search(ln) or rx_before.search(ln)
        if m:
            return _flt(m.group(1))
    return None


def detect_document_type(raw: str) -> str:
    t = unicodedata.normalize("NFKC", raw)
    low = t.lower()
    if "credit note" in low or "إشعار دائن" in t or "اشعار دائن" in t:
        return "Credit Note"
    if "debit note" in low or "إشعار مدين" in t or "اشعار مدين" in t:
        return "Debit Note"
    return "Invoice"


def parse_invoice_text(raw: str) -> dict:
    raw = unicodedata.normalize("NFKC", raw or "")
    lines = [c for c in (_clean(l) for l in raw.splitlines()) if c]
    eng_lines = [l.translate(AR_DIGITS) for l in lines]

    seller_sec = _section(eng_lines, "Seller", "Buyer")
    buyer_sec = _section(eng_lines, "Buyer", r"Line Items|Item of good|Description")
    seller_name, seller_vat = _party(seller_sec, "Seller")
    buyer_name, buyer_vat = _party(buyer_sec, "Buyer")

    if not (seller_vat and buyer_vat):  # layout fallback: first two VAT numbers in order
        found = []
        for ln in eng_lines:
            found += [v for v in VAT_RE.findall(ln) if v not in found]
        seller_vat = seller_vat or (found[0] if found else None)
        buyer_vat = buyer_vat or (found[1] if len(found) > 1 else None)

    items = parse_line_items(eng_lines)

    totals = {key: _amount_for(eng_lines, lbl) for key, lbl in TOTAL_LABELS}

    invoice_no = _after_label(eng_lines, r"Invoice\s*(?:#|No\.?|Number)")
    if invoice_no:
        invoice_no = invoice_no.split()[0]

    data = {
        "is_draft": bool(invoice_no and re.search(r"[Xx]{3,}", invoice_no)),
        "document_type": detect_document_type(raw),
        "invoice_no": invoice_no,
        "invoice_date": _date_after(eng_lines, r"Date of Supply")
        or _date_after(eng_lines, r"Issue Date|Invoice Date"),
        "note_date": _date_after(eng_lines, r"Note Date"),
        "original_ref": _after_label(eng_lines, r"Original Invoice Ref"),
        "project_ref": _after_label(eng_lines, r"Project"),
        "contract_no": _after_label(eng_lines, r"Contract"),
        "ipc_no": _after_label(eng_lines, r"IPC"),
        "seller_name": seller_name,
        "seller_vat": seller_vat,
        "buyer_name": buyer_name,
        "buyer_vat": buyer_vat,
        "lines": items,
    }
    for k, v in totals.items():
        data[k] = v or 0.0

    # Derive what the layout didn't print explicitly
    if not data["total_excl_vat"] and items:
        data["total_excl_vat"] = round(sum(i["taxable_amount"] for i in items), 2)
    if not data["vat_amount"] and items:
        data["vat_amount"] = round(sum(i["tax_amount"] for i in items), 2)
    if not data["due_amount"]:
        data["due_amount"] = round(
            data["total_excl_vat"] - data["retention"] - data["advance_recoupment"] - data["other_deductions"], 2
        )
    if not data["grand_total"]:
        data["grand_total"] = round(data["due_amount"] + data["vat_amount"] - data["prepayment_vat"], 2)

    # No parsable line table: single summary line so the JE can still be built
    if not items and data["total_excl_vat"]:
        rate = round(data["vat_amount"] * 100 / data["total_excl_vat"], 2) if data["total_excl_vat"] else 0
        data["lines"] = [{
            "description": "Invoice total",
            "rate": data["total_excl_vat"], "qty": 1, "discount": 0,
            "taxable_amount": data["total_excl_vat"], "tax_rate": rate,
            "tax_amount": data["vat_amount"],
            "line_total": round(data["total_excl_vat"] + data["vat_amount"], 2),
        }]
        data["lines_from_summary"] = True
    return data

