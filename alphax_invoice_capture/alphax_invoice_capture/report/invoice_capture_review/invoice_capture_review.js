frappe.query_reports["Invoice Capture Review"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select",
			options: ["", "Pending", "Parsed", "Needs Review", "JE Created", "Created", "Paid", "Error", "Duplicate"] },
		{ fieldname: "target_doctype", label: __("Create"), fieldtype: "Select",
			options: ["", "Journal Entry", "Sales Invoice", "Sales Order", "Quotation", "Delivery Note", "Purchase Invoice",
				"Purchase Order", "Purchase Receipt", "Supplier Quotation", "Material Request"] },
		{ fieldname: "only_open", label: __("Only Not Posted"), fieldtype: "Check", default: 1 },
		{ fieldname: "only_new_records", label: __("Only With New Records"), fieldtype: "Check" },
		{ fieldname: "from_date", label: __("Uploaded From"), fieldtype: "Date" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "status" && data) {
			const c = { Parsed: "green", Paid: "green", "JE Created": "blue", Created: "blue", "Needs Review": "orange", Error: "red", Duplicate: "red" }[data.status];
			if (c) value = `<span class="indicator-pill ${c}">${value}</span>`;
		}
		return value;
	},
};
