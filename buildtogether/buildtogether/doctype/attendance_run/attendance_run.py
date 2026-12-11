from frappe.model.document import Document


class AttendanceRun(Document):
	"""One pass of "attendance from timesheet": the log of what it did. Written by code only."""
