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
	"Interview Feedback": {
		"validate": "buildtogether.recruitment.feedback.enforce_interviewer",
		"on_submit": "buildtogether.recruitment.feedback.sync_applicant_status",
	},
}

scheduler_events = {
	"cron": {
		# 10 PM in the system time zone (Asia/Kolkata): remind about the previous day.
		"0 22 * * *": ["buildtogether.hr.timesheet_reminder.send_daily_reminders"],
	},
}

fixtures = [
	{"dt": "BuildTogether Settings"},
	{
		"dt": "Custom Field",
		"filters": [
			["name", "in", ["Employee-custom_biometric_id", "Employee-custom_enable_timesheet_reminder"]]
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
