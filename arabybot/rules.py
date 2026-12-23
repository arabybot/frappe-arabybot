"""Turns what happens to documents into WhatsApp messages, by the rules saved in ArabyBot Rule."""

import frappe
from frappe.utils import add_days, cint, flt, getdate, now_datetime, nowdate
from frappe.utils.data import compare

from arabybot import phone, sending, text

EVENTS = {
	"after_insert": "New",
	"on_submit": "Submit",
	"on_cancel": "Cancel",
	"on_change": "Value Change",
}
DAY_EVENTS = ("Days Before", "Days After")
CACHE_KEY = "arabybot_rules"

EMPTY = ("is set", "is not set")
OPERATORS = ("=", "!=", ">", ">=", "<", "<=")


def on_event(doc, method: str | None = None):
	"""Called for every document of the site, so it leaves at once when no rule is about this one."""
	if (
		frappe.flags.in_install
		or frappe.flags.in_migrate
		or frappe.flags.in_patch
		or frappe.flags.in_uninstall
	):
		return
	if frappe.flags.in_import:
		return  # importing last year's invoices must not message last year's customers

	for name in rules_by_event().get(f"{doc.doctype}:{EVENTS.get(method)}", ()):
		run(name, doc)


def rules_by_event() -> dict[str, list[str]]:
	return frappe.cache.get_value(CACHE_KEY, _read_rules)


def _read_rules() -> dict[str, list[str]]:
	if not cint(frappe.db.get_single_value("ArabyBot Settings", "enabled")):
		return {}
	found = {}
	for rule in frappe.get_all("ArabyBot Rule", {"enabled": 1}, ["name", "document_type", "event"]):
		found.setdefault(f"{rule.document_type}:{rule.event}", []).append(rule.name)
	return found


def forget_rules():
	frappe.cache.delete_value(CACHE_KEY)
	# Another request may have read the old rules again before this one was committed.
	frappe.db.after_commit.add(lambda: frappe.cache.delete_value(CACHE_KEY))


def run(rule_name: str, doc) -> list[str]:
	"""A rule that fails is logged. It never stops the invoice or the order itself from being saved."""
	frappe.db.savepoint("arabybot_rule")
	try:
		rule = frappe.get_cached_doc("ArabyBot Rule", rule_name)
		if not fits(rule, doc):
			return []
		return create_messages(rule, doc)
	except Exception:
		frappe.db.rollback(save_point="arabybot_rule")
		frappe.log_error(title=f"ArabyBot rule {rule_name}: {doc.doctype} {doc.name}")
		return []


def fits(rule, doc) -> bool:
	if rule.event == "Value Change":
		before = doc.get_doc_before_save()
		if not before or before.get(rule.value_field) == doc.get(rule.value_field):
			return False
	return all(condition_holds(row, doc) for row in rule.conditions)


def condition_holds(row, doc) -> bool:
	actual, wanted = doc.get(row.field), (row.value or "").strip()
	if row.operator in EMPTY:
		return bool(actual) == (row.operator == "is set")
	if row.operator == "contains":
		return wanted.casefold() in str(actual or "").casefold()

	df = doc.meta.get_field(row.field)
	if df and df.fieldtype in ("Date", "Datetime") and wanted.casefold() == "today":
		wanted = nowdate()
	if df and df.fieldtype in ("Currency", "Float", "Percent", "Int", "Check"):
		return compare(flt(actual), row.operator, flt(wanted))
	if df and df.fieldtype in ("Date", "Datetime"):
		return bool(actual) and compare(getdate(actual), row.operator, getdate(wanted))
	return compare(str(actual or ""), row.operator, wanted)


def create_messages(rule, doc) -> list[str]:
	settings = frappe.get_cached_doc("ArabyBot Settings")
	numbers = phone.every(rule.fixed_numbers, settings.default_country)
	if rule.phone_field:
		found = ""
		for field in (rule.phone_field, rule.second_phone_field):
			found = found or phone.first(field and text.value_of(doc, field), settings.default_country)
		if found:
			numbers = [found, *(number for number in numbers if number != found)]
		elif not numbers:
			return [note_no_number(rule, doc)]

	names = []
	for number in numbers:
		if rule.send_once and already_sent(rule, doc, number):
			continue
		message = new_message(rule, doc, number)
		sending.queue(message.name)
		names.append(message.name)
	return names


def already_sent(rule, doc, number: str) -> bool:
	return bool(
		frappe.db.exists(
			"ArabyBot Message",
			{
				"rule": rule.name,
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"phone": number,
				"is_test": 0,
				"status": ("not in", ("Failed", "Not Sent")),
			},
		)
	)


def new_message(rule, doc, number: str, is_test: bool = False, **more):
	template = frappe.get_cached_doc("ArabyBot Template", rule.template)
	message = frappe.new_doc("ArabyBot Message")
	message.update(
		{
			"status": "Queued",
			"phone": number,
			"rule": rule.name,
			"template": template.name,
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"is_test": cint(is_test),
			"reference": f"frappe-{frappe.generate_hash(length=24)}",
			**more,
		}
	)
	message.set_values(
		{
			(row.part, row.variable): text.fill(row.value, doc, template.language, rule.print_format)
			for row in rule.template_values
		}
	)
	message.insert(ignore_permissions=True)
	return message


def note_no_number(rule, doc) -> str:
	return new_message(
		rule, doc, "", status="Not Sent", error=frappe._("The document has no phone number that can be used.")
	).name


def send_reminders():
	"""Hourly. The reminders of the day go out once, at the hour chosen in the settings."""
	settings = frappe.get_cached_doc("ArabyBot Settings")
	now = now_datetime()
	if not settings.enabled or now.hour < cint(settings.reminder_hour):
		return
	if settings.last_reminders and getdate(settings.last_reminders) >= now.date():
		return
	frappe.db.set_single_value("ArabyBot Settings", "last_reminders", now.date(), update_modified=False)
	for name in frappe.get_all("ArabyBot Rule", {"enabled": 1, "event": ("in", DAY_EVENTS)}, pluck="name"):
		frappe.enqueue(
			"arabybot.rules.send_reminders_of", queue="long", rule_name=name, enqueue_after_commit=True
		)


def send_reminders_of(rule_name: str, day: str | None = None) -> int:
	rule = frappe.get_cached_doc("ArabyBot Rule", rule_name)
	day = getdate(day)
	days = cint(rule.days)
	date = add_days(day, days if rule.event == "Days Before" else -days)

	filters = [[rule.date_field, "between", [date, date]]]
	if frappe.get_meta(rule.document_type).is_submittable:
		filters.append(["docstatus", "=", 1])  # no reminder for a draft or a cancelled invoice

	sent = 0
	for name in frappe.get_all(rule.document_type, filters=filters, pluck="name", limit_page_length=0):
		sent += len(run(rule_name, frappe.get_doc(rule.document_type, name)))
	return sent
