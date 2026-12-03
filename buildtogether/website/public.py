import frappe
from frappe import _
from frappe.utils import escape_html, now, validate_email_address

ROLE = "Website Integration"
LIMITS = {
	"first_name": 60,
	"last_name": 60,
	"company_name": 120,
	"email_id": 140,
	"mobile_no": 20,
	"requirement": 2000,
}


@frappe.whitelist(methods=["POST"])
def submit_enquiry(first_name, email_id, requirement, last_name=None, company_name=None, mobile_no=None):
	frappe.only_for(ROLE)

	given = locals()
	data = {field: (given.get(field) or "").strip()[:size] for field, size in LIMITS.items()}
	if not (data["first_name"] and data["email_id"] and data["requirement"]):
		frappe.throw(_("Name, email and requirement are required"))
	validate_email_address(data["email_id"], throw=True)

	note = {
		"note": escape_html(data.pop("requirement")),
		"added_by": frappe.session.user,
		"added_on": now(),
	}

	existing = frappe.db.get_value("Lead", {"email_id": data["email_id"]})
	if existing:
		lead = frappe.get_doc("Lead", existing)
		lead.append("notes", note)
		lead.save(ignore_permissions=True)
	else:
		lead = frappe.get_doc(
			{
				"doctype": "Lead",
				**data,
				"lead_owner": "",
				"utm_source": "Website",
				"request_type": "Product Enquiry",
				"notes": [note],
			}
		)
		lead.insert(ignore_permissions=True)

	return {"ok": True}
