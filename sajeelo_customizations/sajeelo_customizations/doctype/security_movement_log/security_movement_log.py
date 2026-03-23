# Copyright (c) 2026, Sajeelo and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class SecurityMovementLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		branch: DF.Link | None
		company: DF.Link | None
		from_place: DF.Data | None
		id_number: DF.Data | None
		location: DF.Link | None
		movement_datetime: DF.Datetime
		movement_reference: DF.Data | None
		movement_type: DF.Literal["Entry", "Exit", "Delivery", "Visitor", "Other"]
		person_name: DF.Data | None
		phone_number: DF.Data | None
		purpose: DF.SmallText | None
		recorded_at: DF.Datetime | None
		recorded_by_employee: DF.Link | None
		remarks: DF.SmallText | None
		to_place: DF.Data | None
		vehicle_number: DF.Data | None
	# end: auto-generated types
	pass
