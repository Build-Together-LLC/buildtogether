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
