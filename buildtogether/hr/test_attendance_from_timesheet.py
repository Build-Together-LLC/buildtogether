from datetime import datetime
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from buildtogether.hr.access import can_access
from buildtogether.hr.attendance import (
	get_due_range,
	on_timesheet_change,
	process_range,
	status_for_hours,
)
from buildtogether.hr.schedule import is_due_daily, payroll_month_due

DAY = getdate("2026-11-18")  # a Wednesday
SETTINGS = "BuildTogether Settings"


class UnitTestAttendanceRules(IntegrationTestCase):
	def test_status_for_hours(self):
		# Full time: below 4 h is Absent, below 8 h is a Half Day.
		for hours, status in [
			(0, "Absent"),
			(3.99, "Absent"),
			(4, "Half Day"),
			(7.99, "Half Day"),
			(8, "Present"),
			(14, "Present"),
		]:
			self.assertEqual(status_for_hours(hours, 8, 4), status, hours)
		# Contract: below 2 h is Absent, below 4 h is a Half Day.
		for hours, status in [(1.9, "Absent"), (2, "Half Day"), (3.9, "Half Day"), (4, "Present")]:
			self.assertEqual(status_for_hours(hours, 4, 2), status, hours)

	def test_daily_job_is_due_once_after_its_time(self):
		def at(h, m):
			return datetime(2026, 11, 18, h, m)

		self.assertFalse(is_due_daily("02:00:00", None, now=at(1, 59)))
		self.assertTrue(is_due_daily("02:00:00", None, now=at(2, 0)))
		self.assertTrue(is_due_daily("02:00:00", "2026-11-17", now=at(2, 10)))
		self.assertFalse(is_due_daily("02:00:00", "2026-11-18", now=at(2, 10)))

	def test_payroll_runs_for_last_month_on_or_after_its_day(self):
		def at(d, h=7):
			return datetime(2026, 12, d, h, 0)

		self.assertIsNone(payroll_month_due(4, "06:00:00", None, None, now=at(3)))
		self.assertIsNone(payroll_month_due(4, "06:00:00", None, None, now=at(4, 5)))
		self.assertEqual(payroll_month_due(4, "06:00:00", None, None, now=at(4)), getdate("2026-11-01"))
		# A missed day is made up later in the month, but only once and one try a day.
		self.assertEqual(payroll_month_due(4, "06:00:00", "2026-10", None, now=at(9)), getdate("2026-11-01"))
		self.assertIsNone(payroll_month_due(4, "06:00:00", "2026-11", None, now=at(9)))
		self.assertIsNone(payroll_month_due(4, "06:00:00", None, "2026-12-09", now=at(9)))
		# Day 31 in a 30-day month means the last day.
		self.assertEqual(
			payroll_month_due(31, "06:00:00", None, None, now=datetime(2026, 11, 30, 7, 0)),
			getdate("2026-10-01"),
		)


class IntegrationTestAttendanceFromTimesheet(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.db.get_value("Company", {}, "name")
		frappe.db.set_value("Employee", {"status": "Active"}, "custom_attendance_from_timesheet", 0)
		if not frappe.db.exists("Activity Type", "Zzta Work"):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": "Zzta Work"}).insert()
		cls.full = cls.make_shift("Zzta Full Time", 8, 4)
		cls.contract = cls.make_shift("Zzta Contract", 4, 2)

	@classmethod
	def make_shift(cls, name, half, absent):
		return frappe.get_doc(
			{
				"doctype": "Shift Type",
				"name": name,
				"start_time": "08:00:00",
				"end_time": "23:00:00",
				"working_hours_threshold_for_half_day": half,
				"working_hours_threshold_for_absent": absent,
			}
		).insert()

	def make_employee(self, label, shift=None, joined="2026-01-01", flagged=1):
		emp = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Zzta {label}",
				"gender": "Male",
				"date_of_birth": "1995-01-01",
				"date_of_joining": joined,
				"company": self.company,
				"cell_number": "9000000099",
				"status": "Active",
				"custom_attendance_from_timesheet": flagged,
			}
		).insert()
		if shift:
			frappe.get_doc(
				{
					"doctype": "Shift Assignment",
					"employee": emp.name,
					"shift_type": shift.name,
					"company": self.company,
					"start_date": "2026-01-01",
					"status": "Active",
				}
			).submit()
		return emp

	def make_timesheet(self, emp, hours, submit=True, day=DAY):
		ts = frappe.get_doc(
			{
				"doctype": "Timesheet",
				"employee": emp.name,
				"company": self.company,
				"time_logs": [{"from_time": f"{day} 10:00:00", "hours": hours, "activity_type": "Zzta Work"}],
			}
		).insert()
		if submit:
			ts.submit()
		return ts

	def run_for(self, emp, day=DAY, **kw):
		return process_range(day, day, employee=emp.name, **kw)

	def attendance(self, emp, day=DAY, docstatus=1):
		return frappe.db.get_value(
			"Attendance",
			{"employee": emp.name, "attendance_date": day, "docstatus": docstatus},
			[
				"name",
				"status",
				"half_day_status",
				"working_hours",
				"custom_auto_marked",
				"shift",
				"custom_timesheets",
			],
			as_dict=True,
		)

	def test_status_follows_hours_and_shift(self):
		cases = [
			(self.full, 9, "Present"),
			(self.full, 5, "Half Day"),
			(self.full, 2, "Absent"),
			(self.contract, 4, "Present"),
			(self.contract, 3, "Half Day"),
			(self.contract, 1, "Absent"),
		]
		for shift, hours, expected in cases:
			with self.subTest(shift=shift.name, hours=hours):
				emp = self.make_employee(f"{shift.name} {hours}", shift)
				self.make_timesheet(emp, hours)
				counts, _ = self.run_for(emp)
				att = self.attendance(emp)
				self.assertEqual(counts["created"], 1)
				self.assertEqual(att.status, expected)
				self.assertEqual(att.custom_auto_marked, 1)
				self.assertEqual(att.shift, shift.name)
				self.assertEqual(att.half_day_status, "Absent" if expected == "Half Day" else None)

	def test_no_timesheet_is_absent_and_a_draft_does_not_count(self):
		none = self.make_employee("None", self.full)
		draft = self.make_employee("Draft", self.full)
		self.make_timesheet(draft, 9, submit=False)
		self.run_for(none)
		self.run_for(draft)
		self.assertEqual(self.attendance(none).status, "Absent")
		self.assertEqual(self.attendance(draft).status, "Absent")

	def test_left_alone(self):
		not_flagged = self.make_employee("Off", self.full, flagged=0)
		joined_later = self.make_employee("Joiner", self.full, joined="2026-11-19")
		no_shift = self.make_employee("NoShift")
		manual = self.make_employee("Manual", self.full)
		frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": manual.name,
				"attendance_date": DAY,
				"status": "On Leave",
				"company": self.company,
			}
		).submit()

		counts, _ = process_range(DAY, DAY)
		self.assertFalse(self.attendance(not_flagged))
		self.assertFalse(self.attendance(joined_later))
		self.assertFalse(self.attendance(no_shift))
		self.assertEqual(self.attendance(manual).status, "On Leave")
		self.assertEqual(self.attendance(manual).custom_auto_marked, 0)
		self.assertGreaterEqual(counts["skipped"], 2)  # no shift, manual record

	def test_holiday_is_skipped(self):
		emp = self.make_employee("Holiday", self.full)
		holiday_list = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "Zzta Holidays",
				"from_date": "2026-01-01",
				"to_date": "2026-12-31",
				"holidays": [{"holiday_date": DAY, "description": "Test holiday"}],
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Holiday List Assignment",
				"applicable_for": "Employee",
				"assigned_to": emp.name,
				"holiday_list": holiday_list.name,
				"from_date": "2026-01-01",
			}
		).submit()
		self.run_for(emp)
		self.assertFalse(self.attendance(emp))

	def test_late_timesheet_turns_absent_into_present_and_links_it(self):
		emp = self.make_employee("Late", self.full)
		self.run_for(emp)
		absent = self.attendance(emp)
		self.assertEqual(absent.status, "Absent")

		ts = self.make_timesheet(emp, 9)
		counts, _ = self.run_for(emp)

		self.assertEqual(counts["replaced"], 1)
		present = self.attendance(emp)
		self.assertEqual(present.status, "Present")
		self.assertEqual(present.working_hours, 9)
		self.assertEqual(present.custom_timesheets, ts.name)
		self.assertNotEqual(present.name, absent.name)
		self.assertEqual(frappe.db.get_value("Attendance", absent.name, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Timesheet", ts.name, "custom_attendance"), present.name)

		# Running again changes nothing.
		counts, _ = self.run_for(emp)
		self.assertEqual(counts["replaced"] + counts["created"] + counts["refreshed"], 0)

	def test_dry_run_changes_nothing(self):
		emp = self.make_employee("Dry", self.full)
		counts, lines = self.run_for(emp, dry_run=True)
		self.assertEqual(counts["created"], 1)
		self.assertFalse(self.attendance(emp))
		self.assertIn("DRY RUN", lines[0])

	def test_days_inside_a_submitted_salary_slip_are_not_touched(self):
		emp = self.make_employee("Locked", self.full)
		with patch(
			"buildtogether.hr.attendance._locked_salary_slip_ranges",
			return_value={emp.name: [(getdate("2026-11-01"), getdate("2026-11-30"))]},
		):
			counts, lines = self.run_for(emp)
		self.assertEqual(counts["skipped"], 1)
		self.assertIn("Salary Slip", lines[0])
		self.assertFalse(self.attendance(emp))

	def test_only_hours_inside_the_shift_window_when_asked(self):
		emp = self.make_employee("Window", self.full)
		frappe.get_doc(
			{
				"doctype": "Timesheet",
				"employee": emp.name,
				"company": self.company,
				"time_logs": [{"from_time": f"{DAY} 05:00:00", "hours": 12, "activity_type": "Zzta Work"}],
			}
		).insert().submit()  # 05:00-17:00, of which 08:00-17:00 = 9 h is inside 08:00-23:00
		frappe.db.set_single_value(SETTINGS, "count_only_shift_window", 1)
		self.run_for(emp)
		self.assertEqual(self.attendance(emp).working_hours, 9)

	def test_submitting_a_timesheet_remarks_an_already_marked_day(self):
		emp = self.make_employee("Hook", self.full)
		self.run_for(emp)
		self.assertEqual(self.attendance(emp).status, "Absent")
		frappe.db.set_single_value(
			SETTINGS,
			{
				"enable_auto_attendance": 1,
				"attendance_start_date": "2026-11-01",
				"attendance_processed_till": "2026-11-30",
				"reprocess_on_timesheet_change": 1,
			},
		)
		ts = self.make_timesheet(emp, 9, submit=False)
		ts.submit()  # the Timesheet on_submit hook queues a run, which runs at once in tests
		self.assertEqual(self.attendance(emp).status, "Present")
		self.assertEqual(
			frappe.db.get_value(
				"Attendance Run", {"run_type": "Timesheet Change", "employee": emp.name}, "status"
			),
			"Completed",
		)

	def test_due_range_waits_for_the_extra_day(self):
		frappe.db.set_single_value(
			SETTINGS,
			{"attendance_start_date": add_days(frappe.utils.today(), -10), "attendance_wait_days": 1},
		)
		frappe.db.set_single_value(SETTINGS, "attendance_processed_till", None)
		_, to_date = get_due_range()
		# At 02:00 on the 12th the 10th is marked.
		self.assertEqual(to_date, getdate(add_days(frappe.utils.today(), -2)))
		frappe.db.set_single_value(SETTINGS, "attendance_processed_till", to_date)
		self.assertEqual(get_due_range(), (None, None))


class IntegrationTestSettingsAccess(IntegrationTestCase):
	def user_with(self, *roles):
		email = "zzta-" + "-".join(r.lower().replace(" ", "") for r in roles) + "@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Zzta"}).insert().add_roles(
				*roles
			)
		return email

	def test_needs_both_roles(self):
		self.assertTrue(can_access("Administrator"))
		self.assertTrue(can_access(self.user_with("HR Manager", "System Manager")))
		self.assertFalse(can_access(self.user_with("HR Manager")))
		self.assertFalse(can_access(self.user_with("System Manager")))

	def test_hook_blocks_opening_the_settings(self):
		with self.set_user(self.user_with("HR Manager")):
			self.assertFalse(frappe.has_permission(SETTINGS, "read", doc=frappe.get_doc(SETTINGS)))
		with self.set_user(self.user_with("HR Manager", "System Manager")):
			self.assertTrue(frappe.has_permission(SETTINGS, "read", doc=frappe.get_doc(SETTINGS)))


class IntegrationTestSettingsSeed(IntegrationTestCase):
	def test_only_missing_values_are_filled(self):
		from buildtogether.setup import set_missing

		frappe.db.sql(
			"delete from tabSingles where doctype = %s and field in ('payroll_day_of_month', 'attendance_run_time')",
			SETTINGS,
		)
		frappe.db.set_single_value(SETTINGS, "timesheet_reminder_time", "21:30:00")
		set_missing(
			{
				"payroll_day_of_month": 4,
				"attendance_run_time": "02:00:00",
				"timesheet_reminder_time": "22:00:00",
			}
		)
		settings = frappe.get_single(SETTINGS)
		self.assertEqual(settings.payroll_day_of_month, 4)
		self.assertEqual(str(settings.attendance_run_time), "02:00:00")
		self.assertEqual(str(settings.timesheet_reminder_time), "21:30:00")  # HR's own value is kept
