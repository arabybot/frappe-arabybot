"""Fills "Invoice {name} for {grand_total}" from a document. No code runs: only the fields' own values."""

import re
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import get_url, strip_html_tags
from frappe.utils.formatters import format_value

PLACEHOLDER = re.compile(r"\{\s*(\w+(?:\.\w+)?)\s*\}")
PDF_LINK = "pdf_link"
STANDARD_FIELDS = ("name", "owner", "creation", "modified")
LONGEST = 1000

# Written the way the site shows them, for example 1,500.00 and 23-12-2026.
FORMATTED = ("Currency", "Float", "Percent", "Int", "Date", "Datetime", "Time", "Duration")


def field_of(document_type: str, path: str, doc=None):
	"""(the doctype holding the field, its docfield) for "customer_name" or "customer.mobile_no".

	The doctype behind a Dynamic Link is only known with the document, so without one it is None.
	"""
	meta = frappe.get_meta(document_type)
	link, _dot, target = path.rpartition(".")
	if not link:
		return document_type, meta.get_field(target)

	df = meta.get_field(link)
	if not df or df.fieldtype not in ("Link", "Dynamic Link"):
		return None, None
	linked = df.options if df.fieldtype == "Link" else (doc and doc.get(df.options))
	return linked, frappe.get_meta(linked).get_field(target) if linked else None


def is_known(document_type: str, path: str) -> bool:
	if path == PDF_LINK:
		return True
	link, _dot, target = path.rpartition(".")
	holder, df = field_of(document_type, path)
	if df:
		return df.fieldtype != "Password"
	if link and not holder:
		link_field = frappe.get_meta(document_type).get_field(link)
		return bool(link_field and link_field.fieldtype == "Dynamic Link")
	return target in STANDARD_FIELDS


def value_of(doc, path: str):
	"""The raw value of a field of the document, or of the document it links to."""
	link, _dot, target = path.rpartition(".")
	if not link:
		return doc.get(target)
	holder, df = field_of(doc.doctype, path, doc)
	if not holder or not doc.get(link) or not (df or target in STANDARD_FIELDS):
		return None
	return frappe.db.get_value(holder, doc.get(link), target)


def written(doc, path: str, language: str | None = None) -> str:
	value = value_of(doc, path)
	if value is None or value == "":
		return ""
	df = field_of(doc.doctype, path, doc)[1]
	if df and df.fieldtype == "Password":
		return ""
	if df and df.fieldtype == "Select":
		return _(str(value), language)
	if df and df.fieldtype in FORMATTED:
		return str(format_value(value, df=df, doc=doc if "." not in path else None))
	return strip_html_tags(re.sub(r"<(br|/p|/div|/li|/h\d)\b[^>]*>", " ", str(value)))


def fill(text: str, doc, language: str | None = None, print_format: str | None = None) -> str:
	def put(match):
		if match[1] == PDF_LINK:
			return pdf_link(doc, print_format)
		return written(doc, match[1], language)

	# WhatsApp refuses a value that is empty or has new lines, tabs or more than four spaces in a row.
	return re.sub(r"\s+", " ", PLACEHOLDER.sub(put, text or "")).strip()[:LONGEST] or "-"


def unknown_fields(document_type: str, text: str) -> list[str]:
	return [path for path in PLACEHOLDER.findall(text or "") if not is_known(document_type, path)]


def pdf_link(doc, print_format: str | None = None) -> str:
	"""Frappe's own share link of the document's PDF. It stops working after the days set in System Settings."""
	query = {
		"doctype": doc.doctype,
		"name": doc.name,
		"format": print_format or frappe.get_meta(doc.doctype).default_print_format or "Standard",
		"key": doc.get_document_share_key(),
	}
	return get_url("/api/method/frappe.utils.print_format.download_pdf") + "?" + urlencode(query)
