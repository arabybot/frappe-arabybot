frappe.listview_settings["ArabyBot Template"] = {
	get_indicator(doc) {
		const color = { APPROVED: "green", PENDING: "orange" }[doc.status] || "red";
		return [doc.status, color, "status,=," + doc.status];
	},
};
