"""Mark attendance from submitted Timesheets.

For every employee ticked "Attendance from Timesheet" and every working day in the range:
hours from submitted Timesheets are compared with the thresholds of the employee's Shift Type
(below Absent = Absent, below Half Day = Half Day, else Present). A day with no hours is Absent.
Holidays, days before joining or after relieving, and days with attendance that this job did not
write (leave, manual) are left alone. Days inside a submitted Salary Slip are never changed.

Re-running a range ("reprocess") re-marks days whose result changed: the old record is
cancelled, a new one is made, and Timesheets are linked to the new record.
"""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	cint,
	flt,
	get_datetime,
	getdate,
	now_datetime,
	to_timedelta,
	today,
)
from hrms.utils.holiday_list import get_holiday_dates_between_range

SETTINGS = "BuildTogether Settings"
MAX_LOG_LINES = 3000


# --------------------------------------------------------------------------- rules


def status_for_hours(hours: float, half_day_below: float, absent_below: float) -> str:
	"""Status for a day's working hours given the Shift Type thresholds."""
	if hours <= 0:
		return "Absent"
	if absent_below and hours < absent_below:
		return "Absent"
	if half_day_below and hours < half_day_below:
		return "Half Day"
	return "Present"


def get_due_range(settings=None):
	"""(from_date, to_date) of days not yet marked and old enough, or (None, None)."""
	settings = settings or frappe.get_single(SETTINGS)
	if not settings.attendance_start_date:
		return None, None
	to_date = add_days(today(), -(cint(settings.attendance_wait_days) + 1))
	from_date = getdate(settings.attendance_start_date)
	if settings.attendance_processed_till:
		from_date = max(from_date, getdate(add_days(settings.attendance_processed_till, 1)))
	if from_date > getdate(to_date):
		return None, None
	return from_date, getdate(to_date)


# --------------------------------------------------------------------------- runs


def create_run(run_type, from_date, to_date, employee=None, dry_run=0, refresh_salary_slips=0) -> str:
	"""Log a run and do the work in a long background job. Returns the Attendance Run name."""
	run = frappe.get_doc(
		{
			"doctype": "Attendance Run",
			"run_type": run_type,
			"status": "Queued",
			"from_date": getdate(from_date),
			"to_date": getdate(to_date),
			"employee": employee,
			"dry_run": cint(dry_run),
			"refresh_salary_slips": cint(refresh_salary_slips),
		}
	)
	run.insert(ignore_permissions=True)
	frappe.enqueue(
		"buildtogether.hr.attendance.execute_run",
		queue="long",
		timeout=3600,
		run_name=run.name,
		job_id=f"attendance-run-{run.name}",
		enqueue_after_commit=True,
		now=frappe.flags.in_test,
	)
	return run.name


def execute_run(run_name: str):
	run = frappe.get_doc("Attendance Run", run_name)
	run.db_set({"status": "Running", "started_at": now_datetime()})
	frappe.db.commit() if not frappe.in_test else None

	counts, lines, failed = Counter(), [], None
	try:
		counts, lines = process_range(
			run.from_date,
			run.to_date,
			employee=run.employee,
			dry_run=cint(run.dry_run),
			run_name=run.name,
		)
		if cint(run.refresh_salary_slips) and not cint(run.dry_run):
			refreshed = refresh_draft_salary_slips(run.from_date, run.to_date, run.employee)
			lines.append(f"Refreshed {refreshed} draft salary slip(s).")
	except Exception:
		failed = frappe.get_traceback()
		frappe.log_error(title="Attendance Run failed", message=failed)

	status = "Failed" if failed else ("Completed with Errors" if counts["errors"] else "Completed")
	if failed:
		lines.append(failed)
	run.db_set(
		{
			"status": status,
			"finished_at": now_datetime(),
			"created": counts["created"],
			"replaced": counts["replaced"],
			"refreshed": counts["refreshed"],
			"skipped": counts["skipped"],
			"errors": counts["errors"],
			"details": "\n".join(lines[:MAX_LOG_LINES]),
		}
	)

	if run.run_type in ("Scheduled", "Manual") and not run.dry_run and status == "Completed":
		_advance_marked_up_to(run.to_date)
	_email_summary(run, status, counts)
	if not frappe.in_test:
		frappe.db.commit()


def _advance_marked_up_to(to_date):
	current = frappe.db.get_single_value(SETTINGS, "attendance_processed_till")
	if not current or getdate(to_date) > getdate(current):
		frappe.db.set_single_value(SETTINGS, "attendance_processed_till", getdate(to_date))


def _email_summary(run, status, counts):
	settings = frappe.get_single(SETTINGS)
	if not (settings.email_attendance_summary and settings.cc_email) or run.dry_run:
		return
	if run.run_type == "Timesheet Change" and status == "Completed" and not counts["replaced"]:
		return  # nothing changed, nothing to say
	frappe.sendmail(
		recipients=[settings.cc_email],
		subject=_("Attendance run {0}: {1}").format(run.name, _(status)),
		message=_(
			"{0} run for {1} to {2}.<br>Marked: {3}, re-marked: {4}, skipped: {5}, errors: {6}.<br>"
			"Details: {7}"
		).format(
			run.run_type,
			run.from_date,
			run.to_date,
			counts["created"],
			counts["replaced"],
			counts["skipped"],
			counts["errors"],
			frappe.utils.get_url_to_form("Attendance Run", run.name),
		),
		now=frappe.in_test,
	)


# --------------------------------------------------------------------------- engine


def process_range(from_date, to_date, employee=None, dry_run=False, run_name=None):
	"""Mark attendance for the range. Returns (Counter, log lines)."""
	settings = frappe.get_single(SETTINGS)
	from_date, to_date = getdate(from_date), getdate(to_date)
	counts, lines = Counter(), []

	filters = {
		"status": "Active",
		"custom_attendance_from_timesheet": 1,
		"date_of_joining": ["<=", to_date],
	}
	if employee:
		filters["name"] = employee
	employees = frappe.get_all(
		"Employee",
		filters=filters,
		fields=["name", "employee_name", "company", "date_of_joining", "relieving_date"],
		order_by="name",
	)
	if not employees:
		return counts, ["No employees are ticked 'Attendance from Timesheet'."]

	names = [e.name for e in employees]
	shifts = _shift_assignments(names, from_date, to_date)
	shift_types = {
		s.name: s
		for s in frappe.get_all(
			"Shift Type",
			fields=[
				"name",
				"start_time",
				"end_time",
				"working_hours_threshold_for_half_day",
				"working_hours_threshold_for_absent",
			],
		)
	}
	hours_by_day, timesheets_by_day = _timesheet_hours(
		names, from_date, to_date, shifts, shift_types, cint(settings.count_only_shift_window)
	)
	existing = _existing_attendance(names, from_date, to_date)
	locked = _locked_salary_slip_ranges(names, from_date, to_date)

	for emp in employees:
		holidays = {
			getdate(d)
			for d in get_holiday_dates_between_range(
				emp.name, from_date, to_date, raise_exception_for_holiday_list=False
			)
		}
		for day in _days(from_date, to_date):
			try:
				outcome, message = _process_day(
					emp,
					day,
					holidays,
					shifts.get(emp.name, []),
					shift_types,
					hours_by_day.get((emp.name, day), 0.0),
					timesheets_by_day.get((emp.name, day), []),
					existing.get((emp.name, day)),
					locked.get(emp.name, []),
					dry_run,
					run_name,
				)
			except Exception:
				_rollback_day()
				outcome, message = "errors", frappe.get_traceback(with_context=False).strip().splitlines()[-1]
				frappe.log_error(
					title="Attendance from timesheet", message=f"{emp.name} {day}\n{frappe.get_traceback()}"
				)
			counts[outcome] += 1
			if outcome != "unchanged" and message:
				lines.append(f"{day} {emp.name} ({emp.employee_name}): {message}")
		if not (dry_run or frappe.in_test):
			frappe.db.commit()

	if dry_run:
		lines.insert(0, "DRY RUN: nothing was changed.")
	return counts, lines


def _rollback_day():
	"""Undo a half-done employee-day; harmless if its savepoint was never set."""
	if frappe.in_test:
		return
	try:
		frappe.db.rollback(save_point="attendance_day")
	except Exception:
		pass


def _days(start, end):
	day = start
	while day <= end:
		yield day
		day = getdate(add_days(day, 1))


def _process_day(
	emp, day, holidays, assignments, shift_types, hours, timesheets, existing, locked, dry_run, run_name
):
	"""Decide and apply one employee-day. Returns (counter key, log message)."""
	if day < getdate(emp.date_of_joining):
		return "unchanged", None
	if emp.relieving_date and day > getdate(emp.relieving_date):
		return "unchanged", None
	if day in holidays:
		return "unchanged", None

	shift_name = _shift_on(assignments, day)
	shift = shift_types.get(shift_name)
	if not shift:
		return "skipped", "no Shift Assignment, add one so the working hours can be judged"
	half_below = flt(shift.working_hours_threshold_for_half_day)
	absent_below = flt(shift.working_hours_threshold_for_absent)
	if not (half_below or absent_below):
		return "skipped", f"Shift Type {shift_name} has no working-hour thresholds"

	if any(start <= day <= end for start, end in locked):
		return "skipped", "inside a submitted Salary Slip, not changed"

	hours = round(hours, 2)
	status = status_for_hours(hours, half_below, absent_below)
	detail = f"{status} ({hours} h)"

	if existing and not existing.custom_auto_marked:
		return "skipped", f"has attendance not made by this job ({existing.status}), left as is"

	if existing and existing.status == status:
		changed = flt(existing.working_hours) != flt(hours) or not _links_ok(existing, timesheets)
		if not changed:
			return "unchanged", None
		if not dry_run:
			frappe.db.set_value(
				"Attendance",
				existing.name,
				{"working_hours": hours, "custom_timesheets": ", ".join(timesheets)},
				update_modified=False,
			)
			_link_timesheets(timesheets, existing.name)
		return "refreshed", f"{existing.name} stays {detail}, hours and links refreshed"

	if dry_run:
		return ("replaced" if existing else "created"), (
			f"would change {existing.status} to {detail}" if existing else f"would mark {detail}"
		)

	frappe.db.savepoint("attendance_day") if not frappe.in_test else None
	if existing:
		old = frappe.get_doc("Attendance", existing.name)
		old.flags.ignore_permissions = True
		old.cancel()

	attendance = frappe.get_doc(
		{
			"doctype": "Attendance",
			"employee": emp.name,
			"attendance_date": day,
			"status": status,
			"half_day_status": "Absent" if status == "Half Day" else None,
			"working_hours": hours,
			"shift": shift_name,
			"company": emp.company,
			"custom_auto_marked": 1,
			"custom_timesheets": ", ".join(timesheets),
			"custom_attendance_run": run_name,
		}
	)
	attendance.flags.ignore_permissions = True
	attendance.insert()
	attendance.submit()
	_link_timesheets(timesheets, attendance.name)

	if existing:
		return "replaced", f"{existing.status} changed to {detail}, new record {attendance.name}"
	return "created", f"marked {detail}"


def _links_ok(existing, timesheets) -> bool:
	return (existing.custom_timesheets or "") == ", ".join(timesheets)


def _link_timesheets(timesheets, attendance_name):
	for ts in timesheets:
		frappe.db.set_value("Timesheet", ts, "custom_attendance", attendance_name, update_modified=False)


# --------------------------------------------------------------------------- data


def _shift_on(assignments, day):
	"""Shift Type of the latest-starting assignment covering `day`."""
	match = None
	for a in assignments:
		if getdate(a.start_date) <= day and (not a.end_date or getdate(a.end_date) >= day):
			if match is None or getdate(a.start_date) >= getdate(match.start_date):
				match = a
	return match.shift_type if match else None


def _shift_assignments(employees, from_date, to_date):
	by_employee = defaultdict(list)
	for a in frappe.get_all(
		"Shift Assignment",
		filters={
			"employee": ["in", employees],
			"docstatus": 1,
			"status": "Active",
			"start_date": ["<=", to_date],
		},
		fields=["employee", "shift_type", "start_date", "end_date"],
	):
		if not a.end_date or getdate(a.end_date) >= from_date:
			by_employee[a.employee].append(a)
	return by_employee


def _timesheet_hours(employees, from_date, to_date, shifts, shift_types, only_in_window):
	"""({(employee, date): hours}, {(employee, date): [timesheet names]}) from submitted Timesheets."""
	rows = frappe.db.sql(
		"""
		select t.name as timesheet, t.employee, td.from_time, td.to_time, td.hours
		from `tabTimesheet Detail` td
		join `tabTimesheet` t on t.name = td.parent
		where t.docstatus = 1 and t.employee in %(employees)s
			and td.from_time >= %(start)s and td.from_time < %(end)s
		""",
		{"employees": employees, "start": from_date, "end": add_days(to_date, 1)},
		as_dict=True,
	)
	hours, names = defaultdict(float), defaultdict(list)
	for row in rows:
		start = get_datetime(row.from_time)
		day = start.date()
		value = flt(row.hours)
		if only_in_window:
			shift = shift_types.get(_shift_on(shifts.get(row.employee, []), day))
			if shift and shift.start_time is not None and shift.end_time is not None:
				midnight = datetime.combine(day, datetime.min.time())
				window_start = midnight + to_timedelta(shift.start_time)
				window_end = midnight + to_timedelta(shift.end_time)
				end = get_datetime(row.to_time) if row.to_time else start + timedelta(hours=value)
				overlap = (min(end, window_end) - max(start, window_start)).total_seconds() / 3600
				value = max(0.0, overlap)
		hours[(row.employee, day)] += value
		if row.timesheet not in names[(row.employee, day)]:
			names[(row.employee, day)].append(row.timesheet)
	return hours, names


def _existing_attendance(employees, from_date, to_date):
	return {
		(a.employee, getdate(a.attendance_date)): a
		for a in frappe.get_all(
			"Attendance",
			filters={
				"employee": ["in", employees],
				"attendance_date": ["between", [from_date, to_date]],
				"docstatus": ["!=", 2],
			},
			fields=[
				"name",
				"employee",
				"attendance_date",
				"status",
				"working_hours",
				"custom_auto_marked",
				"custom_timesheets",
			],
		)
	}


def _locked_salary_slip_ranges(employees, from_date, to_date):
	ranges = defaultdict(list)
	for s in frappe.get_all(
		"Salary Slip",
		filters={
			"employee": ["in", employees],
			"docstatus": 1,
			"start_date": ["<=", to_date],
			"end_date": [">=", from_date],
		},
		fields=["employee", "start_date", "end_date"],
	):
		ranges[s.employee].append((getdate(s.start_date), getdate(s.end_date)))
	return ranges


def refresh_draft_salary_slips(from_date, to_date, employee=None) -> int:
	"""Re-save draft slips overlapping the range so payment days follow the new attendance."""
	filters = {"docstatus": 0, "start_date": ["<=", to_date], "end_date": [">=", from_date]}
	if employee:
		filters["employee"] = employee
	count = 0
	for name in frappe.get_all("Salary Slip", filters=filters, pluck="name"):
		try:
			slip = frappe.get_doc("Salary Slip", name)
			slip.flags.ignore_permissions = True
			slip.save()
			count += 1
		except Exception:
			frappe.log_error(title="Refresh draft salary slip", message=f"{name}\n{frappe.get_traceback()}")
	return count


# --------------------------------------------------------------------------- timesheet hook


def on_timesheet_change(doc, method=None):
	"""A Timesheet was submitted or cancelled: re-mark days that were already marked."""
	settings = frappe.get_single(SETTINGS)
	if not (settings.enable_auto_attendance and settings.reprocess_on_timesheet_change):
		return
	if not settings.attendance_processed_till or not doc.employee:
		return
	if not frappe.db.get_value("Employee", doc.employee, "custom_attendance_from_timesheet"):
		return

	marked_till = getdate(settings.attendance_processed_till)
	start = getdate(settings.attendance_start_date) if settings.attendance_start_date else None
	days = {getdate(row.from_time) for row in doc.get("time_logs") if row.from_time}
	days = {d for d in days if d <= marked_till and (not start or d >= start)}
	if days:
		create_run("Timesheet Change", min(days), max(days), employee=doc.employee, refresh_salary_slips=1)
