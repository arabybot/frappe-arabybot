import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now

from arabybot import sending
from arabybot.api import ArabyBotError


class ArabyBotMessage(Document):
	def set_values(self, values: dict[tuple[str, str], str]):
		self.values_json = json.dumps(
			[
				{"part": part, "variable": variable, "value": value}
				for (part, variable), value in values.items()
			],
			ensure_ascii=False,
			indent=1,
		)

	def get_values(self) -> dict:
		"""The values the way the API takes them: a list by order, or by name when the variables have names."""
		rows = json.loads(self.values_json or "[]")
		body = {row["variable"]: row["value"] for row in rows if row["part"] == "Body"}
		return {
			"variables": list(body.values()) if all(name.isdigit() for name in body) else body,
			"header": next((row["value"] for row in rows if row["part"] == "Header"), None),
			"buttons": [row["value"] for row in rows if row["part"] == "Button"],
		}

	@frappe.whitelist(methods=["POST"])
	def send_again(self) -> str:
		"""A new message with the same text, for one that failed or may not have arrived."""
		frappe.only_for("System Manager")
		if self.status not in ("Failed", "Uncertain"):
			frappe.throw(_("Only a message that failed can be sent again."))
		self.reference = f"frappe-{frappe.generate_hash(length=24)}"
		self.status = "Queued"
		self.attempts = 0
		self.error = None
		self.save(ignore_permissions=True)
		sending.deliver(self.name)
		self.reload()
		return self.status

	@frappe.whitelist(methods=["POST"])
	def refresh_status(self) -> str:
		frappe.only_for("System Manager")
		try:
			return sending.refresh_status(self.name)
		except ArabyBotError as error:
			frappe.throw(str(error))

	@staticmethod
	def clear_old_logs(days: int = 90):
		table = frappe.qb.DocType("ArabyBot Message")
		frappe.db.delete(table, filters=(table.creation < (Now() - Interval(days=days))))
