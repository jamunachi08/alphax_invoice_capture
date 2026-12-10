frappe.ui.form.on("Invoice Account Rule", {
	setup(frm) {
		frm.set_query("account", () => {
			const filters = { company: frm.doc.company, is_group: 0 };
			if (frm.doc.document === "Payment Entry") filters.account_type = ["in", ["Bank", "Cash"]];
			if (frm.doc.document === "Party Account")
				filters.account_type = frm.doc.party_type === "Supplier" || frm.doc.applies_to === "Purchase" ? "Payable" : "Receivable";
			return { filters };
		});
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("project", () => ({ filters: { company: frm.doc.company } }));
	},
	document(frm) {
		frm.set_value("account", null);
		if (frm.doc.document !== "Item") frm.set_value("item", null);
		frm.set_df_property("account", "label",
			frm.doc.document === "Payment Entry" ? __("Bank / Cash Account")
				: frm.doc.document === "Party Account" ? __("Receivable / Payable Account") : __("Account"));
		if (frm.doc.document === "Party Account" && !frm.doc.party_type) frm.set_value("party_type", "Customer");
	},
	party_type(frm) {
		frm.set_value("party", null);
		frm.set_value("applies_to", frm.doc.party_type === "Supplier" ? "Purchase" : "Sales");
	},
	refresh(frm) {
		if (frm.doc.document === "Payment Entry") frm.set_df_property("account", "label", __("Bank / Cash Account"));
		if (frm.doc.document === "Party Account") frm.set_df_property("account", "label", __("Receivable / Payable Account"));
	},
});
