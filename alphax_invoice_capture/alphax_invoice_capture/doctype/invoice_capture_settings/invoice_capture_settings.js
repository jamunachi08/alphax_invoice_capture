frappe.ui.form.on("Invoice Capture Settings", {
	setup(frm) {
		const acc = () => ({ filters: { company: frm.doc.company, is_group: 0 } });
		[
			"income_account", "vat_output_account", "retention_receivable_account", "customer_advance_account",
			"sales_deduction_account", "expense_account", "vat_input_account", "retention_payable_account",
			"supplier_advance_account", "purchase_deduction_account",
		].forEach((f) => frm.set_query(f, acc));
		frm.set_query("default_cost_center", acc);
		const bank = () => ({ filters: { company: frm.doc.company, is_group: 0, account_type: ["in", ["Bank", "Cash"]] } });
		frm.set_query("receipt_account", bank);
		frm.set_query("default_warehouse", acc);
		frm.set_query("default_item_group", () => ({ filters: { is_group: 0 } }));
		frm.set_query("payment_account", bank);
	},
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Account Rules"), () =>
				frappe.set_route("List", "Invoice Account Rule", { company: frm.doc.company }));
			frm.add_custom_button(__("Invoice Captures"), () =>
				frappe.set_route("List", "Invoice Capture", { company: frm.doc.company }));
		}
	},
});
