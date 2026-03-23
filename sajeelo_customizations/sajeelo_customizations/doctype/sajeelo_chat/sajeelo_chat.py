# Copyright (c) 2026, Sajeelo and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class SajeeloChat(Document):
	def validate(self):
		users = [p.participant_user for p in self.participants]
		if len(users) != len(set(users)):
			frappe.throw("Duplicate participants are not allowed.")

		if self.chat_type == "Direct":
			if len(self.participants) != 2:
				frappe.throw("Direct chats must have exactly 2 participants.")
		elif self.chat_type == "Group":
			if len(self.participants) < 2:
				frappe.throw("Group chats must have at least 2 participants.")
			if not self.chat_title:
				frappe.throw("Group chats require a title.")
