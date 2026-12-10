const IC = "alphax_invoice_capture.api.";

frappe.ui.form.on("Invoice Capture", {
	setup(frm) {
		const q = () => ({ filters: { company: frm.doc.company, is_group: 0 } });
		["party_account", "vat_account", "retention_account", "advance_account", "deduction_account", "cost_center"]
			.forEach((f) => frm.set_query(f, q));
		frm.set_query("account", "lines", q);
		frm.set_query("warehouse", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("payment_account", () => ({
			filters: { company: frm.doc.company, is_group: 0, account_type: ["in", ["Bank", "Cash"]] } }));
		frm.set_query("cost_center", "lines", q);
		frm.set_query("project", "lines", () => ({ filters: { company: frm.doc.company } }));
	},

	target_doctype(frm) {
		if (!frm.is_new() && !frm.doc.target_name) frm.save();
	},

	accept_warnings(frm) {
		if (!frm.is_new()) frm.save();
	},

	refresh(frm) {
		const colors = { Parsed: "green", "Needs Review": "orange", "JE Created": "blue", Created: "blue", Paid: "green", Error: "red", Duplicate: "red", Pending: "gray" };
		if (frm.doc.status) frm.page.set_indicator(__(frm.doc.status), colors[frm.doc.status] || "gray");
		if (frm.doc.review_notes) {
			const notes = frm.doc.review_notes.split("\n");
			const errors = notes.filter((n) => !n.startsWith("⚠"));
			frm.dashboard.set_headline_alert(
				notes.map((n) => frappe.utils.escape_html(n)).join("<br>"), errors.length ? "red" : "orange");
		}
		if (frm.doc.new_records) {
			const links = frm.doc.new_records.split("\n").map((line) => {
				const m = line.match(/^([^:]+): (.+?)(?: \| (.*))?$/);
				if (!m) return frappe.utils.escape_html(line);
				const href = `/app/${frappe.router.slug(m[1])}/${encodeURIComponent(m[2])}`;
				return `${__(m[1])}: <a href="${href}">${frappe.utils.escape_html(m[2])}</a>`
					+ (m[3] ? ` - ${frappe.utils.escape_html(m[3])}` : "");
			});
			frm.set_intro(`<b>${__("Created automatically - please review")}:</b><br>${links.join("<br>")}`, "blue");
		}
		if (frm.is_new()) return;

		if (frm.doc.pdf_file) {
			frm.add_custom_button(__("Open PDF"), () => window.open(frm.doc.pdf_file, "_blank"));
		}
		const target = frm.doc.target_doctype || "Journal Entry";
		const created = frm.doc.target_name || frm.doc.journal_entry;
		const PAYABLE = ["Journal Entry", "Sales Invoice", "Purchase Invoice", "Sales Order", "Purchase Order"];
		const done = (r) => { frm.reload_doc(); if (r.message) frappe.show_alert({ message: __("Created {0}", [r.message]), indicator: "green" }); };

		if (created) {
			frm.add_custom_button(__(target), () => frappe.set_route("Form", target, created), __("View"));
			frappe.db.get_value(target, created, "docstatus").then((r) => {
				const ds = r.message && r.message.docstatus;
				if (ds === 0) {
					frm.dashboard.add_comment(__("{0} {1} is a draft: changes saved here update it automatically.", [__(target), created]), "green", true);
					frm.add_custom_button(__("Read PDF Again"), () =>
						frm.call({ method: IC + "read_again", args: { name: frm.doc.name }, freeze: true,
							freeze_message: __("Reading document...") }).then(() => frm.reload_doc()), __("Actions"));
				} else if (ds === 1 && !frm.doc.payment_entry) {
					frm.dashboard.add_comment(__("{0} {1} is submitted: to change it, cancel it first.", [__(target), created]), "orange", true);
					frm.add_custom_button(__("Cancel {0} & Edit", [__(target)]), () =>
						frappe.confirm(__("Cancel {0} {1}? The capture will be freed so you can correct it and create it again.", [__(target), created]),
							() => frm.call({ method: IC + "cancel_and_edit", args: { name: frm.doc.name }, freeze: true })
								.then(() => frm.reload_doc())), __("Actions"));
				}
			});
			if (frm.doc.payment_entry) {
				frm.add_custom_button(__("Payment Entry"), () => frappe.set_route("Form", "Payment Entry", frm.doc.payment_entry), __("View"));
				return;
			}
			if (!PAYABLE.includes(target)) return;
			const pay = (submit) => frm.call({
				method: IC + "make_payment_entry", args: { name: frm.doc.name, submit }, freeze: true,
				freeze_message: __("Creating Payment Entry..."),
			}).then(done);
			frm.add_custom_button(__("Create Payment Entry (Draft)"), () => pay(0), __("Create"));
			frm.add_custom_button(__("Create & Submit Payment Entry"), () => pay(1), __("Create"));
			frm.page.set_primary_action(__("Create Payment Entry"), () => pay(0));
			return;
		}
		frm.add_custom_button(__("Read PDF Again"), () =>
			frm.call({ method: IC + "read_again", args: { name: frm.doc.name }, freeze: true,
				freeze_message: __("Reading document...") }).then(() => frm.reload_doc()), __("Actions"));
		frm.add_custom_button(__("Apply Rules"), () =>
			frm.call({ method: IC + "apply_rules", args: { name: frm.doc.name, overwrite: 1 }, freeze: true })
				.then(() => frm.reload_doc()), __("Actions"));

		if (["Parsed", "Needs Review"].includes(frm.doc.status)) {
			const make = (submit) => frm.call({
				method: IC + "make_document", args: { name: frm.doc.name, submit }, freeze: true,
				freeze_message: __("Creating {0}...", [__(target)]),
			}).then(done);
			frm.add_custom_button(__("{0} (Draft)", [__(target)]), () => make(0), __("Create"));
			frm.add_custom_button(__("{0} (Submit)", [__(target)]), () => make(1), __("Create"));
			frm.page.set_primary_action(__("Create {0}", [__(target)]), () => make(0));
		}
	},
});

frappe.ui.form.on("Invoice Capture Line", {
	taxable_amount: (frm, cdt, cdn) => recalc(frm, cdt, cdn),
	tax_rate: (frm, cdt, cdn) => recalc(frm, cdt, cdn),
});

function recalc(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	const tax = flt((row.taxable_amount * row.tax_rate) / 100, 2);
	frappe.model.set_value(cdt, cdn, { tax_amount: tax, line_total: flt(row.taxable_amount + tax, 2) });
}
