frappe.ui.form.on("BuildTogether Settings", {
	refresh(frm) {
		if (frm.is_dirty()) return;
		const group = __("HR Actions");

		frm.add_custom_button(
			__("Mark Attendance Now"),
			() =>
				frappe.confirm(__("Mark attendance for all days that are due?"), () =>
					call("run_attendance_now").then(open_run)
				),
			group
		);
		frm.add_custom_button(__("Reprocess Attendance"), () => reprocess_dialog(frm), group);
		frm.add_custom_button(__("Create Salary Slips Now"), () => payroll_dialog(frm), group);
	},
});

function call(method, args) {
	return frappe.call({ method: `buildtogether.buildtogether.doctype.buildtogether_settings.buildtogether_settings.${method}`, args });
}

function open_run(r) {
	if (r.message) frappe.set_route("Form", "Attendance Run", r.message);
}

function reprocess_dialog() {
	const d = new frappe.ui.Dialog({
		title: __("Reprocess Attendance"),
		fields: [
			{ fieldname: "from_date", fieldtype: "Date", label: __("From Date"), reqd: 1 },
			{ fieldname: "to_date", fieldtype: "Date", label: __("To Date"), reqd: 1 },
			{ fieldname: "employee", fieldtype: "Link", options: "Employee", label: __("Employee"), description: __("Blank = everyone") },
			{ fieldname: "dry_run", fieldtype: "Check", label: __("Dry Run (change nothing)"), default: 1 },
			{ fieldname: "refresh_salary_slips", fieldtype: "Check", label: __("Refresh Draft Salary Slips"), default: 1 },
		],
		primary_action_label: __("Start"),
		primary_action(values) {
			call("reprocess_attendance", values).then((r) => {
				d.hide();
				open_run(r);
			});
		},
	});
	d.show();
}

function payroll_dialog() {
	const last = frappe.datetime.add_months(frappe.datetime.get_today(), -1).split("-");
	const d = new frappe.ui.Dialog({
		title: __("Create Salary Slips"),
		fields: [
			{ fieldname: "year", fieldtype: "Int", label: __("Year"), default: last[0], reqd: 1 },
			{ fieldname: "month", fieldtype: "Int", label: __("Month (1-12)"), default: parseInt(last[1]), reqd: 1 },
		],
		primary_action_label: __("Create"),
		primary_action(values) {
			call("run_payroll_now", values).then(() => {
				d.hide();
				frappe.show_alert({ message: __("Started. The result appears under Last Payroll Result."), indicator: "blue" });
			});
		},
	});
	d.show();
}

// Hints that follow the values on the form, so they never state a fixed day or time.
const HINT_FIELDS = [
	"timesheet_reminder_days_after",
	"timesheet_reminder_time",
	"attendance_wait_days",
	"attendance_run_time",
	"payroll_day_of_month",
	"payroll_run_time",
];

function ordinal(n) {
	const s = ["th", "st", "nd", "rd"];
	const v = n % 100;
	return n + (s[(v - 20) % 10] || s[v] || s[0]);
}

function clock(value, fallback) {
	return moment(value || fallback, "HH:mm:ss").format("hh:mm A");
}

function days(n) {
	return n === 1 ? __("1 day") : __("{0} days", [n]);
}

function set_hints(frm) {
	const d = frm.doc;
	const remind_after = cint(d.timesheet_reminder_days_after);
	const wait = cint(d.attendance_wait_days);
	const marked_after = wait + 1;
	const payroll_day = cint(d.payroll_day_of_month);

	frm.set_df_property(
		"enable_timesheet_reminders",
		"description",
		__("Every day at {0}, emails employees who have not submitted the Timesheet for {1}.", [
			clock(d.timesheet_reminder_time, "22:00:00"),
			remind_after === 0
				? __("the same day")
				: remind_after === 1
					? __("the previous day")
					: __("the day {0} back", [days(remind_after)]),
		])
	);

	frm.set_df_property(
		"attendance_wait_days",
		"description",
		__("A day is marked {0} after that day, at {1}. For example the 10th is marked on the {2}.", [
			days(marked_after),
			clock(d.attendance_run_time, "02:00:00"),
			ordinal(10 + marked_after),
		])
	);

	let payroll = __("Salary slips are created on the {0} of each month at {1}.", [
		ordinal(payroll_day || 1),
		clock(d.payroll_run_time, "06:00:00"),
	]);
	if (payroll_day && payroll_day <= marked_after) {
		payroll +=
			" " +
			__(
				"The last day of the month is marked only on the {0}, so it will not be in these slips. Use the {1} or later.",
				[ordinal(marked_after), ordinal(marked_after + 1)]
			);
	}
	frm.set_df_property("payroll_day_of_month", "description", payroll);
}

for (const field of HINT_FIELDS) {
	frappe.ui.form.on("BuildTogether Settings", { [field]: set_hints });
}
frappe.ui.form.on("BuildTogether Settings", { onload_post_render: set_hints, refresh: set_hints });
