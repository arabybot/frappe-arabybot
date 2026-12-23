frappe.ui.form.on("ArabyBot Message", {
	refresh(frm) {
		frm.disable_save();
		const run = (method) =>
			frm.call({ doc: frm.doc, method, freeze: true }).then(() => frm.reload_doc());
		if (["Failed", "Uncertain"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Send again"), () => {
				if (frm.doc.status === "Failed") return run("send_again");
				frappe.confirm(
					__("This message may have arrived. Send it a second time?"),
					() => run("send_again")
				);
			});
		}
		if (frm.doc.message_id && ["Accepted", "Sent", "Delivered"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Refresh the status"), () => run("refresh_status"));
		}
	},
});
