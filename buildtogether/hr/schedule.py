"""Scheduler entry points. Every setting is read from BuildTogether Settings.

Frappe cron entries are fixed in hooks.py, so one tick runs every 15 minutes and each job
decides itself whether it is due: after its configured time, and not already done today.
"""

import frappe
from frappe.utils import add_days, cint, get_last_day, getdate, now_datetime, to_timedelta, today

SETTINGS = "BuildTogether Settings"

# Used when a time is left blank in the settings.
DEFAULT_TIMES = {
	"timesheet_reminder_time": "22:00:00",
	"attendance_run_time": "02:00:00",
	"payroll_run_time": "06:00:00",
}


def time_has_come(time_value, now=None) -> bool:
	"""True once the clock is at or past the configured time of day."""
	now = now or now_datetime()
	clock = to_timedelta(f"{now.hour}:{now.minute}:{now.second}")
	return clock >= to_timedelta(time_value)


def is_due_daily(time_value, last_run_on, now=None) -> bool:
	"""Once per calendar day, at the first tick after `time_value`."""
	now = now or now_datetime()
	if last_run_on and getdate(last_run_on) >= now.date():
		return False
	return time_has_come(time_value, now)


def payroll_month_due(day_of_month, time_value, last_period, last_attempt_on, now=None):
	"""Start date of the month to run payroll for, or None when nothing is due.

	Runs on the configured day, or on any later day of the month if that day was missed, but
	only once per month and at most one attempt a day.
	"""
	now = now or now_datetime()
	this_month_start = now.date().replace(day=1)
	period_start = getdate(add_days(this_month_start, -1)).replace(day=1)
	if last_period == period_start.strftime("%Y-%m"):
		return None
	if last_attempt_on and getdate(last_attempt_on) >= now.date():
		return None

	day = min(max(cint(day_of_month), 1), get_last_day(now.date()).day)
	if now.day < day or (now.day == day and not time_has_come(time_value, now)):
		return None
	return period_start


def mark_ran(fieldname: str):
	frappe.db.set_single_value(SETTINGS, fieldname, today())
	frappe.db.commit()


def reminder_tick():
	from buildtogether.hr.timesheet_reminder import send_timesheet_reminders

	settings = frappe.get_single(SETTINGS)
	if not settings.enable_timesheet_reminders:
		return
	if not is_due_daily(
		settings.timesheet_reminder_time or DEFAULT_TIMES["timesheet_reminder_time"],
		settings.last_timesheet_reminder_on,
	):
		return
	mark_ran("last_timesheet_reminder_on")
	send_timesheet_reminders(add_days(today(), -cint(settings.timesheet_reminder_days_after)))


def attendance_tick():
	from buildtogether.hr.attendance import create_run, get_due_range

	settings = frappe.get_single(SETTINGS)
	if not (settings.enable_auto_attendance and settings.attendance_start_date):
		return
	if not is_due_daily(
		settings.attendance_run_time or DEFAULT_TIMES["attendance_run_time"], settings.last_attendance_run_on
	):
		return
	mark_ran("last_attendance_run_on")
	from_date, to_date = get_due_range(settings)
	if from_date:
		create_run("Scheduled", from_date, to_date)


def payroll_tick():
	from buildtogether.hr.payroll import enqueue_payroll

	settings = frappe.get_single(SETTINGS)
	if not settings.enable_auto_payroll:
		return
	start = payroll_month_due(
		settings.payroll_day_of_month,
		settings.payroll_run_time or DEFAULT_TIMES["payroll_run_time"],
		settings.last_payroll_period,
		settings.last_payroll_run_on,
	)
	if not start:
		return
	mark_ran("last_payroll_run_on")
	enqueue_payroll(start, get_last_day(start))
