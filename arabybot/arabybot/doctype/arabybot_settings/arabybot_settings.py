import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from arabybot import rules
from arabybot.api import ArabyBotError, Client


class ArabyBotSettings(Document):
	def validate(self):
		if not 0 <= cint(self.reminder_hour) <= 23:
			frappe.throw(_("The hour of the daily reminders is from 0 to 23."))

	def on_update(self):
		rules.forget_rules()

	@frappe.whitelist(methods=["POST"])
	def connect(self) -> dict:
		"""Checks the saved key and reads the numbers and the templates it can use."""
		self.check_permission("write")
		try:
			client = Client.from_settings()
			me = client.me()
			count = save_templates(client.templates())
		except ArabyBotError as error:
			frappe.throw(str(error), title=_("ArabyBot said no"))
		numbers = "\n".join(
			f"+{number.get('number')} {number.get('name') or ''}".strip()
			for number in me.get("numbers") or []
		)
		self.db_set(
			{
				"connected_as": me.get("key"),
				"numbers": numbers,
				"templates_read_at": now_datetime(),
				"last_error": None,
			}
		)
		return {"key": me.get("key"), "numbers": numbers, "templates": count}


def save_templates(templates: list[dict]) -> int:
	"""Keeps ArabyBot Template the same as the templates of the number at WhatsApp."""
	kept = set()
	for row in templates:
		name = f"{row.get('name')} ({row.get('language')})"
		values = {
			"status": row.get("status"),
			"category": row.get("category"),
			"body": row.get("body"),
			"parts": json.dumps(parts_of(row.get("example") or {}), ensure_ascii=False, indent=1),
		}
		if frappe.db.exists("ArabyBot Template", name):
			doc = frappe.get_doc("ArabyBot Template", name)
		else:
			doc = frappe.new_doc("ArabyBot Template")
			doc.update({"template_name": row.get("name"), "language": row.get("language")})
		doc.update(values)
		doc.save(ignore_permissions=True)
		kept.add(doc.name)

	# One that is gone from WhatsApp stays, so that the rules and the log still open, and is marked.
	for name in frappe.get_all("ArabyBot Template", {"status": ("!=", "DELETED")}, pluck="name"):
		if name not in kept:
			frappe.db.set_value("ArabyBot Template", name, "status", "DELETED")
	return len(kept)


def parts_of(example: dict) -> list[dict]:
	"""The values a template waits for, read from the example request that ArabyBot gives with it."""
	variables = example.get("variables") or []
	names = list(variables) if isinstance(variables, dict) else range(1, len(variables) + 1)
	parts = [{"part": "Body", "variable": str(name)} for name in names]
	if example.get("header"):
		parts.append({"part": "Header", "variable": "header"})
	parts += [
		{"part": "Button", "variable": str(number)}
		for number in range(1, len(example.get("buttons") or []) + 1)
	]
	return parts


def refresh_templates():
	"""Daily: a template can be paused or approved at WhatsApp at any time."""
	settings = frappe.get_cached_doc("ArabyBot Settings")
	if not settings.enabled or not settings.get_password("api_key", raise_exception=False):
		return
	try:
		save_templates(Client.from_settings().templates())
	except ArabyBotError as error:
		frappe.db.set_single_value("ArabyBot Settings", "last_error", str(error), update_modified=False)
	else:
		frappe.db.set_single_value(
			"ArabyBot Settings", "templates_read_at", now_datetime(), update_modified=False
		)
