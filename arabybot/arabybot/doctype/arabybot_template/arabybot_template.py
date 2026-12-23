import json

from frappe.model.document import Document


class ArabyBotTemplate(Document):
	def get_parts(self) -> list[dict]:
		return json.loads(self.parts or "[]")
