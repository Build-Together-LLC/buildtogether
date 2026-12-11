import frappe
from frappe.tests import IntegrationTestCase

from buildtogether.hr.timesheet_reminder import send_timesheet_reminders

DAY = "2026-11-18"  # a Wednesday


class IntegrationTestTimesheetReminder(IntegrationTestCase):
	"""Only employees due to work on the day and without a submitted Timesheet are emailed."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = frappe.db.get_value("Company", {}, "name")
		settings = frappe.get_single("BuildTogether Settings")
		settings.update(
			{
				"enable_timesheet_reminders": 1,
				"timesheet_reminder_template": "Timesheet Reminder",
				"timesheet_summary_template": "Timesheet Reminder Summary",
				"cc_email": "hr-test@example.com",
			}
		)
		settings.save()
		# Only our test employees take part.
		frappe.db.set_value("Employee", {"status": "Active"}, "custom_skip_timesheet_reminder", 1)

		cls.missing = cls.make_employee("Missing")
		cls.draft = cls.make_employee("Draft")
		cls.make_timesheet(cls.draft)
		cls.make_timesheet(cls.make_employee("Submitted")).submit()
		cls.make_leave(cls.make_employee("Leave"))
		cls.give_holiday(cls.make_employee("Holiday"))
		cls.make_employee("Skip", skip=1)
		cls.make_employee("Joiner", joined="2026-11-19")

	def setUp(self):
		frappe.db.delete("Email Queue")
		frappe.db.delete("Email Queue Recipient")
		frappe.db.set_single_value("BuildTogether Settings", "enable_timesheet_reminders", 1)

	@classmethod
	def make_employee(cls, name, skip=0, joined="2026-01-01"):
		return frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"Zzts {name}",
				"gender": "Male",
				"date_of_birth": "1995-01-01",
				"date_of_joining": joined,
				"company": cls.company,
				"cell_number": "9000000098",
				"status": "Active",
				"company_email": f"zzts-{name.lower()}@example.com",
				"custom_skip_timesheet_reminder": skip,
			}
		).insert()

	@classmethod
	def make_timesheet(cls, emp):
		if not frappe.db.exists("Activity Type", "Zzts Work"):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": "Zzts Work"}).insert()
		return frappe.get_doc(
			{
				"doctype": "Timesheet",
				"employee": emp.name,
				"company": cls.company,
				"time_logs": [{"from_time": f"{DAY} 10:00:00", "hours": 8, "activity_type": "Zzts Work"}],
			}
		).insert()

	@classmethod
	def make_leave(cls, emp):
		if not frappe.db.exists("Leave Type", "Zzts Leave"):
			frappe.get_doc({"doctype": "Leave Type", "leave_type_name": "Zzts Leave", "is_lwp": 1}).insert()
		frappe.get_doc(
			{
				"doctype": "Leave Application",
				"employee": emp.name,
				"leave_type": "Zzts Leave",
				"from_date": DAY,
				"to_date": DAY,
				"company": cls.company,
				"status": "Approved",
				"leave_approver": "Administrator",
				"posting_date": DAY,
			}
		).submit()

	@classmethod
	def give_holiday(cls, emp):
		holiday_list = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "Zzts Holidays",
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

	def queued(self):
		return {
			r.recipient: frappe.db.get_value("Email Queue", r.parent, "message")
			for r in frappe.get_all("Email Queue Recipient", fields=["recipient", "parent"])
		}

	def test_reminds_only_employees_who_missed(self):
		missed = send_timesheet_reminders(DAY)

		self.assertEqual({e.name for e in missed}, {self.missing.name, self.draft.name})
		queued = self.queued()
		self.assertEqual(
			set(queued),
			{"zzts-missing@example.com", "zzts-draft@example.com", "hr-test@example.com"},
		)
		draft_ts = frappe.db.get_value("Timesheet", {"employee": self.draft.name}, "name")
		self.assertIn(draft_ts, queued["zzts-draft@example.com"])
		self.assertIn(self.missing.employee_name, queued["hr-test@example.com"])
		self.assertIn(self.draft.employee_name, queued["hr-test@example.com"])

	def test_nothing_sent_when_disabled(self):
		frappe.db.set_single_value("BuildTogether Settings", "enable_timesheet_reminders", 0)

		self.assertEqual(send_timesheet_reminders(DAY), [])
		self.assertFalse(self.queued())
