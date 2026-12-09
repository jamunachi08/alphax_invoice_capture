app_name = "alphax_invoice_capture"
app_title = "AlphaX Invoice Capture"
app_publisher = "Neotec Integrated Solutions"
app_description = "Read KSA tax invoice PDFs and post them as Journal Entries using account rules"
app_email = "info@neotec.sa"
app_license = "Proprietary"
app_version = "1.1.0"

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

doc_events = {
    "Journal Entry": {
        "on_cancel": "alphax_invoice_capture.engine.on_journal_entry_cancel",
        "on_trash": "alphax_invoice_capture.engine.on_journal_entry_cancel",
    },
    "Payment Entry": {
        "on_cancel": "alphax_invoice_capture.engine.on_payment_entry_cancel",
        "on_trash": "alphax_invoice_capture.engine.on_payment_entry_cancel",
    },
}
