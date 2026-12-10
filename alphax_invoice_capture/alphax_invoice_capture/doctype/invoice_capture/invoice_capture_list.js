frappe.listview_settings["Invoice Capture"] = {
	add_fields: ["status", "journal_entry"],
	get_indicator(doc) {
		const colors = { Parsed: "green", "Needs Review": "orange", "JE Created": "blue", Created: "blue", Paid: "green", Error: "red", Duplicate: "red", Pending: "gray" };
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
				frappe.call({
					method: "alphax_invoice_capture.api.upload", args: { file_urls: batch, company },
					freeze: true, freeze_message: __("Opening files..."),
				}).then((r) => {
					const s = r.message || {};
					const list = (items) => (items || []).slice(0, 15).map((x) => "<li>" + frappe.utils.escape_html(x) + "</li>").join("")
						+ ((items || []).length > 15 ? "<li>…</li>" : "");
					let html = `<p><b>${__("New invoices queued for reading")}: ${(s.created || []).length}</b></p>`;
					if ((s.already_uploaded || []).length)
						html += `<p>${__("Already uploaded before (not added again)")}: ${s.already_uploaded.length}</p><ul>${list(s.already_uploaded)}</ul>`;
					if ((s.skipped || []).length)
						html += `<p>${__("Skipped - not a PDF")}: ${s.skipped.length}</p><ul>${list(s.skipped)}</ul>`;
					frappe.msgprint({ title: __("Upload Summary"), message: html, indicator: "green" });
					listview.refresh();
					setTimeout(() => listview.refresh(), 8000);
				});
			};
			new frappe.ui.FileUploader({
				allow_multiple: true,
				restrictions: { allowed_file_types: [".pdf", ".zip", ".7z"] },
				make_attachments_public: false,
				on_success(file) {
					urls.push(file.file_url);
					clearTimeout(timer);
					timer = setTimeout(send, 1500);
				},
			});
		});

		listview.page.add_inner_button(__("Review Report"), () => frappe.set_route("query-report", "Invoice Capture Review"));

		const bulk = (submit) => {
			const names = listview.get_checked_items(true);
			if (!names.length) return frappe.msgprint(__("Select invoices first"));
			frappe.call({ method: "alphax_invoice_capture.api.bulk_make_journal_entries", args: { names, submit } })
				.then(() => frappe.show_alert({ message: __("Creating documents in background"), indicator: "blue" }));
		};
		listview.page.add_actions_menu_item(__("Create Documents (Draft)"), () => bulk(0), false);
		listview.page.add_actions_menu_item(__("Create & Submit Documents"), () => bulk(1), false);
		listview.page.add_actions_menu_item(__("Change 'Create' To..."), () => {
			const names = listview.get_checked_items(true);
			if (!names.length) return frappe.msgprint(__("Select documents first"));
			frappe.prompt({
				fieldname: "target", fieldtype: "Select", label: __("Create"), reqd: 1,
				options: ["Journal Entry", "Sales Invoice", "Sales Order", "Quotation", "Delivery Note", "Purchase Invoice",
					"Purchase Order", "Purchase Receipt", "Supplier Quotation", "Material Request"],
			}, (v) => frappe.call({ method: "alphax_invoice_capture.api.set_target", args: { names, target: v.target } })
				.then((r) => { frappe.show_alert({ message: __("{0} updated", [r.message]), indicator: "green" }); listview.refresh(); }),
			__("Change 'Create' For Selected"));
		}, false);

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
