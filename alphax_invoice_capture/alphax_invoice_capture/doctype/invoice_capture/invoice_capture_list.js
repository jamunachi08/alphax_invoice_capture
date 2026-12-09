frappe.listview_settings["Invoice Capture"] = {
	add_fields: ["status", "journal_entry"],
	get_indicator(doc) {
		const colors = { Parsed: "green", "Needs Review": "orange", "JE Created": "blue", Paid: "green", Error: "red", Duplicate: "red", Pending: "gray" };
		return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
	},

	onload(listview) {
		listview.page.add_inner_button(__("Upload Invoice PDFs"), () => {
			const urls = [];
			let timer = null;
			const send = () => {
				const batch = urls.splice(0);
				if (!batch.length) return;
				const company = (listview.filters.find((f) => f[1] === "company") || [])[3];
				frappe.call({ method: "alphax_invoice_capture.api.upload", args: { file_urls: batch, company } })
					.then((r) => {
						frappe.show_alert({ message: __("{0} invoice(s) queued for reading", [(r.message || []).length]), indicator: "green" });
						listview.refresh();
						setTimeout(() => listview.refresh(), 6000);
					});
			};
			new frappe.ui.FileUploader({
				allow_multiple: true,
				restrictions: { allowed_file_types: [".pdf", ".zip"] },
				make_attachments_public: false,
				on_success(file) {
					urls.push(file.file_url);
					clearTimeout(timer);
					timer = setTimeout(send, 1500);
				},
			});
		});

		const bulk = (submit) => {
			const names = listview.get_checked_items(true);
			if (!names.length) return frappe.msgprint(__("Select invoices first"));
			frappe.call({ method: "alphax_invoice_capture.api.bulk_make_journal_entries", args: { names, submit } })
				.then(() => frappe.show_alert({ message: __("Creating Journal Entries in background"), indicator: "blue" }));
		};
		listview.page.add_actions_menu_item(__("Create Journal Entries (Draft)"), () => bulk(0), false);
		listview.page.add_actions_menu_item(__("Create & Submit Journal Entries"), () => bulk(1), false);

		const bulkPay = (submit) => {
			const names = listview.get_checked_items(true);
			if (!names.length) return frappe.msgprint(__("Select invoices first"));
			frappe.call({ method: "alphax_invoice_capture.api.bulk_make_payment_entries", args: { names, submit } })
				.then(() => frappe.show_alert({ message: __("Creating Payment Entries in background"), indicator: "blue" }));
		};
		listview.page.add_actions_menu_item(__("Create Payment Entries (Draft)"), () => bulkPay(0), false);
		listview.page.add_actions_menu_item(__("Create & Submit Payment Entries"), () => bulkPay(1), false);
	},
};
