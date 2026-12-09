frappe.ui.form.on("Invoice Account Rule", {
	setup(frm) {
		const q = () => ({ filters: { company: frm.doc.company, is_group: 0 } });
		frm.set_query("account", q);
		frm.set_query("cost_center", q);
		frm.set_query("project", () => ({ filters: { company: frm.doc.company } }));
	},
});
