from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from sajeelo_customizations.api.studio_engine import (
	get_session_doc,
	run_plan_generation,
	run_schema_generation,
	run_revision,
	run_partial_revision,
	run_execution,
	restore_version_data,
)


def _validate_doctype_permission() -> None:
	if not frappe.has_permission("DocType", ptype="write"):
		frappe.throw(_("You are not allowed to modify DocTypes."), frappe.PermissionError)


@frappe.whitelist()
def get_sessions() -> list[dict[str, Any]]:
	filters = {}
	if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
		filters["user"] = frappe.session.user

	return frappe.get_all(
		"AI DocType Session",
		filters=filters,
		fields=[
			"name", "session_title", "user", "status", "current_phase",
			"target_doctype_name", "modified", "started_on",
		],
		order_by="modified desc",
		limit_page_length=50,
	)


@frappe.whitelist()
def get_session(session_name: str) -> dict[str, Any]:
	doc = get_session_doc(session_name)

	messages = []
	for msg in doc.messages:
		messages.append({
			"role": msg.role,
			"message_text": msg.message_text or "",
			"message_html": msg.message_html or "",
			"timestamp": str(msg.timestamp) if msg.timestamp else "",
		})

	plan = None
	schema = None
	if doc.current_plan_json:
		try:
			plan = json.loads(doc.current_plan_json)
		except (json.JSONDecodeError, TypeError):
			pass
	if doc.current_schema_json:
		try:
			schema = json.loads(doc.current_schema_json)
		except (json.JSONDecodeError, TypeError):
			pass

	versions = frappe.get_all(
		"AI DocType Version",
		filters={"session": doc.name},
		fields=["name", "version_no", "phase", "status", "applied_by", "applied_on"],
		order_by="version_no desc",
	)

	auto_created = None
	if doc.auto_created_json:
		try:
			auto_created = json.loads(doc.auto_created_json)
		except (json.JSONDecodeError, TypeError):
			pass

	return {
		"name": doc.name,
		"session_title": doc.session_title,
		"user": doc.user,
		"status": doc.status,
		"current_phase": doc.current_phase,
		"source_prompt": doc.source_prompt,
		"target_doctype_name": doc.target_doctype_name,
		"target_module": doc.target_module,
		"plan": plan,
		"schema": schema,
		"messages": messages,
		"versions": versions,
		"auto_created": auto_created,
		"latest_error": doc.latest_error,
		"started_on": str(doc.started_on) if doc.started_on else "",
		"completed_on": str(doc.completed_on) if doc.completed_on else "",
	}


@frappe.whitelist()
def create_session(prompt: str, doctype_name: str | None = None) -> dict[str, Any]:
	if not prompt or not prompt.strip():
		frappe.throw(_("Please describe the DocType use case first."))

	_validate_doctype_permission()

	title = prompt.strip()[:100]
	if len(prompt.strip()) > 100:
		title += "..."

	session = frappe.get_doc({
		"doctype": "AI DocType Session",
		"session_title": title,
		"source_prompt": prompt.strip(),
		"target_doctype_name": (doctype_name or "").strip() or None,
		"status": "Draft",
		"current_phase": "initial",
	})
	session.insert(ignore_permissions=True)
	frappe.db.commit()

	result = run_plan_generation(session)
	session.reload()

	return {
		"session_name": session.name,
		"plan": result.get("plan"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def revise(session_name: str, user_message: str) -> dict[str, Any]:
	if not user_message or not user_message.strip():
		frappe.throw(_("Please provide your revision request."))

	_validate_doctype_permission()
	session = get_session_doc(session_name)

	result = run_revision(session, user_message.strip())
	session.reload()

	return {
		"plan": result.get("plan"),
		"schema": result.get("schema"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def partial_revise(session_name: str, target: str, instruction: str) -> dict[str, Any]:
	if not instruction or not instruction.strip():
		frappe.throw(_("Please describe what to change."))
	if not target:
		frappe.throw(_("Please specify which section to regenerate."))

	_validate_doctype_permission()
	session = get_session_doc(session_name)

	if session.current_phase != "schema":
		frappe.throw(_("Partial revision is only available during schema review."))

	result = run_partial_revision(session, target.strip(), instruction.strip())
	session.reload()

	return {
		"schema": result.get("schema"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def confirm_plan(session_name: str) -> dict[str, Any]:
	_validate_doctype_permission()
	session = get_session_doc(session_name)

	if session.current_phase != "plan":
		frappe.throw(_("Session is not in the plan phase."))

	result = run_schema_generation(session)
	session.reload()

	return {
		"schema": result.get("schema"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def execute(session_name: str) -> dict[str, Any]:
	_validate_doctype_permission()
	session = get_session_doc(session_name)

	if session.current_phase != "schema":
		frappe.throw(_("Session must be in schema phase to execute."))

	result = run_execution(session)
	session.reload()

	return {
		"success": result.get("success", False),
		"doctype_name": result.get("doctype_name"),
		"auto_created": result.get("auto_created"),
		"errors": result.get("errors"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def get_versions(session_name: str) -> list[dict[str, Any]]:
	session = get_session_doc(session_name)
	return frappe.get_all(
		"AI DocType Version",
		filters={"session": session.name},
		fields=["name", "version_no", "phase", "status", "applied_by", "applied_on", "creation"],
		order_by="version_no desc",
	)


@frappe.whitelist()
def restore_version(session_name: str, version_name: str) -> dict[str, Any]:
	_validate_doctype_permission()
	session = get_session_doc(session_name)

	result = restore_version_data(session, version_name)
	session.reload()

	return {
		"plan": result.get("plan"),
		"schema": result.get("schema"),
		"phase": result.get("phase"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def delete_session(session_name: str) -> dict[str, Any]:
	session = get_session_doc(session_name)

	frappe.db.delete("AI DocType Build Log", {"session": session.name})
	frappe.db.delete("AI DocType Version", {"session": session.name})
	frappe.delete_doc("AI DocType Session", session.name, ignore_permissions=True, force=True)
	frappe.db.commit()

	return {"deleted": session_name}


def _session_summary(session) -> dict[str, Any]:
	return {
		"name": session.name,
		"session_title": session.session_title,
		"status": session.status,
		"current_phase": session.current_phase,
		"target_doctype_name": session.target_doctype_name,
		"target_module": session.target_module,
		"started_on": str(session.started_on) if session.started_on else "",
		"completed_on": str(session.completed_on) if session.completed_on else "",
	}
