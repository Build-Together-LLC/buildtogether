import frappe
from frappe.permissions import add_permission, update_permission_property


def execute():
	"""Employee "Enable Timesheet Reminder" (permlevel 1): HR edits it, employees can only see it.

	It replaces the "Skip Timesheet Reminder" field, which nobody had ticked.
	"""
	if frappe.db.exists("Custom Field", "Employee-custom_skip_timesheet_reminder"):
		frappe.delete_doc(
			"Custom Field", "Employee-custom_skip_timesheet_reminder", force=True, ignore_permissions=True
		)

	for role in ("HR Manager", "HR User"):
		add_permission("Employee", role, permlevel=1)
		update_permission_property("Employee", role, 1, "write", 1)
	add_permission("Employee", "Employee", permlevel=1)
