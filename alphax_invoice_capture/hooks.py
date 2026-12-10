app_name = "alphax_invoice_capture"
app_title = "AlphaX Invoice Capture"
app_publisher = "Neotec Integrated Solutions"
app_description = "Read KSA tax invoice PDFs and post them as Journal Entries using account rules"
app_email = "info@neotec.sa"
app_license = "Proprietary"
app_version = "2.2.0"

required_apps = ["erpnext"]

add_to_apps_screen = [
    {
        "name": "alphax_invoice_capture",
        "logo": "/assets/alphax_invoice_capture/images/logo.svg",
        "title": "Invoice Capture",
        "route": "/app/invoice-capture",
    }
]

after_install = "alphax_invoice_capture.install.after_install"
after_migrate = "alphax_invoice_capture.install.after_migrate"

_TARGET_DOCTYPES = [
    "Journal Entry", "Sales Invoice", "Sales Order", "Quotation", "Delivery Note", "Purchase Invoice",
    "Purchase Order", "Purchase Receipt", "Supplier Quotation", "Material Request",
]

doc_events = {
    **{
        dt: {
            "on_cancel": "alphax_invoice_capture.engine.on_target_cancel",
            "on_trash": "alphax_invoice_capture.engine.on_target_cancel",
        }
        for dt in _TARGET_DOCTYPES
    },
    "Payment Entry": {
        "on_cancel": "alphax_invoice_capture.engine.on_payment_entry_cancel",
        "on_trash": "alphax_invoice_capture.engine.on_payment_entry_cancel",
    },
}
