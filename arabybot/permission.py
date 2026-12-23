import frappe


def has_app_permission() -> bool:
	return "System Manager" in frappe.get_roles()
