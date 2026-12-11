import frappe
from frappe.utils.fixtures import sync_fixtures


def execute():
	"""Create the new custom fields, then start with the same people who get timesheet reminders."""
	sync_fixtures("buildtogether")
	frappe.db.sql(
		"update `tabEmployee` set custom_attendance_from_timesheet = custom_enable_timesheet_reminder"
	)
