from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate
from frappe.www.printview import validate_print_permission

from arabybot import rules, sending, text
from arabybot.arabybot.doctype.arabybot_rule.arabybot_rule import field_choices
from arabybot.arabybot.doctype.arabybot_settings.arabybot_settings import refresh_templates
from arabybot.permission import has_app_permission
from arabybot.tests.stand_in import KEY, StandIn

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:
	from frappe.tests.utils import FrappeTestCase as TestCase

INVOICE = "ArabyBot Test Invoice"
ARABIC = "invoice_ready (ar)"
WITH_PDF = "invoice_pdf (en)"
OMAR = "201001234567"


def make_invoice_doctype():
	if frappe.db.exists("DocType", INVOICE):
		return
	fields = [
		("customer_name", "Data", None),
		("mobile", "Data", "Phone"),
		("contact", "Link", "Contact"),
		("party_type", "Link", "DocType"),
		("party", "Dynamic Link", "party_type"),
		("grand_total", "Currency", None),
		("due_date", "Date", None),
		("status", "Select", "Unpaid\nPaid"),
		("pin", "Password", None),
	]
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": INVOICE,
			"module": "Custom",
			"custom": 1,
			"is_submittable": 1,
			"autoname": "INV-.####",
			"fields": [
				{
					"fieldname": name,
					"fieldtype": kind,
					"options": options,
					"label": name.replace("_", " ").title(),
					"allow_on_submit": 1,
				}
				for name, kind, options in fields
			],
			"permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "submit": 1}],
		}
	).insert()


class TestMessages(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_invoice_doctype()
		if not frappe.db.exists("Country", "Egypt"):
			frappe.get_doc({"doctype": "Country", "country_name": "Egypt", "code": "eg"}).insert()

	def setUp(self):
		frappe.set_user("Administrator")
		self.api = StandIn()
		self.addCleanup(self.api.stop)
		self.old_base = frappe.conf.get("arabybot_api_base")
		frappe.conf.arabybot_api_base = self.api.address
		self.addCleanup(lambda: frappe.conf.update({"arabybot_api_base": self.old_base}))
		for doctype in ("ArabyBot Message", "ArabyBot Rule", "ArabyBot Template", INVOICE):
			frappe.db.delete(doctype)
		self.settings = frappe.get_doc("ArabyBot Settings")
		self.settings.update(
			{"enabled": 1, "api_key": KEY, "default_country": "Egypt", "reminder_hour": 10, "last_reminders": None}
		)
		self.settings.save()
		self.settings.connect()

	def tearDown(self):
		rules.forget_rules()
		super().tearDown()

	@contextmanager
	def queue(self):
		"""Collects the background jobs and runs them at the end, like a worker after the commit."""
		jobs = []

		def enqueue(method, queue=None, enqueue_after_commit=None, **arguments):
			if not method.startswith("arabybot."):
				return  # Frappe's own jobs
			self.assertTrue(enqueue_after_commit)
			jobs.append((method, arguments))

		with patch("frappe.enqueue", enqueue):
			yield jobs
			while jobs:
				method, arguments = jobs.pop(0)
				frappe.get_attr(method)(**arguments)

	def rule(self, **more):
		template = more.pop("template", ARABIC)
		values = more.pop("values", ["{customer_name}", "{name}", "{grand_total}"])
		parts = frappe.get_doc("ArabyBot Template", template).get_parts()
		return frappe.get_doc(
			{
				"doctype": "ArabyBot Rule",
				"title": more.pop("title", "Invoice"),
				"document_type": INVOICE,
				"event": "Submit",
				"phone_field": "mobile",
				"template": template,
				"template_values": [
					{**part, "value": value} for part, value in zip(parts, values, strict=True)
				],
				**more,
			}
		).insert()

	def invoice(self, submit=True, **more):
		doc = frappe.get_doc(
			{
				"doctype": INVOICE,
				"customer_name": "عمر",
				"mobile": "01001234567",
				"grand_total": 1500,
				"due_date": nowdate(),
				"status": "Unpaid",
				**more,
			}
		).insert()
		if submit:
			doc.submit()
		return doc

	def only_message(self):
		names = frappe.get_all("ArabyBot Message", pluck="name")
		self.assertEqual(len(names), 1)
		return frappe.get_doc("ArabyBot Message", names[0])

	# The connection

	def test_connect_reads_the_numbers_and_the_templates(self):
		self.settings.reload()
		self.assertEqual(self.settings.connected_as, "ERP")
		self.assertIn("+201001112223 Nile Store", self.settings.numbers)
		self.assertEqual(frappe.db.count("ArabyBot Template"), 3)
		parts = frappe.get_doc("ArabyBot Template", WITH_PDF).get_parts()
		self.assertEqual(
			[(part["part"], part["variable"]) for part in parts],
			[("Body", "number"), ("Body", "due"), ("Header", "header"), ("Button", "1")],
		)

	def test_a_wrong_key_is_said_in_words(self):
		self.settings.api_key = "abk_wrong"
		self.settings.save()
		with self.assertRaisesRegex(frappe.ValidationError, "The key is wrong"):
			self.settings.connect()

	def test_a_template_that_is_gone_is_marked(self):
		self.api.templates.pop(0)
		refresh_templates()
		self.assertEqual(frappe.db.get_value("ArabyBot Template", ARABIC, "status"), "DELETED")

	# From a document to a message

	def test_submitting_sends_the_template(self):
		self.rule()
		with self.queue():
			invoice = self.invoice()
			self.assertEqual(self.api.sent, [])  # nothing leaves before the invoice is saved
		(sent,) = self.api.sent
		self.assertEqual(sent["to"], OMAR)
		self.assertEqual((sent["template"], sent["language"]), ("invoice_ready", "ar"))
		self.assertEqual(sent["variables"][:2], ["عمر", invoice.name])
		self.assertIn("1,500", sent["variables"][2])
		message = self.only_message()
		self.assertEqual((message.status, message.message_id, message.attempts), ("Accepted", "1", 1))
		self.assertEqual((message.reference_doctype, message.reference_name), (INVOICE, invoice.name))
		self.assertEqual(message.rule, "Invoice")

	def test_a_draft_sends_nothing(self):
		self.rule()
		with self.queue():
			self.invoice(submit=False)
		self.assertEqual(self.api.sent, [])

	def test_other_events(self):
		self.rule(title="New", event="New")
		self.rule(title="Cancelled", event="Cancel")
		with self.queue():
			invoice = self.invoice()
		self.assertEqual(len(self.api.sent), 1)
		with self.queue():
			invoice.cancel()
		self.assertEqual(len(self.api.sent), 2)

	def test_a_paid_invoice(self):
		"""ERPNext marks an invoice as paid with db_set, not with save."""
		self.rule(
			event="Value Change",
			value_field="status",
			conditions=[{"field": "status", "operator": "=", "value": "Paid"}],
		)
		with self.queue():
			invoice = self.invoice()
		self.assertEqual(self.api.sent, [])
		with self.queue():
			frappe.get_doc(INVOICE, invoice.name).db_set("status", "Paid")
		self.assertEqual(len(self.api.sent), 1)
		with self.queue():
			frappe.get_doc(INVOICE, invoice.name).db_set("customer_name", "Omar")
			frappe.get_doc(INVOICE, invoice.name).save()
		self.assertEqual(len(self.api.sent), 1)

	def test_conditions(self):
		invoice = self.invoice()
		for field, operator, value, wanted in (
			("grand_total", ">", "1000", True),
			("grand_total", "<=", "1000", False),
			("grand_total", "=", "1500", True),
			("status", "=", "Unpaid", True),
			("status", "!=", "Unpaid", False),
			("due_date", "=", "today", True),
			("due_date", "<", "today", False),
			("due_date", ">=", add_days(nowdate(), -3), True),
			("customer_name", "contains", "عم", True),
			("customer_name", "is set", "", True),
			("contact", "is set", "", False),
			("contact", "is not set", "", True),
		):
			with self.subTest(field=field, operator=operator, value=value):
				row = frappe._dict(field=field, operator=operator, value=value)
				self.assertIs(bool(rules.condition_holds(row, invoice)), wanted)

	def test_the_number_can_come_from_a_linked_document(self):
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Sara",
				"phone_nos": [{"phone": "+20-1112223334", "is_primary_mobile_no": 1}],
			}
		).insert()
		self.rule(phone_field="mobile", second_phone_field="contact.mobile_no", title="Linked")
		self.rule(phone_field="party.mobile_no", title="Dynamic", event="Cancel")
		with self.queue():
			invoice = self.invoice(mobile="", contact=contact.name, party_type="Contact", party=contact.name)
		self.assertEqual(self.api.sent[0]["to"], "201112223334")
		with self.queue():
			invoice.cancel()
		self.assertEqual(self.api.sent[1]["to"], "201112223334")

	def test_no_number_is_written_down_and_not_sent(self):
		self.rule()
		with self.queue():
			self.invoice(mobile="no phone")
		self.assertEqual(self.api.sent, [])
		message = self.only_message()
		self.assertEqual(message.status, "Not Sent")
		self.assertIn("no phone number", message.error)

	def test_the_store_keeper_gets_it_too(self):
		self.rule(fixed_numbers="+201112223334\n01001234567")
		with self.queue():
			self.invoice()
		self.assertEqual([sent["to"] for sent in self.api.sent], [OMAR, "201112223334"])

	def test_once_for_each_document(self):
		rule = self.rule()
		with self.queue():
			invoice = self.invoice()
			rules.run(rule.name, invoice)
		self.assertEqual(len(self.api.sent), 1)

	def test_a_broken_rule_does_not_stop_the_invoice(self):
		rule = self.rule()
		frappe.db.set_value("ArabyBot Rule", rule.name, "template", "gone (ar)")
		with self.queue():
			invoice = self.invoice()
		self.assertEqual(invoice.docstatus, 1)
		self.assertEqual(self.api.sent, [])
		self.assertTrue(frappe.db.exists("Error Log", {"method": ("like", "ArabyBot rule Invoice%")}))

	def test_nothing_is_sent_when_it_is_off_or_during_an_import(self):
		self.rule()
		frappe.flags.in_import = True
		try:
			with self.queue():
				self.invoice()
		finally:
			frappe.flags.in_import = False
		self.settings.reload()
		self.settings.enabled = 0
		self.settings.save()
		with self.queue():
			self.invoice()
		self.assertEqual(self.api.sent, [])

	def test_the_pdf_link_opens_without_signing_in(self):
		self.rule(
			template=WITH_PDF, values=["{name}", "{ due_date }", "{pdf_link}", "{name}"], title="With the PDF"
		)
		with self.queue():
			invoice = self.invoice()
		(sent,) = self.api.sent
		self.assertEqual(sent["variables"]["number"], invoice.name)
		self.assertEqual(set(sent["variables"]), {"number", "due"})
		self.assertEqual(sent["buttons"], [invoice.name])
		link = parse_qs(urlsplit(sent["header"]).query)
		self.assertEqual((link["doctype"], link["name"]), ([INVOICE], [invoice.name]))

		frappe.set_user("Guest")
		try:
			frappe.form_dict.key = link["key"][0]
			validate_print_permission(frappe.get_doc(INVOICE, invoice.name))
			frappe.form_dict.key = "wrong"
			with self.assertRaises(frappe.PermissionError):
				validate_print_permission(frappe.get_doc(INVOICE, invoice.name))
		finally:
			frappe.form_dict.pop("key", None)
			frappe.set_user("Administrator")

	def test_values_are_plain_text_on_one_line(self):
		invoice = self.invoice(customer_name="<b>Omar</b>\n  Ali {{ frappe.session.user }}")
		self.assertEqual(text.fill("{customer_name}", invoice), "Omar Ali {{ frappe.session.user }}")
		self.assertEqual(text.fill("{contact}", invoice), "-")
		self.assertEqual(text.fill("{contact.mobile_no}", invoice), "-")

	# Saving a rule

	def test_what_a_rule_refuses(self):
		for more, said in (
			({"values": ["{customer_name}", "{name}", ""]}, "Write a value for"),
			({"values": ["{customer_name}", "{name}", "{total_amount}"]}, "has no field total_amount"),
			({"values": ["{customer_name}", "{name}", "{pin}"]}, "has no field pin"),
			({"phone_field": "contact.nothing"}, "has no field contact.nothing"),
			({"phone_field": ""}, "Choose the phone field"),
			({"conditions": [{"field": "colour", "operator": "=", "value": "red"}]}, "has no field colour"),
			({"event": "Days After", "date_field": "status"}, "Choose the date"),
			({"document_type": "ToDo", "phone_field": "", "fixed_numbers": OMAR}, "is never submitted"),
			({"document_type": "ArabyBot Message", "event": "New"}, "cannot be used here"),
		):
			with self.subTest(said=said), self.assertRaisesRegex(frappe.ValidationError, said):
				self.rule(title=frappe.generate_hash(length=8), **more)

	def test_the_choices_of_a_document(self):
		choices = field_choices(INVOICE)
		phones = [choice["value"] for choice in choices["phones"]]
		self.assertEqual(phones[0], "mobile")
		self.assertIn("contact.mobile_no", phones)
		self.assertIn("party.mobile_no", phones)
		self.assertIn("due_date", [choice["value"] for choice in choices["dates"]])
		self.assertNotIn("pin", [choice["value"] for choice in choices["fields"]])
		self.assertEqual(choices["submittable"], 1)

	def test_the_preview_and_the_test_message(self):
		rule = self.rule()
		invoice = self.invoice(submit=False)
		self.assertTrue(rule.preview(invoice.name).startswith(f"مرحبًا عمر، فاتورتك {invoice.name}"))
		self.assertEqual(rule.send_test(invoice.name, "+201112223334"), "Accepted")
		self.assertEqual(self.api.sent[0]["to"], "201112223334")
		self.assertEqual(self.only_message().is_test, 1)
		with self.queue():
			invoice.submit()  # a test does not count as the customer's message
		self.assertEqual(self.api.sent[1]["to"], OMAR)

	# The queue

	def send_with(self, *answers):
		self.rule()
		self.api.refuse_with = list(answers)
		with self.queue():
			self.invoice()
		return self.only_message()

	def test_a_failure_that_passes_is_tried_again(self):
		message = self.send_with((503, b"busy"))
		self.assertEqual((message.status, message.attempts), ("Waiting", 1))
		with self.queue() as jobs:
			sending.send_waiting()
			self.assertEqual(jobs, [])  # its minute has not come
		message.db_set("next_try", add_to_date(now_datetime(), minutes=-1))
		with self.queue():
			sending.send_waiting()
		message.reload()
		self.assertEqual((message.status, message.attempts, message.error), ("Accepted", 2, None))
		self.assertEqual(self.api.sent[0]["reference"], message.reference)

	def test_it_gives_up_in_the_end(self):
		message = self.send_with((503, {}))
		for _try in range(len(sending.RETRY_AFTER)):
			self.api.refuse_with = [(503, {})]
			sending.deliver(message.name)
		message.reload()
		self.assertEqual((message.status, message.attempts), ("Failed", len(sending.RETRY_AFTER) + 1))

	def test_a_message_that_may_have_arrived_is_not_repeated(self):
		message = self.send_with((202, {"success": False, "message_en": "It may have arrived."}))
		self.assertEqual(message.status, "Uncertain")
		sending.deliver(message.name)
		self.assertEqual(self.api.sent, [])
		self.assertEqual(message.send_again(), "Accepted")

	def test_a_refusal_says_why(self):
		message = self.send_with((409, {"success": False, "error_code": "OPTED_OUT", "message_en": "Opted out."}))
		self.assertEqual((message.status, message.error), ("Failed", "Opted out. [OPTED_OUT]"))

	def test_an_account_that_ended_shows_in_the_settings(self):
		self.send_with((402, {"success": False, "error_code": "SUBSCRIPTION_EXPIRED", "message_en": "It ended."}))
		self.assertIn("It ended.", frappe.db.get_single_value("ArabyBot Settings", "last_error"))

	def test_no_connection(self):
		frappe.conf.arabybot_api_base = "http://127.0.0.1:9"
		message = self.send_with()
		self.assertEqual(message.status, "Waiting")

	def test_a_message_left_behind_is_sent(self):
		self.rule()
		with patch("frappe.enqueue"):
			self.invoice()
		message = self.only_message()
		frappe.db.set_value(
			"ArabyBot Message", message.name, "creation", add_to_date(now_datetime(), minutes=-30)
		)
		with self.queue():
			sending.send_waiting()
		self.assertEqual(len(self.api.sent), 1)

	def test_how_it_ended(self):
		message = self.send_with()
		self.api.statuses[1] = {"status": "delivered"}
		sending.refresh_statuses()
		message.reload()
		self.assertEqual(message.status, "Delivered")

		message.db_set("status", "Sent")
		self.api.statuses[1] = {"status": "failed", "error": {"meta_code": "131026", "meta_message": "Not on WhatsApp"}}
		sending.refresh_statuses()
		message.reload()
		self.assertEqual((message.status, message.error), ("Failed", "Not on WhatsApp"))

	# Reminders

	def test_reminders(self):
		self.rule(title="Before", event="Days Before", days=3, date_field="due_date")
		self.rule(title="After", event="Days After", days=7, date_field="due_date")
		with self.queue():
			soon = self.invoice(due_date=add_days(nowdate(), 3))
			late = self.invoice(due_date=add_days(nowdate(), -7))
			self.invoice(due_date=add_days(nowdate(), -6))
			self.invoice(due_date=add_days(nowdate(), 3), submit=False)
			self.invoice(due_date=add_days(nowdate(), 3)).cancel()

		early = now_datetime().replace(hour=9)
		with self.queue(), patch("arabybot.rules.now_datetime", return_value=early):
			rules.send_reminders()
		self.assertEqual(self.api.sent, [])

		on_time = now_datetime().replace(hour=10)
		for _hour in range(2):
			with self.queue(), patch("arabybot.rules.now_datetime", return_value=on_time):
				rules.send_reminders()
		self.assertEqual({sent["variables"][1] for sent in self.api.sent}, {soon.name, late.name})
		self.assertEqual(len(self.api.sent), 2)

	# Who may do what

	def test_only_a_system_manager(self):
		rule, invoice = self.rule(), self.invoice()
		self.assertTrue(has_app_permission())
		frappe.set_user("Guest")
		try:
			self.assertFalse(has_app_permission())
			with self.assertRaises(frappe.PermissionError):
				field_choices(INVOICE)
			with self.assertRaises(frappe.PermissionError):
				rule.send_test(invoice.name, OMAR)
			with self.assertRaises(frappe.PermissionError):
				rule.preview(invoice.name)
			with self.assertRaises(frappe.PermissionError):
				self.settings.connect()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(self.api.sent, [])

	def test_the_log_forgets(self):
		message = self.send_with()
		frappe.db.set_value("ArabyBot Message", message.name, "creation", add_days(nowdate(), -91))
		message.clear_old_logs(90)
		self.assertFalse(frappe.db.exists("ArabyBot Message", message.name))
