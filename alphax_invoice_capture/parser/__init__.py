from .zatca_text import parse_invoice_text  # noqa: F401


def extract_pdf_text(content: bytes) -> str:
    """Return the text layer of a PDF (pypdf ships with Frappe)."""
    import io

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    return "\n".join((page.extract_text() or "") for page in reader.pages)
