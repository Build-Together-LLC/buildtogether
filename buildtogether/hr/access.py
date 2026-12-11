"""Who may open BuildTogether Settings: Administrator, or a user holding BOTH HR Manager and System Manager."""

import frappe
from frappe import _

REQUIRED_ROLES = ("HR Manager", "System Manager")


def can_access(user: str | None = None) -> bool:
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	return all(role in roles for role in REQUIRED_ROLES)


def has_permission(doc=None, ptype=None, user=None, **kwargs):
	"""`has_permission` hook. It can only refuse: True hands the decision back to the role rules."""
	return can_access(user)


def check_settings_access():
	if not can_access():
		frappe.throw(
			_("Only users with both the HR Manager and System Manager roles can do this."),
			frappe.PermissionError,
		)
