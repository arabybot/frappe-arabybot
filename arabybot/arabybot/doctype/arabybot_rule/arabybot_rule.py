import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.model.document import Document
from frappe.utils import cint

from arabybot import phone, rules, sending, text

PHONE_OPTIONS = ("Phone", "Mobile")
PHONE_NAMES = ("mobile", "phone", "cell_number", "whatsapp")


class ArabyBotRule(Document):
	def validate(self):
		meta = frappe.get_meta(self.document_type)
		if meta.istable or meta.issingle or self.document_type.startswith("ArabyBot "):
			frappe.throw(_("{0} cannot be used here.").format(_(self.document_type)))
		if self.event in ("Submit", "Cancel") and not meta.is_submittable:
			frappe.throw(_("{0} is never submitted. Choose New or Value Change.").format(_(self.document_type)))
		if not self.phone_field and not phone.every(self.fixed_numbers, default_country()):
			frappe.throw(_("Choose the phone field, or write a number with its country code."))
		self.validate_fields(meta)
		self.validate_values()

	def validate_fields(self, meta):
		used = [row.field for row in self.conditions]
		if self.event == "Value Change":
			used.append(self.value_field)
		if self.event in rules.DAY_EVENTS:
			used.append(self.date_field)
			df = meta.get_field(self.date_field or "")
			if not df or df.fieldtype not in ("Date", "Datetime"):
				frappe.throw(_("Choose the date the reminder is counted from."))
		for field in used:
			if not meta.get_field(field or ""):
				frappe.throw(_("{0} has no field {1}.").format(_(self.document_type), field or "?"))
		for path in filter(None, (self.phone_field, self.second_phone_field)):
			if not text.is_known(self.document_type, path):
				frappe.throw(_("{0} has no field {1}.").format(_(self.document_type), path))

	def validate_values(self):
		template = frappe.get_cached_doc("ArabyBot Template", self.template)
		written = {(row.part, row.variable): row.value for row in self.template_values}
		self.set("template_values", [])
		for part in template.get_parts():
			value = (written.get((part["part"], part["variable"])) or "").strip()
			if not value:
				frappe.throw(_("Write a value for {0} {1}.").format(_(part["part"]), part["variable"]))
			if unknown := text.unknown_fields(self.document_type, value):
				frappe.throw(_("{0} has no field {1}.").format(_(self.document_type), ", ".join(unknown)))
			self.append("template_values", {**part, "value": value})
		if template.status != "APPROVED":
			frappe.msgprint(
				_("This template is {0} at WhatsApp. Messages go out only after it is approved.").format(
					template.status
				),
				indicator="orange",
				alert=True,
			)

	def on_update(self):
		rules.forget_rules()

	def on_trash(self):
		rules.forget_rules()

	@frappe.whitelist()
	def preview(self, document: str) -> str:
		"""The template's text, filled from a document."""
		doc = frappe.get_doc(self.document_type, document)
		doc.check_permission("read")
		template = frappe.get_cached_doc("ArabyBot Template", self.template)
		body = template.body or ""
		for row in self.template_values:
			if row.part == "Body":
				value = text.fill(row.value, doc, template.language, self.print_format)
				body = body.replace("{{" + row.variable + "}}", value)
		return body

	@frappe.whitelist(methods=["POST"])
	def send_test(self, document: str, number: str) -> str:
		"""The real message of a document, sent to a number of your own."""
		self.check_permission("write")
		doc = frappe.get_doc(self.document_type, document)
		doc.check_permission("read")
		to = phone.clean(number, default_country())
		if not to:
			frappe.throw(_("Write the number with its country code."))
		message = rules.new_message(self, doc, to, is_test=True)
		sending.deliver(message.name)
		message.reload()
		if message.status in ("Failed", "Uncertain", "Waiting"):
			frappe.msgprint(message.error, title=_("The message was not sent"), indicator="red")
		return message.status


def default_country() -> str | None:
	return frappe.db.get_single_value("ArabyBot Settings", "default_country")


@frappe.whitelist()
def field_choices(document_type: str) -> dict:
	"""The fields of a document that can be written in a rule."""
	frappe.only_for("System Manager")
	meta = frappe.get_meta(document_type)
	fields = [df for df in meta.fields if df.fieldtype not in (*no_value_fields, "Password")]
	return {
		"fields": [choice(df) for df in fields],
		"dates": [choice(df) for df in fields if df.fieldtype in ("Date", "Datetime")],
		"phones": [choice(df) for df in fields if is_phone(df)] + linked_phones(fields),
		"submittable": cint(meta.is_submittable),
	}


def is_phone(df) -> bool:
	if df.fieldtype == "Phone" or df.options in PHONE_OPTIONS:
		return True
	return df.fieldtype in ("Data", "Small Text") and any(name in df.fieldname for name in PHONE_NAMES)


def linked_phones(fields) -> list[dict]:
	"""customer.mobile_no, supplier.mobile_no, contact_person.mobile_no…"""
	found = []
	for df in fields:
		if df.fieldtype == "Link" and df.options:
			for linked in frappe.get_meta(df.options).fields:
				if is_phone(linked):
					found.append(choice(linked, df))
		elif df.fieldtype == "Dynamic Link":
			found.append({"value": f"{df.fieldname}.mobile_no", "label": f"{_(df.label)}: {_('Mobile No')}"})
	return found


def choice(df, link=None) -> dict:
	label = _(df.label or df.fieldname)
	if link:
		return {"value": f"{link.fieldname}.{df.fieldname}", "label": f"{_(link.label)}: {label}"}
	return {"value": df.fieldname, "label": f"{label} ({df.fieldname})"}
