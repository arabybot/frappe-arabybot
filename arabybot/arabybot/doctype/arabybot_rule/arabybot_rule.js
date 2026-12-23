frappe.ui.form.on("ArabyBot Rule", {
	setup(frm) {
		frm.set_query("document_type", () => ({ filters: { istable: 0, issingle: 0 } }));
		frm.set_query("template", () => ({ filters: { status: "APPROVED" } }));
		frm.set_query("print_format", () => ({ filters: { doc_type: frm.doc.document_type } }));
		frm.get_field("template_values").grid.cannot_add_rows = true;
	},

	refresh(frm) {
		load_fields(frm);
		if (frm.is_new()) return;
		frm.add_custom_button(__("Try it on a document"), () => try_it(frm)).addClass("btn-primary");
		frm.add_custom_button(__("Messages"), () =>
			frappe.set_route("List", "ArabyBot Message", { rule: frm.doc.name })
		);
	},

	document_type(frm) {
		frm.set_value({ value_field: "", date_field: "", phone_field: "", second_phone_field: "" });
		frm.clear_table("conditions");
		frm.refresh_field("conditions");
		load_fields(frm).then((choices) => {
			if (!choices) return;
			if (!choices.submittable && ["Submit", "Cancel"].includes(frm.doc.event)) {
				frm.set_value("event", "New");
			}
			if (choices.phones.length) frm.set_value("phone_field", choices.phones[0].value);
		});
	},

	template(frm) {
		if (!frm.doc.template) return;
		frappe.db.get_value("ArabyBot Template", frm.doc.template, "parts").then(({ message }) => {
			const old = {};
			(frm.doc.template_values || []).forEach((row) => (old[row.part + row.variable] = row.value));
			frm.clear_table("template_values");
			JSON.parse(message.parts || "[]").forEach((part) =>
				frm.add_child("template_values", { ...part, value: old[part.part + part.variable] || "" })
			);
			frm.refresh_field("template_values");
		});
	},
});

function load_fields(frm) {
	if (!frm.doc.document_type) return Promise.resolve();
	return frappe
		.call("arabybot.arabybot.doctype.arabybot_rule.arabybot_rule.field_choices", {
			document_type: frm.doc.document_type,
		})
		.then(({ message: choices }) => {
			const empty = [{ value: "", label: "" }];
			frm.set_df_property("value_field", "options", empty.concat(choices.fields));
			frm.set_df_property("date_field", "options", empty.concat(choices.dates));
			frm.set_df_property("phone_field", "options", empty.concat(choices.phones));
			frm.set_df_property("second_phone_field", "options", empty.concat(choices.phones));
			frm.get_field("conditions").grid.update_docfield_property(
				"field",
				"options",
				empty.concat(choices.fields)
			);
			show_help(frm, choices.fields);
			return choices;
		});
}

function show_help(frm, fields) {
	const chip = (value, title) =>
		`<code class="arabybot-field" role="button" tabindex="0" title="${frappe.utils.escape_html(title)}"
			style="display:inline-block;margin:2px;cursor:pointer">{${value}}</code>`;
	const wrapper = frm.get_field("fields_help").$wrapper;
	wrapper.html(
		`<p class="text-muted small">${__(
			"Write your own text and put the document's fields in it. Click one to copy it:"
		)}</p>
		<div dir="ltr" style="max-height:160px;overflow:auto">
			${chip("name", __("Document name"))}${chip("pdf_link", __("Link of the PDF"))}
			${fields.map((field) => chip(field.value, field.label)).join("")}
		</div>
		<p class="text-muted small">${__(
			"A field of a linked document works too, for example {customer.customer_group}. {pdf_link} opens the PDF for anyone who has the message."
		)}</p>`
	);
	const copy = (event) => frappe.utils.copy_to_clipboard(event.currentTarget.textContent);
	wrapper.find(".arabybot-field").on("click", copy);
	wrapper.find(".arabybot-field").on("keydown", (event) => event.key === "Enter" && copy(event));
}

function try_it(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Try it on a document"),
		fields: [
			{
				fieldname: "document",
				fieldtype: "Link",
				options: frm.doc.document_type,
				label: __(frm.doc.document_type),
				reqd: 1,
				onchange: () => show_preview(frm, dialog),
			},
			{ fieldname: "preview", fieldtype: "Small Text", label: __("The message"), read_only: 1 },
			{
				fieldname: "number",
				fieldtype: "Data",
				label: __("Send it to your own number"),
				description: __("Nothing goes to the customer."),
				reqd: 1,
			},
		],
		primary_action_label: __("Send the test"),
		primary_action({ document, number }) {
			frm.call({ doc: frm.doc, method: "send_test", args: { document, number }, freeze: true }).then(
				({ message: status }) => {
					if (["Failed", "Uncertain", "Waiting"].includes(status)) return;
					dialog.hide();
					frappe.show_alert({ message: __("Sent. Look at your WhatsApp."), indicator: "green" });
				}
			);
		},
	});
	dialog.show();
}

function show_preview(frm, dialog) {
	const document = dialog.get_value("document");
	if (!document) return;
	frm.call({ doc: frm.doc, method: "preview", args: { document } }).then(({ message }) =>
		dialog.set_value("preview", message)
	);
}
