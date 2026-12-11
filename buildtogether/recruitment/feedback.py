import frappe
from frappe import _


def enforce_interviewer(doc, method=None):
	"""Allow only the assigned interviewer to submit Interview Feedback."""
	if doc.docstatus == 1 and doc.interviewer != frappe.session.user:
		frappe.throw(_("Only the specifically assigned interviewer can submit this feedback."))


def sync_applicant_status(doc, method=None):
	"""Mark the Job Applicant as cleared when the feedback result is Cleared."""
	if doc.result == "Cleared":
		frappe.db.set_value("Job Applicant", doc.job_applicant, "status", "Cleared")
