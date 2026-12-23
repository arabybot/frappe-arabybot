import unittest

from arabybot import phone


class TestPhone(unittest.TestCase):
	def test_numbers(self):
		for written, country, wanted in (
			("+20 100 123 4567", None, "201001234567"),
			("+20-1001234567", None, "201001234567"),
			("+20-01001234567", None, "201001234567"),
			("00201001234567", None, "201001234567"),
			("01001234567", "Egypt", "201001234567"),
			("1001234567", "Egypt", "201001234567"),
			("201001234567", "Egypt", "201001234567"),
			("٠١٠٠١٢٣٤٥٦٧", "Egypt", "201001234567"),
			("0512345678", "Saudi Arabia", "966512345678"),
			("966512345678", "Saudi Arabia", "966512345678"),
			("06 1234 5678", "Italy", "390612345678"),
			("+39 06 1234 5678", None, "390612345678"),
			("01001234567", None, ""),
			("not a number", "Egypt", ""),
			("ext 12", "Egypt", ""),
			("123", "Egypt", ""),
			("", "Egypt", ""),
			(None, "Egypt", ""),
		):
			with self.subTest(written=written, country=country):
				self.assertEqual(phone.clean(written, country), wanted)

	def test_two_numbers_in_one_field(self):
		self.assertEqual(phone.first("home, 01001234567 / 01112223334", "Egypt"), "201001234567")
		self.assertEqual(
			phone.every("01001234567\n+201112223334\n01001234567", "Egypt"), ["201001234567", "201112223334"]
		)
