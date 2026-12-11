app_name = "buildtogether"
app_title = "BuildTogether"
app_publisher = "aman@buildtogether.co.in"
app_description = "This is the app customising the requirements of BuildTogether"
app_email = "aman@buildtogether.co.in"
app_license = "mit"

doc_events = {
	"Employee": {
		"validate": [
			"buildtogether.hr.employee.validate_names",
			"buildtogether.hr.employee.normalize_bank_details",
		],
		"on_update": "buildtogether.hr.employee.sync_bank_account",
	},
	"Bank Account": {
		"autoname": "buildtogether.hr.bank_account.autoname",
	},
	"Timesheet": {
		"on_submit": "buildtogether.hr.attendance.on_timesheet_change",
		"on_cancel": "buildtogether.hr.attendance.on_timesheet_change",
	},
	"Interview Feedback": {
		"validate": "buildtogether.recruitment.feedback.enforce_interviewer",
		"on_submit": "buildtogether.recruitment.feedback.sync_applicant_status",
	},
}

# Only users with both HR Manager and System Manager may open BuildTogether Settings.
has_permission = {"BuildTogether Settings": "buildtogether.hr.access.has_permission"}

scheduler_events = {
	"cron": {
		# Each job reads its day and time from BuildTogether Settings (HR tab) and runs when due.
		"*/15 * * * *": [
			"buildtogether.hr.schedule.reminder_tick",
			"buildtogether.hr.schedule.attendance_tick",
			"buildtogether.hr.schedule.payroll_tick",
		],
	},
}

after_install = "buildtogether.setup.after_install"

# BuildTogether Settings is deliberately not a fixture; see buildtogether/setup.py.
fixtures = [
	{
		"dt": "Custom Field",
		"filters": [
			[
				"name",
				"in",
				[
					"Employee-custom_biometric_id",
					"Employee-custom_enable_timesheet_reminder",
					"Employee-custom_attendance_from_timesheet",
					"Attendance-custom_auto_marked",
					"Attendance-custom_timesheets",
					"Attendance-custom_attendance_run",
					"Timesheet-custom_attendance",
				],
			]
		],
	},
	{
		"dt": "Property Setter",
		"filters": [["doc_type", "in", ["Employee", "Bank Account", "Payroll Entry"]]],
	},
	{
		"dt": "Web Form",
		"filters": [["name", "=", "employee-onboarding"]],
	},
	{
		"dt": "Email Template",
		"filters": [["name", "in", ["Timesheet Reminder", "Timesheet Reminder Summary"]]],
	},
]
