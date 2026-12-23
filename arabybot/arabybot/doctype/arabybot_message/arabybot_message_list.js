frappe.listview_settings["ArabyBot Message"] = {
	get_indicator(doc) {
		const color =
			{
				Queued: "gray",
				Waiting: "orange",
				Accepted: "blue",
				Sent: "blue",
				Delivered: "green",
				Read: "green",
				Uncertain: "orange",
			}[doc.status] || "red";
		return [__(doc.status), color, "status,=," + doc.status];
	},
};
