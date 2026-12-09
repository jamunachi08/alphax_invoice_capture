frappe.ui.form.on("Invoice Account Rule", {
	setup(frm) {
		frm.set_query("account", () => {
			const filters = { company: frm.doc.company, is_group: 0 };
			if (frm.doc.document === "Payment Entry") filters.account_type = ["in", ["Bank", "Cash"]];
			return { filters };
		});
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("project", () => ({ filters: { company: frm.doc.company } }));
	},
	document(frm) {
		frm.set_value("account", null);
		frm.set_df_property("account", "label",
			frm.doc.document === "Payment Entry" ? __("Bank / Cash Account") : __("Account"));
	},
	refresh(frm) {
		if (frm.doc.document === "Payment Entry") frm.set_df_property("account", "label", __("Bank / Cash Account"));
	},
});
