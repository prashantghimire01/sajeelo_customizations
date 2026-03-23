"""One-time patch: populate last_read_at on Sajeelo Chat Participant rows.

For every participant whose last_read_at is NULL, set it to the sent_at of the
newest message in that chat that was sent by someone else and has is_seen=1.
This bridges the old per-message is_seen model to the new per-user watermark
model so existing unread counts remain correct after the migration.
"""

import frappe


def execute():
    participants = frappe.db.sql(
        """SELECT name, parent AS chat_name, participant_user
           FROM `tabSajeelo Chat Participant`
           WHERE last_read_at IS NULL""",
        as_dict=True,
    )

    if not participants:
        return

    for p in participants:
        last_seen = frappe.db.sql(
            """SELECT MAX(sent_at) AS max_sent
               FROM `tabSajeelo Chat Message`
               WHERE parent = %s AND sender != %s AND is_seen = 1""",
            (p.chat_name, p.participant_user),
            as_dict=True,
        )

        if last_seen and last_seen[0].max_sent:
            frappe.db.set_value(
                "Sajeelo Chat Participant",
                p.name,
                "last_read_at",
                last_seen[0].max_sent,
                update_modified=False,
            )

    frappe.db.commit()
