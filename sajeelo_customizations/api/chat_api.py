import json
import frappe
from frappe.utils.data import now_datetime


def _assert_participant(chat_name, user=None):
    """Raise PermissionError if the user is not a participant of the chat."""
    user = user or frappe.session.user
    if not frappe.db.exists("Sajeelo Chat Participant", {"parent": chat_name, "participant_user": user}):
        frappe.throw("You are not a participant of this chat", frappe.PermissionError)


def _get_full_name(user_email):
    return frappe.get_cached_value("User", user_email, "full_name") or user_email


@frappe.whitelist()
def get_user_chats():
    user = frappe.session.user

    chat_names = frappe.get_all(
        "Sajeelo Chat Participant",
        filters={"participant_user": user},
        fields=["parent as chat_name"],
    )

    if not chat_names:
        return {"chats": [], "total_unread": 0}

    names = [cp.chat_name for cp in chat_names]

    chats = frappe.get_all(
        "Sajeelo Chat",
        filters={"name": ["in", names], "is_archived": 0},
        fields=["name", "chat_title", "chat_type", "last_message_preview", "last_message_at"],
        order_by="last_message_at desc",
    )

    total_unread = 0
    for chat in chats:
        unread = frappe.db.count("Sajeelo Chat Message", filters={
            "parent": chat.name,
            "sender": ["!=", user],
            "is_seen": 0,
        })
        chat["unread_count"] = unread
        total_unread += unread

    return {"chats": chats, "total_unread": total_unread}


@frappe.whitelist()
def get_chat_messages(chat_name):
    _assert_participant(chat_name)

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)
    messages = []

    for msg in chat_doc.messages:
        messages.append({
            "name": msg.name,
            "sender": msg.sender,
            "sender_name": _get_full_name(msg.sender),
            "content": msg.content,
            "sent_at": str(msg.sent_at or msg.creation),
            "is_seen": msg.is_seen,
            "seen_at": str(msg.seen_at) if msg.seen_at else None,
        })

    messages = sorted(messages, key=lambda x: x["sent_at"])
    return messages


@frappe.whitelist()
def send_chat_message(chat_name, content):
    _assert_participant(chat_name)

    chat_doc = frappe.get_doc("Sajeelo Chat", chat_name)

    chat_doc.append("messages", {
        "sender": frappe.session.user,
        "content": content,
        "message_type": "Text",
        "sent_at": now_datetime(),
        "is_seen": 0,
    })

    preview = (content[:140] + "...") if len(content) > 140 else content
    chat_doc.last_message_preview = preview
    chat_doc.last_message_at = now_datetime()
    chat_doc.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "sender": frappe.session.user,
        "sender_name": _get_full_name(frappe.session.user),
        "content": content,
        "sent_at": str(now_datetime()),
        "is_seen": 0,
    }


@frappe.whitelist()
def mark_messages_as_seen(chat_name):
    _assert_participant(chat_name)

    user = frappe.session.user
    now = now_datetime()

    frappe.db.sql("""
        UPDATE `tabSajeelo Chat Message`
        SET is_seen = 1, seen_at = %s
        WHERE parent = %s
          AND sender != %s
          AND is_seen = 0
    """, (now, chat_name, user))

    frappe.db.sql("""
        UPDATE `tabSajeelo Chat Participant`
        SET last_read_at = %s
        WHERE parent = %s
          AND participant_user = %s
    """, (now, chat_name, user))

    frappe.db.commit()
    return {"status": "ok"}


@frappe.whitelist()
def create_chat(chat_title, chat_type="Direct", participants=None):
    user = frappe.session.user

    if participants and isinstance(participants, str):
        participants = json.loads(participants)

    if not participants:
        participants = []

    all_participants = list({user} | set(participants))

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
    frappe.db.commit()

    return {
        "name": chat_doc.name,
        "chat_title": chat_doc.chat_title,
        "chat_type": chat_doc.chat_type,
    }
