"""Starting values for BuildTogether Settings.

Settings are data that HR edits in the desk, so they are not exported as a fixture: a fixture
would put the file's values back on every migrate. They are seeded once instead, on install
and by a patch for sites that already exist, and only where nothing is stored yet.
"""

import frappe

SETTINGS = "BuildTogether Settings"

DEFAULTS = {
	"timesheet_reminder_days_after": 1,
	"timesheet_reminder_time": "22:00:00",
	"attendance_wait_days": 1,
	"attendance_run_time": "02:00:00",
	"reprocess_on_timesheet_change": 1,
	"email_attendance_summary": 1,
	"payroll_day_of_month": 4,
	"payroll_run_time": "06:00:00",
}

# What the old fixture held, for a brand new site.
FIRST_INSTALL = {
	"sender_name": "BuildTogether HR",
	"cc_email": "hr@buildtogether.co.in",
	"enable_interview_emails": 1,
	"enable_salary_slip_emails": 1,
	"enable_timesheet_reminders": 1,
	"timesheet_reminder_template": "Timesheet Reminder",
	"timesheet_summary_template": "Timesheet Reminder Summary",
}


def set_missing(values: dict):
	"""Store each value that has no stored value yet."""
	stored = dict(frappe.db.sql("select field, value from tabSingles where doctype = %s", SETTINGS))
	for field, value in values.items():
		if stored.get(field) in (None, ""):
			frappe.db.set_single_value(SETTINGS, field, value)


def after_install():
	set_missing({**FIRST_INSTALL, **DEFAULTS})
