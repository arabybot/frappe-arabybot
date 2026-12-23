"""A person's number the way WhatsApp wants it: the country's calling code and the number, digits only."""

import re
import unicodedata

from frappe.geo.country_info import get_country_info

# Italian numbers keep their first 0 after the calling code.
KEEPS_ZERO = "39"


def calling_code(country: str | None) -> str:
	return re.sub(r"\D", "", get_country_info(country).get("isd") or "") if country else ""


def western_digits(text: str) -> str:
	"""Numbers are also typed as ٠١٠٠… or ۰۹۱…"""
	return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def clean(number, country: str | None = None) -> str:
	"""'' when it is not a phone number, or has no calling code and no country is known."""
	number = western_digits(str(number or "")).strip()
	digits = re.sub(r"\D", "", number)
	if not digits or re.search(r"[^\W\d_]", number):
		return ""

	if number.startswith("+"):
		# "+20-01001234567": the local 0 is often written after the calling code.
		extra_zero = re.match(r"^\+\s*(\d{1,4})[\s.()-]+0+(\d.*)$", number)
		if extra_zero and extra_zero[1] != KEEPS_ZERO:
			digits = extra_zero[1] + re.sub(r"\D", "", extra_zero[2])
	elif digits.startswith("00"):
		digits = digits[2:]
	else:
		code = calling_code(country)
		if not code:
			return ""
		has_code = digits.startswith(code) and len(digits) >= len(code) + 8
		if not has_code:
			digits = code + (digits if code == KEEPS_ZERO else digits.lstrip("0"))

	return digits if 8 <= len(digits) <= 15 else ""


def first(value, country: str | None = None) -> str:
	"""A phone field sometimes holds two numbers: the first good one."""
	for part in re.split(r"[,;/\n،]", str(value or "")):
		if number := clean(part, country):
			return number
	return ""


def every(value, country: str | None = None) -> list[str]:
	numbers = [clean(part, country) for part in re.split(r"[,;\n،]", str(value or ""))]
	return list(dict.fromkeys(number for number in numbers if number))
