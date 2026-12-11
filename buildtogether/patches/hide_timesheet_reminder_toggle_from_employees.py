import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype


def execute():
	"""Only HR may see Employee "Enable Timesheet Reminder" (permlevel 1).

	Drops the read-only level-1 rule for the Employee role. Employee has no other
	level-1 field, so nothing else becomes hidden.
	"""
	frappe.db.delete("Custom DocPerm", {"parent": "Employee", "role": "Employee", "permlevel": 1})
	validate_permissions_for_doctype("Employee")
