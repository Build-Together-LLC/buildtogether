import frappe
from frappe import _


@frappe.whitelist()
def update_own_bank_details(bank, account_no, branch_code):
	"""Update the bank details of the Employee linked to the logged-in user."""
	employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user})
	if not employee:
		frappe.throw(_("No Employee record linked to your account."))

	doc = frappe.get_doc("Employee", employee)
	doc.update({"bank_name": bank, "bank_ac_no": account_no, "ifsc_code": branch_code})
	# Employees cannot edit their own record; the lookup above limits this to their own.
	doc.save(ignore_permissions=True)

	bank_account = frappe.db.get_value(
		"Bank Account", {"party_type": "Employee", "party": employee, "is_default": 1}
	)
	return {"ok": True, "bank_account": bank_account}
