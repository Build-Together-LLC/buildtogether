import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
from frappe.permissions import add_permission, update_permission_property


def execute():
	"""Let only HR see and change Employee "Enable Timesheet Reminder" (permission level 1)."""
	# Replaced by "Enable Timesheet Reminder"; nobody had ticked it.
	if frappe.db.exists("Custom Field", "Employee-custom_skip_timesheet_reminder"):
		frappe.delete_doc(
			"Custom Field", "Employee-custom_skip_timesheet_reminder", force=True, ignore_permissions=True
		)

	for role in ("HR Manager", "HR User"):
		add_permission("Employee", role, permlevel=1)
		update_permission_property("Employee", role, 1, "write", 1)

	# Employee has no other level-1 field, so this hides only the reminder checkbox.
	frappe.db.delete("Custom DocPerm", {"parent": "Employee", "role": "Employee", "permlevel": 1})
	validate_permissions_for_doctype("Employee")
