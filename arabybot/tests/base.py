"""What the tests share: the stand-in for ArabyBot, a small document of our own, and a queue that runs at once."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.utils import nowdate

from arabybot import rules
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


class MessageTestCase(TestCase):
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
		for doctype in (
			"ArabyBot Message",
			"ArabyBot Rule",
			"ArabyBot Rule Condition",
			"ArabyBot Rule Value",
			"ArabyBot Template",
			INVOICE,
		):
			frappe.db.delete(doctype)
		frappe.clear_cache()  # the rules of the test before have the same names
		self.settings = frappe.get_doc("ArabyBot Settings")
		self.settings.update(
			{
				"enabled": 1,
				"api_key": KEY,
				"default_country": "Egypt",
				"reminder_hour": 10,
				"last_reminders": None,
			}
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

	def send_with(self, *answers):
		self.rule()
		self.api.refuse_with = list(answers)
		with self.queue():
			self.invoice()
		return self.only_message()
