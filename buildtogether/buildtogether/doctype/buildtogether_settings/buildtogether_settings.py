import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, cint, get_first_day, get_last_day, getdate, today

from buildtogether.hr.access import check_settings_access


class BuildTogetherSettings(Document):
	def validate(self):
		if cint(self.timesheet_reminder_days_after) < 0:
			frappe.throw(_("Remind After cannot be negative."))
		if cint(self.attendance_wait_days) < 0:
			frappe.throw(_("Wait cannot be negative."))
		if self.enable_auto_payroll and not 1 <= cint(self.payroll_day_of_month) <= 31:
			frappe.throw(_("Payroll Day of Month must be between 1 and 31."))


@frappe.whitelist(methods=["POST"])
def run_attendance_now(from_date: str | None = None, to_date: str | None = None) -> str:
	"""Mark attendance now for the days that are due (or a given range). Returns the run name."""
	check_settings_access()
	from buildtogether.hr.attendance import create_run, get_due_range

	if not (from_date and to_date):
		from_date, to_date = get_due_range()
		if not from_date:
			frappe.throw(_("Nothing is due. Check Start From and Wait in the HR tab."))
	return create_run("Manual", from_date, to_date)


@frappe.whitelist(methods=["POST"])
def reprocess_attendance(
	from_date: str,
	to_date: str,
	employee: str | None = None,
	dry_run: int = 0,
	refresh_salary_slips: int = 1,
) -> str:
	"""Recompute attendance from the timesheets as they are now. Returns the run name."""
	check_settings_access()
	from buildtogether.hr.attendance import create_run

	if getdate(from_date) > getdate(to_date):
		frappe.throw(_("From Date cannot be after To Date."))
	return create_run(
		"Reprocess",
		from_date,
		to_date,
		employee=employee or None,
		dry_run=cint(dry_run),
		refresh_salary_slips=cint(refresh_salary_slips),
	)


@frappe.whitelist(methods=["POST"])
def run_payroll_now(month: int | None = None, year: int | None = None) -> None:
	"""Create the Payroll Entry for a month (default: last month) in the background."""
	check_settings_access()
	from buildtogether.hr.payroll import enqueue_payroll

	if month and year:
		start = get_first_day(f"{cint(year)}-{cint(month):02d}-01")
	else:
		start = get_first_day(add_months(today(), -1))
	enqueue_payroll(start, get_last_day(start))
