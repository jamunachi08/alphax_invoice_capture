"""Turn whatever the user uploads (PDFs, ZIP, 7z, nested folders) into Invoice Captures.

No preparation of the files is needed: archives are opened recursively, non-PDF files are skipped,
and a PDF already captured before (same content) is never captured twice.
"""

from __future__ import annotations

import hashlib
import io
import os
import zipfile

import frappe
from frappe import _

MAX_DEPTH = 3


def _is_pdf(name: str, content: bytes) -> bool:
    return name.lower().endswith(".pdf") or content[:5] == b"%PDF-"


def _iter_archive(name: str, content: bytes, depth: int = 0):
    """Yield (path, bytes) for every PDF inside an archive, including archives inside archives."""
    lower = name.lower()
    if depth > MAX_DEPTH:
        return
    if lower.endswith(".zip") or content[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            for info in zf.infolist():
                if info.is_dir() or "__MACOSX" in info.filename:
                    continue
                yield from _member(info.filename, zf.read(info), depth)
    elif lower.endswith(".7z") or content[:6] == b"7z\xbc\xaf\x27\x1c":
        try:
            import py7zr
        except ImportError:
            frappe.throw(_("7z support is not installed on this site (py7zr). Upload ZIP or PDF instead."))
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:  # extractall works on every py7zr version
            with py7zr.SevenZipFile(io.BytesIO(content)) as sz:
                sz.extractall(path=tmp)
            for root, _dirs, files in os.walk(tmp):
                for fn in sorted(files):
                    full = os.path.join(root, fn)
                    with open(full, "rb") as fh:
                        data = fh.read()
                    yield from _member(os.path.relpath(full, tmp), data, depth)


def _member(path: str, data: bytes, depth: int):
    base = os.path.basename(path)
    if not base or base.startswith((".", "~$")):
        return
    if _is_pdf(base, data):
        yield path, data
    elif base.lower().endswith((".zip", ".7z")):
        yield from _iter_archive(base, data, depth + 1)
    else:
        yield path, None  # reported as skipped


def collect(name: str, content: bytes) -> tuple[list[tuple[str, bytes | None]], bool]:
    """Return ([(path, pdf_bytes_or_None)], is_archive)."""
    if _is_pdf(name, content):
        return [(name, content)], False
    if name.lower().endswith((".zip", ".7z")) or content[:2] in (b"PK", b"7z"):
        return list(_iter_archive(name, content)), True
    return [(name, None)], False


def intake(file_url: str, company: str | None = None) -> dict:
    result = {"created": [], "already_uploaded": [], "skipped": []}
    file_doc = frappe.get_doc("File", {"file_url": file_url})
    content = file_doc.get_content()
    if isinstance(content, str):
        content = content.encode()
    items, is_archive = collect(file_doc.file_name or file_url, content)

    for path, data in items:
        label = path if not is_archive else f"{file_doc.file_name}/{path}"
        if data is None:
            result["skipped"].append(label)
            continue
        digest = hashlib.sha256(data).hexdigest()
        existing = frappe.db.get_value("Invoice Capture", {"file_hash": digest, "status": ("!=", "Error")})
        if existing:
            result["already_uploaded"].append(f"{label} → {existing}")
            continue

        if is_archive:
            pdf = frappe.get_doc({
                "doctype": "File", "file_name": os.path.basename(path), "content": data, "is_private": 1,
            })
            pdf.insert(ignore_permissions=True)
        else:
            pdf = file_doc

        cap = frappe.get_doc({
            "doctype": "Invoice Capture", "pdf_file": pdf.file_url, "company": company or None,
            "file_hash": digest, "source_file": label[:140],
        })
        cap.insert()
        pdf.db_set({"attached_to_doctype": "Invoice Capture", "attached_to_name": cap.name,
                    "attached_to_field": "pdf_file"})
        result["created"].append(cap.name)

    if is_archive:  # the archive itself is no longer needed once its PDFs are stored
        frappe.delete_doc("File", file_doc.name, ignore_permissions=True)
    return result
