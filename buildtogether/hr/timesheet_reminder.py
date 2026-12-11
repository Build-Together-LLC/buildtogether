"""Daily timesheet reminder.

Once a day, at the time set in BuildTogether Settings (hr/schedule.py), employees who
have no *submitted* Timesheet for the day set there (default: yesterday) get an email built from the Email Template chosen in
BuildTogether Settings, and HR gets one summary of everyone who missed.

Nobody is reminded for a day that is a holiday in their Holiday List, that is
covered by an approved full-day Leave Application, that is before their joining
date, or when HR has unticked "Enable Timesheet Reminder" on the Employee.
"""

import frappe
from frappe.utils import add_days, cint, formatdate, get_url_to_form, get_url_to_list, getdate, today
from hrms.utils.holiday_list import get_holiday_list_assignments, resolve_holiday_list_assignment


def send_daily_reminders():
	"""Remind about the day set in BuildTogether Settings (default: yesterday)."""
	days_after = frappe.get_cached_doc("BuildTogether Settings").timesheet_reminder_days_after
	send_timesheet_reminders(add_days(today(), -cint(days_after if days_after is not None else 1)))


def send_timesheet_reminders(date):
	"""Email every employee without a submitted Timesheet for `date`; returns the missed list."""
	settings = frappe.get_cached_doc("BuildTogether Settings")
	if not settings.enable_timesheet_reminders or not settings.timesheet_reminder_template:
		return []

	date = getdate(date)
	missed = get_employees_without_timesheet(date)
	if not missed:
		return []

	context = {
		"date": str(date),
		"formatted_date": formatdate(date),
		"timesheet_url": get_url_to_list("Timesheet"),
	}
	template = frappe.get_cached_doc("Email Template", settings.timesheet_reminder_template)

	for emp in missed:
		if not emp.email:
			continue
		email = template.get_formatted_email(
			{
				**context,
				"employee": emp.name,
				"employee_name": emp.employee_name,
				"draft_timesheet": emp.draft_timesheet,
				"draft_timesheet_url": emp.draft_timesheet
				and get_url_to_form("Timesheet", emp.draft_timesheet),
			}
		)
		frappe.sendmail(
			recipients=[emp.email],
			reference_doctype="Employee",
			reference_name=emp.name,
			**email,
		)

	if settings.cc_email and settings.timesheet_summary_template:
		summary = frappe.get_cached_doc("Email Template", settings.timesheet_summary_template)
		frappe.sendmail(
			recipients=[settings.cc_email],
			**summary.get_formatted_email({**context, "employees": missed}),
		)

	return missed


def get_employees_without_timesheet(date):
	"""Active employees who were due to work on `date` and have no submitted Timesheet for it.

	Each returned row carries `email` (may be empty) and `draft_timesheet` (a draft
	covering the date, if any). Runs a fixed number of queries for any head count.
	"""
	employees = frappe.get_all(
		"Employee",
		filters={
			"status": "Active",
			"date_of_joining": ["<=", date],
			"custom_enable_timesheet_reminder": 1,
		},
		fields=["name", "employee_name", "company", "prefered_email", "company_email", "user_id"],
		order_by="employee_name",
	)
	if not employees:
		return []

	submitted, drafts = set(), {}
	for ts in frappe.get_all(
		"Timesheet",
		filters={
			"docstatus": ["<", 2],
			"employee": ["in", [e.name for e in employees]],
			"start_date": ["<=", date],
			"end_date": [">=", date],
		},
		fields=["name", "employee", "docstatus"],
	):
		if ts.docstatus == 1:
			submitted.add(ts.employee)
		else:
			drafts.setdefault(ts.employee, ts.name)

	on_leave = {
		la.employee
		for la in frappe.get_all(
			"Leave Application",
			filters={
				"docstatus": 1,
				"status": "Approved",
				"from_date": ["<=", date],
				"to_date": [">=", date],
			},
			fields=["employee", "half_day", "half_day_date"],
		)
		# A half day off still means a half day of work to log.
		if not (la.half_day and getdate(la.half_day_date or la.from_date) == date)
	}

	pending = [e for e in employees if e.name not in submitted and e.name not in on_leave]
	on_holiday = _employees_on_holiday(pending, date)

	missed = []
	for e in pending:
		if e.name in on_holiday:
			continue
		e.email = e.prefered_email or e.company_email or e.user_id
		e.draft_timesheet = drafts.get(e.name)
		missed.append(e)
	return missed


def _employees_on_holiday(employees, date):
	"""Names of `employees` whose Holiday List (employee, else company assignment) has `date`."""
	assignments = get_holiday_list_assignments(
		[e.name for e in employees] + list({e.company for e in employees})
	)
	holiday_list_of = {}
	for e in employees:
		assignment = resolve_holiday_list_assignment(
			assignments.get(e.name, []), assignments.get(e.company, []), date
		)
		if assignment:
			holiday_list_of[e.name] = assignment.holiday_list

	if not holiday_list_of:
		return set()

	lists_with_holiday = set(
		frappe.get_all(
			"Holiday",
			filters={"parent": ["in", list(set(holiday_list_of.values()))], "holiday_date": date},
			pluck="parent",
		)
	)
	return {emp for emp, hl in holiday_list_of.items() if hl in lists_with_holiday}
