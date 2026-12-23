"""The queue: sends each ArabyBot Message once, tries again after a failure that can pass, reads how it ended."""

import frappe
from frappe.utils import add_to_date, now_datetime

from arabybot.api import ACCOUNT, LATER, UNCERTAIN, ArabyBotError, Client

# Minutes to wait before each new try. A notice that is hours late is worse than none.
RETRY_AFTER = (1, 5, 15, 45, 120)

STATUSES = {
	"accepted": "Accepted",
	"queued": "Accepted",
	"sending": "Accepted",
	"sent": "Sent",
	"delivered": "Delivered",
	"read": "Read",
	"failed": "Failed",
}


def queue(name: str):
	frappe.enqueue("arabybot.sending.deliver", queue="short", message=name, enqueue_after_commit=True)


def deliver(message: str):
	doc = frappe.get_doc("ArabyBot Message", message, for_update=True)
	if doc.status not in ("Queued", "Waiting"):
		return  # another worker was faster

	template = frappe.get_cached_doc("ArabyBot Template", doc.template)
	values = doc.get_values()
	doc.attempts += 1
	doc.next_try = None
	try:
		answer = Client.from_settings().send(
			to=doc.phone,
			template=template.template_name,
			language=template.language,
			reference=doc.reference,
			**values,
		)
	except ArabyBotError as error:
		record_error(doc, error)
	else:
		doc.message_id = str(answer.get("id") or "")
		doc.status = STATUSES.get(answer.get("status"), "Accepted")
		doc.error = None
		doc.sent_at = now_datetime()
	doc.save(ignore_permissions=True)


def record_error(doc, error: ArabyBotError):
	doc.error = f"{error} [{error.code}]"
	if error.kind == LATER and doc.attempts <= len(RETRY_AFTER):
		doc.status = "Waiting"
		doc.next_try = add_to_date(now_datetime(), minutes=RETRY_AFTER[doc.attempts - 1])
	elif error.kind == UNCERTAIN:
		doc.status = "Uncertain"
	else:
		doc.status = "Failed"
	if error.kind == ACCOUNT:
		frappe.db.set_single_value("ArabyBot Settings", "last_error", doc.error, update_modified=False)


def send_waiting():
	"""Every five minutes: the messages whose time has come, and any that a stopped worker left behind."""
	now = now_datetime()
	due = frappe.get_all(
		"ArabyBot Message", {"status": "Waiting", "next_try": ("<=", now)}, pluck="name", limit=200
	)
	left_behind = frappe.get_all(
		"ArabyBot Message",
		{
			"status": "Queued",
			"creation": ("between", [add_to_date(now, hours=-6), add_to_date(now, minutes=-10)]),
		},
		pluck="name",
		limit=200,
	)
	for name in due + left_behind:
		queue(name)


def refresh_statuses():
	"""Hourly: whether the messages of the last two days reached the phone."""
	names = frappe.get_all(
		"ArabyBot Message",
		{
			"status": ("in", ("Accepted", "Sent")),
			"message_id": ("is", "set"),
			"sent_at": (">", add_to_date(now_datetime(), days=-2)),
		},
		pluck="name",
		order_by="modified asc",
		limit=200,
	)
	client = Client.from_settings()
	for name in names:
		try:
			refresh_status(name, client)
		except ArabyBotError as error:
			if error.kind in (LATER, ACCOUNT):
				return  # the next hour asks again


def refresh_status(name: str, client: Client | None = None) -> str:
	doc = frappe.get_doc("ArabyBot Message", name)
	answer = (client or Client.from_settings()).message(doc.message_id)
	doc.status = STATUSES.get(answer.get("status"), doc.status)
	if doc.status == "Failed":
		reason = answer.get("error") or {}
		doc.error = reason.get("meta_message") or reason.get("message") or doc.error
	doc.save(ignore_permissions=True)
	return doc.status
