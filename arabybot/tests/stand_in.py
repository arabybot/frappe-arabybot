"""A small copy of ArabyBot's send API on this machine, so the tests send nothing to anyone."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "abk_for_the_tests"

TEMPLATES = [
	{
		"name": "invoice_ready",
		"language": "ar",
		"category": "UTILITY",
		"status": "APPROVED",
		"body": "مرحبًا {{1}}، فاتورتك {{2}} بمبلغ {{3}} جاهزة.",
		"example": {
			"to": "20XXXXXXXXXX",
			"template": "invoice_ready",
			"language": "ar",
			"variables": ["...", "...", "..."],
		},
	},
	{
		"name": "invoice_pdf",
		"language": "en",
		"category": "UTILITY",
		"status": "APPROVED",
		"body": "Your invoice {{number}} is due on {{due}}.",
		"example": {
			"to": "20XXXXXXXXXX",
			"template": "invoice_pdf",
			"language": "en",
			"variables": {"number": "...", "due": "..."},
			"header": "https://example.com/file.pdf",
			"buttons": ["..."],
		},
	},
	{
		"name": "still_waiting",
		"language": "en",
		"category": "MARKETING",
		"status": "PENDING",
		"body": "Hello",
		"example": {"to": "20XXXXXXXXXX", "template": "still_waiting", "language": "en"},
	},
]


class StandIn:
	"""`sent` holds the messages, `refuse_with` makes the next answers fail."""

	def __init__(self):
		self.sent = []
		self.refuse_with = []
		self.statuses = {}
		self.templates = [dict(template) for template in TEMPLATES]
		stand_in = self

		class Handler(BaseHTTPRequestHandler):
			def do_GET(self):
				self.answer(*stand_in.read(self.path, self.headers))

			def do_POST(self):
				body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
				self.answer(*stand_in.write(self.path, self.headers, body))

			def answer(self, status, body):
				raw = json.dumps(body).encode() if not isinstance(body, bytes) else body
				self.send_response(status)
				self.send_header("Content-Length", str(len(raw)))
				self.end_headers()
				self.wfile.write(raw)

			def log_message(self, *args):
				pass

		self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.address = f"http://127.0.0.1:{self.server.server_port}/api/v1"
		threading.Thread(target=self.server.serve_forever, daemon=True).start()

	def stop(self):
		self.server.shutdown()
		self.server.server_close()

	def refused(self, headers):
		if headers.get("Authorization") != f"Bearer {KEY}":
			return 401, {"success": False, "error_code": "INVALID_KEY", "message_en": "The key is wrong."}
		return self.refuse_with.pop(0) if self.refuse_with else None

	def read(self, path, headers):
		if refused := self.refused(headers):
			return refused
		path = path.partition("?")[0]
		if path.endswith("/me"):
			numbers = [{"number": "201001112223", "name": "Nile Store", "default": True}]
			return 200, {"success": True, "key": "ERP", "numbers": numbers}
		if path.endswith("/templates"):
			return 200, {"success": True, "templates": self.templates}
		number = int(path.rpartition("/")[2])
		return 200, {"success": True, "id": number, **self.statuses.get(number, {"status": "accepted"})}

	def write(self, path, headers, body):
		if refused := self.refused(headers):
			return refused
		for number, old in enumerate(self.sent, 1):
			if old["reference"] == body["reference"]:
				return 200, {"success": True, "id": number, "status": "accepted", "duplicate": True}
		self.sent.append(body)
		return 200, {"success": True, "id": len(self.sent), "status": "accepted", "to": body["to"]}
