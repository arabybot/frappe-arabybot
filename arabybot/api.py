"""ArabyBot's WhatsApp send API: https://arabybot.com/developers"""

import re

import frappe
import requests
from frappe import _

from arabybot import __version__

BASE = "https://app.arabybot.com/api/v1"

# What to do with a message after an error.
LATER = "later"  # nothing was sent: try the same message again in a few minutes
UNCERTAIN = "uncertain"  # it may have arrived: never try again without asking
REFUSED = "refused"  # this message cannot be sent
ACCOUNT = "account"  # no message can be sent until the key or the account is fixed

ACCOUNT_CODES = ("NO_KEY", "INVALID_KEY", "API_OFF", "NOT_IN_PLAN", "NO_NUMBER", "NUMBER_NOT_ALLOWED")


class ArabyBotError(Exception):
	def __init__(self, kind: str, code: str, message: str):
		super().__init__(message)
		self.kind = kind
		self.code = code


class Client:
	def __init__(self, key: str, send_from: str | None = None):
		self.key = (key or "").strip()
		self.send_from = re.sub(r"\D", "", send_from or "")
		# Only a site's own site_config.json can change the address (the tests use it).
		self.base = frappe.conf.get("arabybot_api_base") or BASE

	@classmethod
	def from_settings(cls) -> "Client":
		settings = frappe.get_cached_doc("ArabyBot Settings")
		return cls(settings.get_password("api_key", raise_exception=False), settings.send_from)

	def me(self) -> dict:
		"""The key's name and the numbers it can send from."""
		return self._call("GET", "/me")

	def templates(self) -> list[dict]:
		return self._call("GET", "/templates", params=self._from()).get("templates") or []

	def send(
		self,
		to: str,
		template: str,
		language: str,
		reference: str,
		variables: list | dict | None = None,
		header: str | None = None,
		buttons: list | None = None,
	) -> dict:
		"""Send a template. The same `reference` never goes out twice: the first message comes back."""
		body = {"to": to, "template": template, "language": language, "reference": reference, **self._from()}
		if variables:
			body["variables"] = variables
		if header:
			body["header"] = header
		if buttons:
			body["buttons"] = buttons
		return self._call("POST", "/messages/template", json=body)

	def message(self, message_id: str) -> dict:
		return self._call("GET", f"/messages/{int(message_id)}")

	def _from(self) -> dict:
		return {"from": self.send_from} if self.send_from else {}

	def _call(self, method: str, path: str, **options) -> dict:
		if not self.key:
			raise ArabyBotError(ACCOUNT, "NO_KEY", _("Save your API key in ArabyBot Settings first."))
		try:
			response = requests.request(
				method,
				self.base + path,
				headers={
					"Authorization": f"Bearer {self.key}",
					"Accept": "application/json",
					"User-Agent": f"arabybot-frappe/{__version__}",
				},
				timeout=(5, 25),
				allow_redirects=False,
				**options,
			)
		except requests.ConnectionError:
			raise ArabyBotError(LATER, "NO_ANSWER", _("Could not reach ArabyBot.")) from None
		except requests.RequestException:
			# The request went out and no answer came back. The reference makes a second try safe.
			raise ArabyBotError(LATER, "NO_ANSWER", _("ArabyBot did not answer in time.")) from None
		return self._read(response)

	@staticmethod
	def _read(response) -> dict:
		status = response.status_code
		try:
			answer = response.json()
		except ValueError:
			answer = None
		said = answer.get("message_en") if isinstance(answer, dict) else None

		if status == 429 or status >= 500 or not isinstance(answer, dict):
			raise ArabyBotError(
				LATER, "TRY_AGAIN", said or _("ArabyBot could not answer now (HTTP {0}).").format(status)
			)
		if status == 202:
			raise ArabyBotError(
				UNCERTAIN, "UNCERTAIN", said or _("WhatsApp stopped answering: the message may have arrived.")
			)
		if status >= 300 or not answer.get("success"):
			code = str(answer.get("error_code") or f"HTTP_{status}")
			kind = REFUSED
			if status in (401, 402) or code in ACCOUNT_CODES:
				kind = ACCOUNT
			elif code == "TEMPLATE_NOT_APPROVED" and answer.get("template_status") == "PENDING":
				kind = LATER
			raise ArabyBotError(kind, code, said or _("ArabyBot refused the request ({0}).").format(code))
		return answer
