import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate

from buildtogether.hr.attendance import process_range
from buildtogether.hr.payroll import run_monthly_payroll

START, END = "2026-11-01", "2026-11-30"
SETTINGS = "BuildTogether Settings"


class IntegrationTestMonthlyPayroll(IntegrationTestCase):
	"""Last month's Payroll Entry makes a draft slip for assigned employees, paid by attendance."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.db.get_value("Company", {}, "name")
		frappe.db.set_value("Employee", {"status": "Active"}, "custom_attendance_from_timesheet", 0)
		frappe.db.set_single_value("Payroll Settings", "payroll_based_on", "Attendance")
		frappe.db.set_single_value("Payroll Settings", "email_salary_slip_to_employee", 0)
		frappe.db.set_single_value(SETTINGS, "submit_salary_slips_automatically", 0)

		cls.structure = cls.make_structure()
		cls.paid = cls.make_employee("Paid", with_assignment=True)
		cls.unassigned = cls.make_employee("Unassigned", with_assignment=False)

	@classmethod
	def make_structure(cls):
		structure = frappe.get_doc(
			{
				"doctype": "Salary Structure",
				"name": "Zztp Structure",
				"company": cls.company,
				"payroll_frequency": "Monthly",
				"is_active": "Yes",
				"earnings": [
					{"salary_component": "Basic", "amount_based_on_formula": 1, "formula": "base * 0.7"},
					{
						"salary_component": "House Rent Allowance",
						"amount_based_on_formula": 1,
						"formula": "base * 0.3",
					},
				],
			}
		).insert()
		structure.submit()
		return structure

	@classmethod
	def make_employee(cls, label, with_assignment):
		emp = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Zztp {label}",
				"gender": "Male",
				"date_of_birth": "1995-01-01",
				"date_of_joining": "2026-01-01",
				"company": cls.company,
				"cell_number": "9000000096",
				"status": "Active",
			}
		).insert()
		if with_assignment:
			frappe.get_doc(
				{
					"doctype": "Salary Structure Assignment",
					"employee": emp.name,
					"salary_structure": cls.structure.name,
					"from_date": "2026-04-01",
					"company": cls.company,
					"base": 25000,
					"currency": frappe.db.get_value("Company", cls.company, "default_currency"),
				}
			).insert().submit()
		return emp

	def test_slip_is_a_draft_and_follows_attendance(self):
		# Mark Present every day of November except two Absent days, for both employees.
		for emp in (self.paid, self.unassigned):
			for day in ("2026-11-02", "2026-11-03"):
				frappe.get_doc(
					{
						"doctype": "Attendance",
						"employee": emp.name,
						"attendance_date": day,
						"status": "Absent",
						"company": self.company,
					}
				).submit()

		result = run_monthly_payroll(START, END)

		entry = frappe.get_all(
			"Payroll Entry", filters={"start_date": START, "end_date": END, "docstatus": 1}, pluck="name"
		)
		self.assertTrue(entry, result)
		slips = frappe.get_all(
			"Salary Slip",
			filters={"payroll_entry": entry[0]},
			fields=["employee", "docstatus", "payment_days", "total_working_days", "gross_pay"],
		)
		by_employee = {s.employee: s for s in slips}
		self.assertNotIn(self.unassigned.name, by_employee)  # no assignment, no slip
		slip = by_employee[self.paid.name]
		self.assertEqual(slip.docstatus, 0)
		self.assertEqual(slip.payment_days, slip.total_working_days - 2)
		self.assertAlmostEqual(slip.gross_pay, 25000 * slip.payment_days / slip.total_working_days, delta=1)
		self.assertEqual(frappe.db.get_single_value(SETTINGS, "last_payroll_period"), "2026-11")

		# The same month is never created twice.
		again = run_monthly_payroll(START, END)
		self.assertIn("already exists", again)
