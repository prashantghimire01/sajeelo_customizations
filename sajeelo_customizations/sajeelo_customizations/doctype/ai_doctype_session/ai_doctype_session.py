import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime


class AIDocTypeSession(Document):
	def before_insert(self):
		self.user = frappe.session.user
		self.started_on = now_datetime()

	def get_list_query(query):
		if frappe.session.user == "Administrator":
			return
		if "System Manager" in frappe.get_roles():
			return
		query.filters.append(["AI DocType Session", "user", "=", frappe.session.user])
