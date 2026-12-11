"""Create last month's Payroll Entry (and so draft Salary Slips) on a schedule.

Only employees with a submitted Salary Structure Assignment covering the month get a slip.
Slips stay in draft for HR to review unless "Submit Salary Slips Automatically" is ticked.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_last_day, getdate, today

SETTINGS = "BuildTogether Settings"


def enqueue_payroll(start_date, end_date):
	frappe.enqueue(
		"buildtogether.hr.payroll.run_monthly_payroll",
		queue="long",
		timeout=3000,
		start_date=str(getdate(start_date)),
		end_date=str(getdate(end_date)),
		job_id=f"monthly-payroll-{getdate(start_date):%Y-%m}",
		deduplicate=True,
		enqueue_after_commit=True,
		now=frappe.flags.in_test,
	)


def run_monthly_payroll(start_date, end_date) -> str:
	"""Create (and submit) the Payroll Entry for the month. Returns a one-line result."""
	start_date, end_date = getdate(start_date), getdate(end_date)
	period = start_date.strftime("%Y-%m")
	settings = frappe.get_single(SETTINGS)
	ok = True
	try:
		result = _create_payroll_entry(settings, start_date, end_date)
	except Exception:
		ok = False
		frappe.log_error(title="Monthly payroll failed", message=frappe.get_traceback())
		result = _("Failed: {0}").format(frappe.get_traceback(with_context=False).strip().splitlines()[-1])

	frappe.db.set_single_value(SETTINGS, "last_payroll_result", f"{period}: {result}")
	if ok:
		frappe.db.set_single_value(SETTINGS, "last_payroll_period", period)
	if settings.cc_email:
		frappe.sendmail(
			recipients=[settings.cc_email],
			subject=_("Salary slips for {0}: {1}").format(period, _("done") if ok else _("failed")),
			message=result,
			now=frappe.in_test,
		)
	if not frappe.in_test:
		frappe.db.commit()
	return result


def _create_payroll_entry(settings, start_date, end_date) -> str:
	company = settings.payroll_company or frappe.defaults.get_global_default("company")
	if not company:
		company = frappe.db.get_value("Company", {}, "name")
	if not company:
		frappe.throw(_("No Company found."))

	existing = frappe.db.get_value(
		"Payroll Entry",
		{"company": company, "start_date": start_date, "end_date": end_date, "docstatus": ["!=", 2]},
		"name",
	)
	if existing:
		return _("Payroll Entry {0} already exists, nothing created.").format(existing)

	details = frappe.get_cached_value(
		"Company",
		company,
		["default_currency", "cost_center", "default_payroll_payable_account"],
		as_dict=True,
	)
	entry = frappe.new_doc("Payroll Entry")  # new_doc fills the defaults the employee query relies on
	entry.update(
		{
			"posting_date": today(),
			"company": company,
			"payroll_frequency": "Monthly",
			"start_date": start_date,
			"end_date": end_date,
			"currency": details.default_currency,
			"exchange_rate": 1,
			"cost_center": details.cost_center,
			"payroll_payable_account": details.default_payroll_payable_account,
			# Absent days are already marked by the attendance job; do not block on stragglers.
			"validate_attendance": 0,
		}
	)
	entry.flags.ignore_permissions = True
	try:
		entry.fill_employee_details()
	except frappe.ValidationError:
		return _("No employee has a submitted Salary Structure Assignment for {0}, nothing created.").format(
			start_date.strftime("%B %Y")
		)
	entry.insert()
	entry.submit()  # on_submit creates the draft Salary Slips

	slips = frappe.get_all("Salary Slip", filters={"payroll_entry": entry.name}, pluck="name")
	if cint(settings.submit_salary_slips_automatically) and slips:
		entry.reload()
		entry.submit_salary_slips()
		return _("Payroll Entry {0}: {1} salary slip(s) created and submitted.").format(
			entry.name, len(slips)
		)
	return _("Payroll Entry {0}: {1} draft salary slip(s) created.").format(entry.name, len(slips))
