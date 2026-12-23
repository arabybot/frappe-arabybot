"""A real company in ERPNext: an invoice, its reminder and its payment. Skipped where ERPNext is not installed."""

import unittest
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime, nowdate

from arabybot import rules
from arabybot.arabybot.doctype.arabybot_rule.arabybot_rule import field_choices
from arabybot.tests.base import OMAR, MessageTestCase

CUSTOMER = "شركة النيل"
ITEM = "Consulting hour"


def make_company():
	if not frappe.db.a_row_exists("Company"):
		from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

		year = nowdate()[:4]
		setup_complete(
			{
				"currency": "EGP",
				"full_name": "Test User",
				"company_name": "Nile Store",
				"company_abbr": "NS",
				"timezone": "Africa/Cairo",
				"country": "Egypt",
				"industry": "Retail",
				"fy_start_date": f"{year}-01-01",
				"fy_end_date": f"{year}-12-31",
				"language": "English",
				"company_tagline": "Testing",
				"email": "owner@example.com",
				"password": "test",
				"chart_of_accounts": "Standard",
			}
		)
	company = frappe.get_all("Company", pluck="name")[0]
	if not frappe.db.exists("Customer", {"customer_name": CUSTOMER}):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": CUSTOMER,
				"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
				"territory": frappe.db.get_value("Territory", {"is_group": 0}),
				"mobile_no": "01001234567",
			}
		).insert()
	if not frappe.db.exists("Item", ITEM):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": ITEM,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert()
	return company


class TestERPNext(MessageTestCase):
	@classmethod
	def setUpClass(cls):
		if "erpnext" not in frappe.get_installed_apps():
			raise unittest.SkipTest("ERPNext is not installed")
		super().setUpClass()
		cls.company = make_company()
		cls.customer = frappe.db.get_value("Customer", {"customer_name": CUSTOMER})

	def sales_invoice(self, **more):
		invoice = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": self.company,
				"customer": self.customer,
				"due_date": add_days(nowdate(), 3),
				"items": [{"item_code": ITEM, "qty": 3, "rate": 500}],
				**more,
			}
		)
		invoice.set_missing_values()
		invoice.insert()
		invoice.submit()
		return invoice

	def pay(self, invoice):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		payment = get_payment_entry("Sales Invoice", invoice.name)
		payment.update({"reference_no": "TEST-1", "reference_date": nowdate()})
		payment.insert()
		payment.submit()
		return payment

	def test_the_customers_number_in_real_documents(self):
		for doctype in ("Sales Invoice", "Sales Order", "Delivery Note", "Quotation"):
			phones = [choice["value"] for choice in field_choices(doctype)["phones"]]
			self.assertIn("contact_mobile", phones, doctype)
		self.assertIn("customer.mobile_no", [c["value"] for c in field_choices("Sales Invoice")["phones"]])
		self.assertIn("party.mobile_no", [c["value"] for c in field_choices("Payment Entry")["phones"]])

	def test_an_invoice_and_its_payment(self):
		self.rule(
			title="Invoice",
			document_type="Sales Invoice",
			phone_field="contact_mobile",
			second_phone_field="customer.mobile_no",
			conditions=[{"field": "is_return", "operator": "=", "value": "0"}],
		)
		self.rule(
			title="Paid",
			document_type="Sales Invoice",
			event="Value Change",
			value_field="status",
			phone_field="customer.mobile_no",
			conditions=[{"field": "status", "operator": "=", "value": "Paid"}],
		)
		self.rule(
			title="Payment",
			document_type="Payment Entry",
			phone_field="party.mobile_no",
			conditions=[{"field": "payment_type", "operator": "=", "value": "Receive"}],
			values=["{party_name}", "{name}", "{paid_amount}"],
		)
		with self.queue():
			invoice = self.sales_invoice()
		(sent,) = self.api.sent
		self.assertEqual(sent["to"], OMAR)
		self.assertEqual(sent["variables"][:2], [CUSTOMER, invoice.name])
		self.assertIn("1,500", sent["variables"][2])

		with self.queue():
			payment = self.pay(invoice)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "status"), "Paid")
		sent = {row["variables"][1]: row for row in self.api.sent[1:]}
		self.assertEqual(set(sent), {payment.name, invoice.name})
		self.assertEqual({row["to"] for row in sent.values()}, {OMAR})

	def test_a_reminder_of_what_is_still_owed(self):
		self.rule(
			document_type="Sales Invoice",
			event="Days Before",
			days=3,
			date_field="due_date",
			phone_field="customer.mobile_no",
			conditions=[{"field": "outstanding_amount", "operator": ">", "value": "0"}],
			values=["{customer_name}", "{name}", "{outstanding_amount}"],
		)
		with self.queue():
			owed, paid = self.sales_invoice(), self.sales_invoice()
			self.pay(paid)
		with self.queue(), patch("arabybot.rules.now_datetime", return_value=self.ten_oclock()):
			rules.send_reminders()
		numbers = [sent["variables"][1] for sent in self.api.sent]
		self.assertIn(owed.name, numbers)
		self.assertNotIn(paid.name, numbers)

	def ten_oclock(self):
		return now_datetime().replace(hour=10)
