frappe.ui.form.on("ArabyBot Settings", {
	refresh(frm) {
		frm.set_intro(
			__("Messages are WhatsApp templates approved by Meta, sent from your own number on ArabyBot.") +
				' <a href="https://arabybot.com/integrations/erpnext" target="_blank" rel="noopener">' +
				__("How to set it up") +
				"</a>"
		);
		frm.add_custom_button(__("Test and read templates"), () => {
			const connect = () =>
				frm.call({ doc: frm.doc, method: "connect", freeze: true }).then((answer) => {
					if (!answer.message) return;
					frappe.show_alert({
						message: __("Connected. {0} templates read.", [answer.message.templates]),
						indicator: "green",
					});
					frm.reload_doc();
				});
			frm.is_dirty() ? frm.save().then(connect) : connect();
		}).addClass("btn-primary");
		frm.add_custom_button(__("Rules"), () => frappe.set_route("List", "ArabyBot Rule"));
		frm.add_custom_button(__("Messages"), () => frappe.set_route("List", "ArabyBot Message"));
	},
});
