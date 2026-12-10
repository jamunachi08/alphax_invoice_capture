frappe.query_reports["Invoice Capture Review"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select",
			options: ["", "Pending", "Parsed", "Needs Review", "JE Created", "Paid", "Error", "Duplicate"] },
		{ fieldname: "only_open", label: __("Only Not Posted"), fieldtype: "Check", default: 1 },
		{ fieldname: "only_new_records", label: __("Only With New Records"), fieldtype: "Check" },
		{ fieldname: "from_date", label: __("Uploaded From"), fieldtype: "Date" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "status" && data) {
			const c = { Parsed: "green", Paid: "green", "JE Created": "blue", "Needs Review": "orange", Error: "red", Duplicate: "red" }[data.status];
			if (c) value = `<span class="indicator-pill ${c}">${value}</span>`;
		}
		return value;
	},
};
