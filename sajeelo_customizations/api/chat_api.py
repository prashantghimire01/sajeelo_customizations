import json
import frappe
from frappe.utils.data import now_datetime


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _assert_participant(chat_name, user=None):
    """Raise PermissionError if the user is not a participant of the chat."""
    user = user or frappe.session.user
    if not frappe.db.exists(
        "Sajeelo Chat Participant",
        {"parent": chat_name, "participant_user": user},
    ):
        frappe.throw("You are not a participant of this chat", frappe.PermissionError)


def _assert_admin(chat_name, user=None):
    """Raise PermissionError if the user is not an Admin of this group chat."""
    user = user or frappe.session.user
    role = frappe.db.get_value(
        "Sajeelo Chat Participant",
        {"parent": chat_name, "participant_user": user},
        "participant_role",
    )
    if role != "Admin":
        frappe.throw(
            "Only group admins can perform this action", frappe.PermissionError
        )


def _get_full_name(user_email):
    return frappe.get_cached_value("User", user_email, "full_name") or user_email


def _add_system_message(chat_doc, content):
    """Append a System-type message and update the preview cache."""
    chat_doc.append("messages", {
        "sender": frappe.session.user,
        "content": content,
        "message_type": "System",
        "sent_at": now_datetime(),
    })
    chat_doc.last_message_preview = content
    chat_doc.last_message_at = now_datetime()


def _publish_to_chat(chat_name, event, data, exclude_user=None):
    """Publish a realtime event to every participant of the chat."""
    participants = frappe.get_all(
        "Sajeelo Chat Participant",
        filters={"parent": chat_name},
        fields=["participant_user"],
    )
    for p in participants:
        if p.participant_user != exclude_user:
            frappe.publish_realtime(event, data, user=p.participant_user)


# ---------------------------------------------------------------------------
# Existing endpoints (rewritten)
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_user_chats():
    """Return chats the current user participates in, with per-user unread counts."""
    user = frappe.session.user

    chat_rows = frappe.get_all(
        "Sajeelo Chat Participant",
        filters={"participant_user": user},
        fields=["parent as chat_name"],
    )

    if not chat_rows:
        return {"chats": [], "total_unread": 0}

    names = [r.chat_name for r in chat_rows]

    chats = frappe.get_all(
        "Sajeelo Chat",
        filters={"name": ["in", names], "is_archived": 0},
        fields=[
            "name", "chat_title", "chat_type",
            "last_message_preview", "last_message_at",
        ],
        order_by="last_message_at desc",
    )

    total_unread = 0
    for chat in chats:
        participant = frappe.db.get_value(
            "Sajeelo Chat Participant",
            {"parent": chat.name, "participant_user": user},
            ["last_read_at", "is_muted"],
            as_dict=True,
        )

        last_read_at = participant.last_read_at if participant else None

        if last_read_at:
            unread = frappe.db.sql(
                """SELECT COUNT(*) FROM `tabSajeelo Chat Message`
                   WHERE parent=%s AND sender != %s AND sent_at > %s""",
                (chat.name, user, last_read_at),
            )[0][0]
        else:
            unread = frappe.db.count(
                "Sajeelo Chat Message",
                {"parent": chat.name, "sender": ["!=", user]},
            )

        chat["unread_count"] = unread
        chat["is_muted"] = participant.is_muted if participant else 0
        total_unread += unread

        member_count = frappe.db.count(
            "Sajeelo Chat Participant", {"parent": chat.name}
        )
        chat["member_count"] = member_count

    return {"chats": chats, "total_unread": total_unread}


@frappe.whitelist()
def get_chat_messages(chat_name, before=None, limit=50):
    """Return paginated messages for a chat, newest-last.

    Pass ``before`` (a sent_at datetime string) to load older pages.
    Also returns read watermarks for all participants so the frontend can
    compute per-message seen status.
    """
    _assert_participant(chat_name)
    limit = min(int(limit), 100)

    conditions = "parent = %s"
    params = [chat_name]
    if before:
        conditions += " AND sent_at < %s"
        params.append(before)

    messages = frappe.db.sql(
        f"""SELECT name, sender, content, message_type, sent_at, creation
            FROM `tabSajeelo Chat Message`
            WHERE {conditions}
            ORDER BY sent_at DESC
            LIMIT %s""",
        params + [limit],
        as_dict=True,
    )

    for m in messages:
        m["sender_name"] = _get_full_name(m["sender"])
        m["sent_at"] = str(m["sent_at"] or m["creation"])
        del m["creation"]

    messages.reverse()

    watermarks = frappe.get_all(
        "Sajeelo Chat Participant",
        filters={"parent": chat_name},
        fields=["participant_user", "last_read_at"],
    )

    return {
        "messages": messages,
        "has_more": len(messages) == limit,
        "watermarks": watermarks,
    }


@frappe.whitelist()
def send_chat_message(chat_name, content):
    """Send a text message to a chat and notify other participants via realtime."""
    _assert_participant(chat_name)

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)

    msg_row = chat_doc.append("messages", {
        "sender": frappe.session.user,
        "content": content,
        "message_type": "Text",
        "sent_at": now_datetime(),
    })

    preview = (content[:140] + "...") if len(content) > 140 else content
    chat_doc.last_message_preview = preview
    chat_doc.last_message_at = now_datetime()
    chat_doc.save(ignore_permissions=True)
    frappe.db.commit()

    message_data = {
        "name": msg_row.name,
        "sender": frappe.session.user,
        "sender_name": _get_full_name(frappe.session.user),
        "content": content,
        "message_type": "Text",
        "sent_at": str(now_datetime()),
        "chat_name": chat_name,
        "chat_title": chat_doc.chat_title,
        "last_message_preview": preview,
    }

    _publish_to_chat(
        chat_name, "sajeelo_chat_new_message", message_data,
        exclude_user=frappe.session.user,
    )

    return message_data


@frappe.whitelist()
def mark_messages_as_seen(chat_name):
    """Update the caller's read-watermark to the latest message in the chat."""
    _assert_participant(chat_name)

    user = frappe.session.user
    now = now_datetime()

    last_msg = frappe.db.sql(
        """SELECT name, sent_at FROM `tabSajeelo Chat Message`
           WHERE parent = %s ORDER BY sent_at DESC LIMIT 1""",
        chat_name,
        as_dict=True,
    )

    if not last_msg:
        return {"status": "ok"}

    frappe.db.sql(
        """UPDATE `tabSajeelo Chat Participant`
           SET last_read_message_id = %s, last_read_at = %s
           WHERE parent = %s AND participant_user = %s""",
        (last_msg[0].name, now, chat_name, user),
    )
    frappe.db.commit()

    _publish_to_chat(
        chat_name,
        "sajeelo_chat_seen",
        {"chat_name": chat_name, "user": user, "read_at": str(now)},
        exclude_user=user,
    )

    return {"status": "ok"}


@frappe.whitelist()
def create_chat(chat_title=None, chat_type="Direct", participants=None):
    """Create a new Direct or Group chat.

    For Direct chats: exactly one other participant; deduplicates if an
    existing direct chat already exists between the two users.
    For Group chats: at least one other participant and a title.
    """
    user = frappe.session.user

    if participants and isinstance(participants, str):
        participants = json.loads(participants)
    if not participants:
        participants = []

    all_participants = list({user} | set(participants))

    if chat_type == "Direct":
        if len(all_participants) != 2:
            frappe.throw("Direct chats require exactly one other participant.")

        other_user = [p for p in all_participants if p != user][0]

        existing = _find_existing_direct_chat(user, other_user)
        if existing:
            return {
                "name": existing,
                "chat_title": frappe.db.get_value("Sajeelo Chat", existing, "chat_title"),
                "chat_type": "Direct",
                "existing": True,
            }

        if not chat_title:
            chat_title = _get_full_name(other_user)

    elif chat_type == "Group":
        if len(all_participants) < 2:
            frappe.throw("Group chats must have at least 2 participants.")
        if not chat_title:
            frappe.throw("Group chats require a title.")

    chat_doc = frappe.get_doc({
        "doctype": "Sajeelo Chat",
        "chat_title": chat_title or "New Chat",
        "chat_type": chat_type,
        "from": user,
    })

    for p in all_participants:
        role = "Admin" if p == user else "Member"
        chat_doc.append("participants", {
            "participant_user": p,
            "participant_role": role,
        })

    chat_doc.insert(ignore_permissions=True)

    if chat_type == "Group":
        _add_system_message(chat_doc, f"{_get_full_name(user)} created this group")
        chat_doc.save(ignore_permissions=True)

    frappe.db.commit()

    return {
        "name": chat_doc.name,
        "chat_title": chat_doc.chat_title,
        "chat_type": chat_doc.chat_type,
    }


def _find_existing_direct_chat(user_a, user_b):
    """Return the name of an existing Direct chat between two users, or None."""
    chats_a = set(
        r.parent for r in frappe.get_all(
            "Sajeelo Chat Participant",
            filters={"participant_user": user_a},
            fields=["parent"],
        )
    )
    chats_b = set(
        r.parent for r in frappe.get_all(
            "Sajeelo Chat Participant",
            filters={"participant_user": user_b},
            fields=["parent"],
        )
    )
    common = chats_a & chats_b
    for chat_name in common:
        ct = frappe.db.get_value("Sajeelo Chat", chat_name, "chat_type")
        if ct == "Direct":
            return chat_name
    return None


# ---------------------------------------------------------------------------
# New group management endpoints
# ---------------------------------------------------------------------------

@frappe.whitelist()
def get_chat_info(chat_name):
    """Return chat metadata and participant list for the info panel."""
    _assert_participant(chat_name)

    chat = frappe.db.get_value(
        "Sajeelo Chat",
        chat_name,
        ["name", "chat_title", "chat_type", "chat_description",
         "is_archived", "from"],
        as_dict=True,
    )
    if not chat:
        frappe.throw("Chat not found", frappe.DoesNotExistError)

    participants = frappe.get_all(
        "Sajeelo Chat Participant",
        filters={"parent": chat_name},
        fields=["participant_user", "participant_role", "is_muted", "last_read_at"],
    )

    for p in participants:
        p["full_name"] = _get_full_name(p["participant_user"])

    my_role = "Member"
    for p in participants:
        if p["participant_user"] == frappe.session.user:
            my_role = p["participant_role"]
            break

    chat["participants"] = participants
    chat["member_count"] = len(participants)
    chat["my_role"] = my_role
    return chat


@frappe.whitelist()
def add_participant(chat_name, user_email):
    """Add a participant to a group chat. Admin-only."""
    _assert_participant(chat_name)
    _assert_admin(chat_name)

    chat_type = frappe.db.get_value("Sajeelo Chat", chat_name, "chat_type")
    if chat_type != "Group":
        frappe.throw("Can only add participants to group chats.")

    if not frappe.db.exists("User", user_email):
        frappe.throw(f"User {user_email} does not exist.")

    if frappe.db.exists(
        "Sajeelo Chat Participant",
        {"parent": chat_name, "participant_user": user_email},
    ):
        frappe.throw(f"{_get_full_name(user_email)} is already in this chat.")

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)
    chat_doc.append("participants", {
        "participant_user": user_email,
        "participant_role": "Member",
    })

    adder = _get_full_name(frappe.session.user)
    added = _get_full_name(user_email)
    _add_system_message(chat_doc, f"{adder} added {added}")

    chat_doc.save(ignore_permissions=True)
    frappe.db.commit()

    _publish_to_chat(
        chat_name,
        "sajeelo_chat_participant_change",
        {"chat_name": chat_name, "action": "added", "user": user_email,
         "user_name": added},
    )

    return {"status": "ok", "member_count": len(chat_doc.participants)}


@frappe.whitelist()
def remove_participant(chat_name, user_email):
    """Remove a participant from a group chat. Admin-only."""
    _assert_participant(chat_name)
    _assert_admin(chat_name)

    chat_type = frappe.db.get_value("Sajeelo Chat", chat_name, "chat_type")
    if chat_type != "Group":
        frappe.throw("Can only remove participants from group chats.")

    if user_email == frappe.session.user:
        frappe.throw("Use 'Leave Chat' to remove yourself.")

    participant = frappe.db.get_value(
        "Sajeelo Chat Participant",
        {"parent": chat_name, "participant_user": user_email},
        ["name", "participant_role"],
        as_dict=True,
    )
    if not participant:
        frappe.throw(f"{user_email} is not in this chat.")

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)

    chat_doc.participants = [
        p for p in chat_doc.participants if p.participant_user != user_email
    ]

    remover = _get_full_name(frappe.session.user)
    removed = _get_full_name(user_email)
    _add_system_message(chat_doc, f"{remover} removed {removed}")

    chat_doc.save(ignore_permissions=True)
    frappe.db.commit()

    frappe.publish_realtime(
        "sajeelo_chat_removed",
        {"chat_name": chat_name},
        user=user_email,
    )

    _publish_to_chat(
        chat_name,
        "sajeelo_chat_participant_change",
        {"chat_name": chat_name, "action": "removed", "user": user_email,
         "user_name": removed},
    )

    return {"status": "ok", "member_count": len(chat_doc.participants)}


@frappe.whitelist()
def leave_chat(chat_name):
    """Leave a group chat. If last admin, promote the oldest member first."""
    _assert_participant(chat_name)

    chat_type = frappe.db.get_value("Sajeelo Chat", chat_name, "chat_type")
    if chat_type != "Group":
        frappe.throw("Cannot leave a direct chat.")

    user = frappe.session.user
    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)

    my_role = None
    for p in chat_doc.participants:
        if p.participant_user == user:
            my_role = p.participant_role
            break

    if my_role == "Admin":
        admin_count = sum(
            1 for p in chat_doc.participants if p.participant_role == "Admin"
        )
        if admin_count == 1 and len(chat_doc.participants) > 1:
            for p in chat_doc.participants:
                if p.participant_user != user and p.participant_role == "Member":
                    p.participant_role = "Admin"
                    promoted = _get_full_name(p.participant_user)
                    _add_system_message(
                        chat_doc, f"{promoted} is now an admin"
                    )
                    break

    chat_doc.participants = [
        p for p in chat_doc.participants if p.participant_user != user
    ]

    leaver = _get_full_name(user)
    _add_system_message(chat_doc, f"{leaver} left the group")

    if not chat_doc.participants:
        chat_doc.is_archived = 1

    chat_doc.save(ignore_permissions=True)
    frappe.db.commit()

    _publish_to_chat(
        chat_name,
        "sajeelo_chat_participant_change",
        {"chat_name": chat_name, "action": "left", "user": user,
         "user_name": leaver},
    )

    return {"status": "ok"}


@frappe.whitelist()
def update_chat_info(chat_name, chat_title=None, chat_description=None):
    """Update group chat title or description. Admin-only."""
    _assert_participant(chat_name)
    _assert_admin(chat_name)

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)

    if chat_doc.chat_type != "Group":
        frappe.throw("Can only edit group chat info.")

    updater = _get_full_name(frappe.session.user)
    changed = False

    if chat_title and chat_title != chat_doc.chat_title:
        old_title = chat_doc.chat_title
        chat_doc.chat_title = chat_title
        _add_system_message(
            chat_doc,
            f'{updater} changed the group name from "{old_title}" to "{chat_title}"',
        )
        changed = True

    if chat_description is not None and chat_description != chat_doc.chat_description:
        chat_doc.chat_description = chat_description
        if not changed:
            _add_system_message(chat_doc, f"{updater} updated the group description")
        changed = True

    if changed:
        chat_doc.save(ignore_permissions=True)
        frappe.db.commit()

        _publish_to_chat(
            chat_name,
            "sajeelo_chat_participant_change",
            {"chat_name": chat_name, "action": "info_updated",
             "chat_title": chat_doc.chat_title},
        )

    return {
        "status": "ok",
        "chat_title": chat_doc.chat_title,
        "chat_description": chat_doc.chat_description,
    }


@frappe.whitelist()
def toggle_mute(chat_name):
    """Toggle the muted state for the current user's participation."""
    _assert_participant(chat_name)
    user = frappe.session.user

    current = frappe.db.get_value(
        "Sajeelo Chat Participant",
        {"parent": chat_name, "participant_user": user},
        "is_muted",
    )
    new_val = 0 if current else 1

    frappe.db.sql(
        """UPDATE `tabSajeelo Chat Participant`
           SET is_muted = %s
           WHERE parent = %s AND participant_user = %s""",
        (new_val, chat_name, user),
    )
    frappe.db.commit()

    return {"status": "ok", "is_muted": new_val}


@frappe.whitelist()
def promote_participant(chat_name, user_email):
    """Promote a Member to Admin. Admin-only."""
    _assert_participant(chat_name)
    _assert_admin(chat_name)

    participant = frappe.db.get_value(
        "Sajeelo Chat Participant",
        {"parent": chat_name, "participant_user": user_email},
        ["name", "participant_role"],
        as_dict=True,
    )
    if not participant:
        frappe.throw(f"{user_email} is not in this chat.")
    if participant.participant_role == "Admin":
        frappe.throw(f"{_get_full_name(user_email)} is already an admin.")

    frappe.db.set_value(
        "Sajeelo Chat Participant", participant.name,
        "participant_role", "Admin",
    )

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)
    promoted = _get_full_name(user_email)
    _add_system_message(chat_doc, f"{promoted} is now an admin")
    chat_doc.save(ignore_permissions=True)
    frappe.db.commit()

    _publish_to_chat(
        chat_name,
        "sajeelo_chat_participant_change",
        {"chat_name": chat_name, "action": "promoted", "user": user_email,
         "user_name": promoted},
    )

    return {"status": "ok"}
