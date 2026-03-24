from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from sajeelo_customizations.api.studio_engine import (
	get_session_doc,
	run_clarification,
	run_plan_generation,
	run_variant_plan_generation,
	run_schema_generation,
	run_revision,
	run_partial_revision,
	run_execution,
	restore_version_data,
	add_message,
	get_conversation_history,
	set_conversation_history,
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

	clarification = None
	if doc.clarification_json:
		try:
			clarification = json.loads(doc.clarification_json)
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
		"include_workflow": doc.include_workflow,
		"plan": plan,
		"schema": schema,
		"clarification": clarification,
		"messages": messages,
		"versions": versions,
		"auto_created": auto_created,
		"latest_error": doc.latest_error,
		"started_on": str(doc.started_on) if doc.started_on else "",
		"completed_on": str(doc.completed_on) if doc.completed_on else "",
	}


@frappe.whitelist()
def create_session(
	prompt: str,
	doctype_name: str | None = None,
	include_workflow: int | str = 0,
) -> dict[str, Any]:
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
		"include_workflow": int(include_workflow),
	})
	session.insert(ignore_permissions=True)
	frappe.db.commit()

	result = run_clarification(session)
	session.reload()

	return {
		"session_name": session.name,
		"questions": result.get("questions"),
		"session": _session_summary(session),
	}


@frappe.whitelist()
def submit_clarification(
	session_name: str, answers: str, generate_variants: bool = False
) -> dict[str, Any]:
	_validate_doctype_permission()
	session = get_session_doc(session_name)

	if session.current_phase != "clarifying":
		frappe.throw(_("Session is not in the clarification phase."))

	answers_list = json.loads(answers) if isinstance(answers, str) else answers

	clarification = json.loads(session.clarification_json or "{}")
	questions = clarification.get("questions", [])
	clarification["answers"] = answers_list
	session.clarification_json = json.dumps(clarification, ensure_ascii=False)

	enriched_parts = [session.source_prompt.strip()]
	enriched_parts.append("\n\nAdditional details from clarification:")
	for ans in answers_list:
		q_id = ans.get("id", "")
		answer_text = ans.get("answer", "").strip()
		question_text = ""
		for q in questions:
			if q.get("id") == q_id:
				question_text = q.get("question", "")
				break
		if question_text and answer_text:
			enriched_parts.append(f"Q: {question_text}\nA: {answer_text}")

	session.source_prompt = "\n".join(enriched_parts)

	answers_display = ""
	for ans in answers_list:
		answer_text = ans.get("answer", "").strip()
		if answer_text:
			q_id = ans.get("id", "")
			for q in questions:
				if q.get("id") == q_id:
					answers_display += f"**{q.get('question', '')}**\n{answer_text}\n\n"
					break

	add_message(session, "user", answers_display.strip() or "Answers submitted")

	conv = get_conversation_history(session)
	conv.append({"role": "user", "content": answers_display.strip() or "Answers submitted"})
	set_conversation_history(session, conv)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	generate_variants = frappe.parse_json(generate_variants) if isinstance(generate_variants, str) else generate_variants
	if generate_variants:
		result = run_variant_plan_generation(session)
		session.reload()
		return {
			"variants": result.get("variants"),
			"session_name": session.name,
			"session": _session_summary(session),
		}
	else:
		result = run_plan_generation(session)
		session.reload()
		return {
			"plan": result.get("plan"),
			"session_name": session.name,
			"session": _session_summary(session),
		}


@frappe.whitelist()
def select_variant(session_name: str, variant_index: int) -> dict[str, Any]:
	_validate_doctype_permission()
	session = get_session_doc(session_name)

	if session.current_phase != "plan":
		frappe.throw(_("Session is not in the plan phase."))

	plan_data = json.loads(session.current_plan_json or "{}")
	variants = plan_data.get("variants", [])

	variant_index = int(variant_index)
	if variant_index < 0 or variant_index >= len(variants):
		frappe.throw(_("Invalid variant index."))

	chosen = variants[variant_index]
	plan = chosen.get("plan", chosen)
	level = chosen.get("level", "unknown")

	session.current_plan_json = json.dumps(plan, ensure_ascii=False)

	ai_doctype_name = (plan.get("doctype_name") or "").strip()
	if ai_doctype_name:
		session.target_doctype_name = ai_doctype_name

	summary = plan.get("summary", "")
	add_message(session, "system", f"Selected the {level} variant.")
	add_message(session, "assistant", summary)

	conv = get_conversation_history(session)
	conv.append({"role": "user", "content": f"I choose the {level} variant."})
	conv.append({"role": "assistant", "content": summary})
	set_conversation_history(session, conv)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	from sajeelo_customizations.api.studio_engine import create_version
	create_version(session, "plan", plan)
	frappe.db.commit()

	return {
		"plan": plan,
		"level": level,
		"session_name": session.name,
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
		"include_workflow": session.include_workflow,
		"started_on": str(session.started_on) if session.started_on else "",
		"completed_on": str(session.completed_on) if session.completed_on else "",
	}
