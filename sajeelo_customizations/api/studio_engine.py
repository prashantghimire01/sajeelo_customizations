from __future__ import annotations

import json
import time
from typing import Any

import frappe
from frappe import _
from frappe.utils import now_datetime

from sajeelo_customizations.api.doctype_ai import (
	_gather_system_catalog,
	_get_doctype_details,
	_gather_system_roles,
	_get_role_permission_details,
	_resolve_at_references,
	_call_openai_chat,
	_sanitize_blueprint,
	_ensure_module_exists,
	PASS1_SYSTEM_PROMPT,
	PASS1_WORKFLOW_ADDENDUM,
	PASS2_SYSTEM_PROMPT,
	WORKFLOW_SCHEMA_ADDENDUM,
	WORKFLOW_DISABLED_NOTE,
	REVISION_PLAN_PROMPT,
	REVISION_SCHEMA_PROMPT,
	CLARIFICATION_PROMPT,
	VARIANT_PLAN_PROMPT,
	BRANDING_INSTRUCTION,
	MAX_REFERENCE_DOCTYPES,
)

PARTIAL_REVISION_PROMPT = (
	"You are modifying a SPECIFIC SECTION of a DocType schema. "
	"Do NOT change anything outside the targeted section.\n\n"
	"You are given:\n"
	"1. The complete current schema (for context -- do not modify untargeted parts)\n"
	"2. Which section to modify (target)\n"
	"3. The user's instruction\n\n"
	"Rules:\n"
	"- Only return the fields array for the targeted section\n"
	"- fieldnames must be snake_case, unique, no reserved names\n"
	"- NEVER use system-reserved fieldnames: name, owner, creation, modified, modified_by, "
	"docstatus, idx, parent, parenttype, parentfield, doctype, _user_tags, _comments, "
	"_assign, _liked_by\n"
	"- Labels must not contain '&' or '/' characters — use 'and' or 'or' instead\n"
	"- Include layout fields (Section Break, Column Break) for good structure\n"
	"- For Link/Table fields, options must reference existing DocTypes from the schema context\n"
	"- Preserve DocType settings (title_field, search_fields, etc.) unless changes require updates\n"
	"- Keep the result production-ready\n\n"
	"If target is 'workflow', return the full workflow object instead of fields:\n"
	'{"workflow": {...}, "summary": "what changed"}\n\n'
	"Otherwise return:\n"
	'{"fields": [...], "summary": "what changed"}'
) + BRANDING_INSTRUCTION


# ─── Session Helpers ──────────────────────────────────────────────────────────


def get_session_doc(session_name: str) -> Any:
	doc = frappe.get_doc("AI DocType Session", session_name)
	if doc.user != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw(_("You do not have access to this session."), frappe.PermissionError)
	return doc


def add_message(session, role: str, text: str, html: str = "") -> None:
	session.append("messages", {
		"role": role,
		"message_text": text or "",
		"message_html": html or "",
		"timestamp": now_datetime(),
	})


def get_conversation_history(session) -> list[dict[str, str]]:
	raw = session.conversation_history_json
	if not raw:
		return []
	try:
		return json.loads(raw)
	except (json.JSONDecodeError, TypeError):
		return []


def set_conversation_history(session, history: list[dict[str, str]]) -> None:
	session.conversation_history_json = json.dumps(history, ensure_ascii=False)


# ─── Versioning ───────────────────────────────────────────────────────────────


def create_version(session, phase: str, data: Any) -> Any:
	last_version = frappe.db.get_value(
		"AI DocType Version",
		{"session": session.name},
		"version_no",
		order_by="version_no desc",
	)
	version_no = (last_version or 0) + 1

	frappe.db.sql(
		"""UPDATE `tabAI DocType Version`
		   SET status = 'Superseded'
		   WHERE session = %s AND phase = %s AND status = 'Draft'""",
		(session.name, phase),
	)

	data_str = json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data
	version = frappe.get_doc({
		"doctype": "AI DocType Version",
		"session": session.name,
		"version_no": version_no,
		"phase": phase,
		"data_json": data_str,
		"status": "Draft",
	})
	version.insert(ignore_permissions=True)
	return version


# ─── Build Logging ────────────────────────────────────────────────────────────


def log_build_step(
	session,
	version=None,
	stage: str = "",
	status: str = "Started",
	details: str = "",
	payload: Any = None,
	duration_ms: int = 0,
) -> Any:
	payload_str = ""
	if payload is not None:
		try:
			payload_str = json.dumps(payload, ensure_ascii=False)
		except (TypeError, ValueError):
			payload_str = str(payload)

	log = frappe.get_doc({
		"doctype": "AI DocType Build Log",
		"session": session.name,
		"version": version.name if version else None,
		"stage": stage,
		"status": status,
		"details": (details or "")[:65535],
		"payload_json": payload_str,
		"duration_ms": duration_ms,
		"timestamp": now_datetime(),
	})
	log.insert(ignore_permissions=True)
	return log


# ─── Pipeline: Clarification ──────────────────────────────────────────────────


def run_clarification(session) -> dict[str, Any]:
	prompt = session.source_prompt or ""

	session.status = "Clarifying"
	session.current_phase = "clarifying"
	session.save(ignore_permissions=True)
	frappe.db.commit()

	t0 = time.time()
	catalog = _gather_system_catalog()
	module_names = list(catalog.keys())
	duration_ctx = int((time.time() - t0) * 1000)
	log_build_step(session, stage="context_build", status="Success",
	               details=f"Catalog summary built ({len(module_names)} modules)",
	               duration_ms=duration_ctx)

	user_content = (
		f"User's requirement:\n{prompt.strip()}\n\n"
		f"Available modules in the system: {', '.join(module_names[:50])}"
	)

	messages = [
		{"role": "system", "content": CLARIFICATION_PROMPT},
		{"role": "user", "content": user_content},
	]

	t0 = time.time()
	try:
		result = _call_openai_chat(messages)
	except Exception:
		duration_ai = int((time.time() - t0) * 1000)
		log_build_step(session, stage="ai_generate", status="Failed",
		               details=frappe.get_traceback(), duration_ms=duration_ai)
		session.status = "Failed"
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("Unable to generate clarifying questions. Please try again."))

	duration_ai = int((time.time() - t0) * 1000)
	questions = result.get("questions", [])

	log_build_step(session, stage="ai_generate", status="Success",
	               details=f"Generated {len(questions)} clarifying questions",
	               payload=result, duration_ms=duration_ai)

	session.clarification_json = json.dumps({"questions": questions}, ensure_ascii=False)

	add_message(session, "user", prompt.strip())
	questions_text = "Before I generate the plan, I have a few questions to better understand your requirements:"
	for i, q in enumerate(questions):
		questions_text += f"\n{i + 1}. {q.get('question', '')}"
		hint = q.get("hint", "")
		if hint:
			questions_text += f" ({hint})"
	add_message(session, "assistant", questions_text)

	conv = [
		{"role": "user", "content": prompt.strip()},
		{"role": "assistant", "content": questions_text},
	]
	set_conversation_history(session, conv)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	return {"questions": questions, "session_name": session.name}


# ─── Pipeline: Plan Generation ────────────────────────────────────────────────


def run_plan_generation(session) -> dict[str, Any]:
	prompt = session.source_prompt or ""
	doctype_name = (session.target_doctype_name or "").strip()

	session.status = "Planning"
	session.current_phase = "plan"
	session.save(ignore_permissions=True)
	frappe.db.commit()

	t0 = time.time()
	catalog = _gather_system_catalog()
	catalog_json = json.dumps(catalog, ensure_ascii=False)
	duration_ctx = int((time.time() - t0) * 1000)
	log_build_step(session, stage="context_build", status="Success",
	               details=f"Catalog built with {len(catalog)} modules",
	               duration_ms=duration_ctx)

	name_instruction = doctype_name if doctype_name else "(suggest an appropriate name based on the use case)"
	user_content = (
		f"DocType name: {name_instruction}\n"
		f"Is Child Table (istable): False\n"
		f"Use case:\n{prompt.strip()}\n\n"
		f"System Catalog (all existing modules and their DocTypes):\n{catalog_json}"
	)

	include_wf = bool(session.include_workflow)
	system_prompt = PASS1_SYSTEM_PROMPT
	if include_wf:
		roles = _gather_system_roles()
		roles_json = json.dumps(roles, ensure_ascii=False)
		user_content += f"\n\nAvailable System Roles:\n{roles_json}"
		system_prompt = system_prompt + PASS1_WORKFLOW_ADDENDUM

	messages = [
		{"role": "system", "content": system_prompt},
		{"role": "user", "content": user_content},
	]

	t0 = time.time()
	try:
		result = _call_openai_chat(messages)
	except Exception:
		duration_ai = int((time.time() - t0) * 1000)
		log_build_step(session, stage="ai_generate", status="Failed",
		               details=frappe.get_traceback(), duration_ms=duration_ai)
		session.status = "Failed"
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("Unable to generate plan from AI right now. Please try again."))

	duration_ai = int((time.time() - t0) * 1000)
	plan = result.get("plan", result)
	summary = plan.get("summary", "")

	log_build_step(session, stage="ai_generate", status="Success",
	               details="Plan generated", payload=plan, duration_ms=duration_ai)

	ai_doctype_name = (plan.get("doctype_name") or "").strip()
	if ai_doctype_name:
		session.target_doctype_name = ai_doctype_name

	session.current_plan_json = json.dumps(plan, ensure_ascii=False)
	session.status = "Planned"

	conv = get_conversation_history(session)
	if not conv:
		conv = [{"role": "user", "content": prompt.strip()}]
	conv.append({"role": "assistant", "content": summary})
	set_conversation_history(session, conv)

	add_message(session, "assistant", summary)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	version = create_version(session, "plan", plan)
	frappe.db.commit()

	return {"plan": plan, "session_name": session.name}


# ─── Pipeline: Variant Plan Generation ───────────────────────────────────────


def run_variant_plan_generation(session) -> dict[str, Any]:
	prompt = session.source_prompt or ""
	doctype_name = (session.target_doctype_name or "").strip()

	session.status = "Planning"
	session.current_phase = "plan"
	session.save(ignore_permissions=True)
	frappe.db.commit()

	t0 = time.time()
	catalog = _gather_system_catalog()
	catalog_json = json.dumps(catalog, ensure_ascii=False)
	duration_ctx = int((time.time() - t0) * 1000)
	log_build_step(session, stage="context_build", status="Success",
	               details=f"Catalog built with {len(catalog)} modules (variants)",
	               duration_ms=duration_ctx)

	name_instruction = doctype_name if doctype_name else "(suggest an appropriate name based on the use case)"
	user_content = (
		f"DocType name: {name_instruction}\n"
		f"Is Child Table (istable): False\n"
		f"Use case:\n{prompt.strip()}\n\n"
		f"System Catalog (all existing modules and their DocTypes):\n{catalog_json}"
	)

	include_wf = bool(session.include_workflow)
	variant_prompt = VARIANT_PLAN_PROMPT
	if include_wf:
		roles = _gather_system_roles()
		roles_json = json.dumps(roles, ensure_ascii=False)
		user_content += f"\n\nAvailable System Roles:\n{roles_json}"
		variant_prompt = variant_prompt + PASS1_WORKFLOW_ADDENDUM

	messages = [
		{"role": "system", "content": variant_prompt},
		{"role": "user", "content": user_content},
	]

	t0 = time.time()
	try:
		result = _call_openai_chat(messages)
	except Exception:
		duration_ai = int((time.time() - t0) * 1000)
		log_build_step(session, stage="ai_generate", status="Failed",
		               details=frappe.get_traceback(), duration_ms=duration_ai)
		session.status = "Failed"
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("Unable to generate plan variants from AI right now. Please try again."))

	duration_ai = int((time.time() - t0) * 1000)
	variants = result.get("variants", [])

	log_build_step(session, stage="ai_generate", status="Success",
	               details=f"Generated {len(variants)} plan variants",
	               payload=result, duration_ms=duration_ai)

	session.current_plan_json = json.dumps({"variants": variants}, ensure_ascii=False)
	session.status = "Planned"

	summary = "I've generated 3 plan variants for you to choose from: Basic, Intermediate, and Advanced."
	conv = get_conversation_history(session)
	if not conv:
		conv = [{"role": "user", "content": prompt.strip()}]
	conv.append({"role": "assistant", "content": summary})
	set_conversation_history(session, conv)

	add_message(session, "assistant", summary)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	version = create_version(session, "plan", {"variants": variants})
	frappe.db.commit()

	return {"variants": variants, "session_name": session.name}


# ─── Pipeline: Schema Generation ──────────────────────────────────────────────


def run_schema_generation(session) -> dict[str, Any]:
	plan = json.loads(session.current_plan_json or "{}")
	conv = get_conversation_history(session)

	session.status = "Generating"
	session.current_phase = "schema"
	session.save(ignore_permissions=True)
	frappe.db.commit()

	ref_names = [r["name"] for r in (plan.get("referenced_doctypes") or [])][:MAX_REFERENCE_DOCTYPES]
	details = _get_doctype_details(ref_names)
	details_json = json.dumps(details, ensure_ascii=False)

	include_wf = bool(session.include_workflow)
	system_content = (
		f"{PASS2_SYSTEM_PROMPT}\n\n"
		f"Detailed reference DocType metadata:\n{details_json}"
	)

	if include_wf:
		ref_roles = [r["name"] for r in (plan.get("referenced_roles") or [])][:10]
		system_content += WORKFLOW_SCHEMA_ADDENDUM
		if ref_roles:
			role_details = _get_role_permission_details(ref_roles)
			role_details_json = json.dumps(role_details, ensure_ascii=False)
			system_content += f"\n\nDetailed role permission data for workflow design:\n{role_details_json}"
	else:
		system_content += WORKFLOW_DISABLED_NOTE

	ai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
	for msg in conv:
		ai_messages.append({"role": msg["role"], "content": msg["content"]})
	ai_messages.append({
		"role": "user",
		"content": (
			"Generate the complete schema based on this confirmed plan:\n"
			f"{json.dumps(plan, ensure_ascii=False)}"
		),
	})

	t0 = time.time()
	try:
		result = _call_openai_chat(ai_messages)
	except Exception:
		duration_ai = int((time.time() - t0) * 1000)
		log_build_step(session, stage="ai_generate", status="Failed",
		               details=frappe.get_traceback(), duration_ms=duration_ai)
		session.status = "Planned"
		session.current_phase = "plan"
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("Unable to generate schema from AI right now. Please try again."))

	duration_ai = int((time.time() - t0) * 1000)
	schema = result.get("schema", result)
	workflow = result.get("workflow")
	if workflow:
		schema["workflow"] = workflow
	summary = schema.get("summary", "")

	log_build_step(session, stage="ai_generate", status="Success",
	               details="Schema generated", payload=schema, duration_ms=duration_ai)

	schema_dt_name = (schema.get("main_doctype", {}).get("name") or "").strip()
	if schema_dt_name:
		session.target_doctype_name = schema_dt_name

	session.current_schema_json = json.dumps(schema, ensure_ascii=False)
	session.status = "Generated"

	conv.append({"role": "user", "content": "Plan confirmed. Generate the complete schema."})
	conv.append({"role": "assistant", "content": summary})
	set_conversation_history(session, conv)

	add_message(session, "system", "Plan confirmed — generating schema...")
	add_message(session, "assistant", summary)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	version = create_version(session, "schema", schema)
	frappe.db.commit()

	return {"schema": schema, "session_name": session.name}


# ─── Pipeline: Revision ───────────────────────────────────────────────────────


def run_revision(session, user_message: str) -> dict[str, Any]:
	phase = session.current_phase
	conv = get_conversation_history(session)

	if phase == "plan":
		data = json.loads(session.current_plan_json or "{}")
		catalog = _gather_system_catalog()
		system_content = (
			f"{REVISION_PLAN_PROMPT}\n\n"
			f"System Catalog:\n{json.dumps(catalog, ensure_ascii=False)}\n\n"
			f"Current Plan:\n{json.dumps(data, ensure_ascii=False)}"
		)
	else:
		data = json.loads(session.current_schema_json or "{}")
		system_content = (
			f"{REVISION_SCHEMA_PROMPT}\n\n"
			f"Current Schema:\n{json.dumps(data, ensure_ascii=False)}"
		)

	enriched_message, refs = _resolve_at_references(user_message.strip())
	ref_context = ""
	if refs:
		ref_context = f"\n\nReferenced DocType details:\n{json.dumps(refs, ensure_ascii=False)}"

	ai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
	for msg in conv:
		ai_messages.append({"role": msg["role"], "content": msg["content"]})
	ai_messages.append({"role": "user", "content": enriched_message + ref_context})

	t0 = time.time()
	try:
		result = _call_openai_chat(ai_messages)
	except Exception:
		duration_ai = int((time.time() - t0) * 1000)
		log_build_step(session, stage="ai_generate", status="Failed",
		               details=frappe.get_traceback(), duration_ms=duration_ai)
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("Unable to process revision right now. Please try again."))

	duration_ai = int((time.time() - t0) * 1000)

	if phase == "plan":
		updated_data = result.get("plan", result)
		session.current_plan_json = json.dumps(updated_data, ensure_ascii=False)
		revised_name = (updated_data.get("doctype_name") or "").strip()
		if revised_name:
			session.target_doctype_name = revised_name
	else:
		updated_data = result.get("schema", result)
		revised_workflow = result.get("workflow")
		if revised_workflow:
			updated_data["workflow"] = revised_workflow
		session.current_schema_json = json.dumps(updated_data, ensure_ascii=False)
		revised_name = (updated_data.get("main_doctype", {}).get("name") or "").strip()
		if revised_name:
			session.target_doctype_name = revised_name

	summary = updated_data.get("summary", "")

	log_build_step(session, stage="ai_generate", status="Success",
	               details=f"Revision ({phase})", payload=updated_data,
	               duration_ms=duration_ai)

	conv.append({"role": "user", "content": user_message.strip()})
	conv.append({"role": "assistant", "content": summary})
	set_conversation_history(session, conv)

	add_message(session, "user", user_message.strip())
	add_message(session, "assistant", summary)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	version = create_version(session, phase, updated_data)
	frappe.db.commit()

	return {phase: updated_data, "session_name": session.name}


# ─── Pipeline: Partial Revision ───────────────────────────────────────────────


def run_partial_revision(session, target: str, instruction: str) -> dict[str, Any]:
	schema = json.loads(session.current_schema_json or "{}")
	child_ref = None
	is_workflow_target = target == "workflow"

	if target == "main":
		target_fields = (schema.get("main_doctype") or {}).get("fields", [])
		target_label = "main DocType fields"
	elif target == "workflow":
		target_fields = []
		target_label = "workflow"
	elif target.startswith("child:"):
		child_name = target[len("child:"):]
		child_ref = next(
			(c for c in schema.get("child_doctypes", []) if c.get("name") == child_name),
			None,
		)
		if not child_ref:
			frappe.throw(_(f"Child table '{child_name}' not found in schema."))
		target_fields = child_ref.get("fields", [])
		target_label = f"child table '{child_name}'"
	else:
		frappe.throw(_("Invalid target format. Use 'main', 'workflow', or 'child:<name>'."))

	payload: dict[str, Any] = {
		"full_schema": schema,
		"target": target_label,
		"instruction": instruction,
	}
	if is_workflow_target:
		payload["current_workflow"] = schema.get("workflow", {})
		if session.include_workflow:
			plan = json.loads(session.current_plan_json or "{}")
			ref_roles = [r["name"] for r in (plan.get("referenced_roles") or [])][:10]
			if ref_roles:
				role_details = _get_role_permission_details(ref_roles)
				payload["role_permission_details"] = role_details
	else:
		payload["current_target_fields"] = target_fields

	ai_messages = [
		{"role": "system", "content": PARTIAL_REVISION_PROMPT},
		{
			"role": "user",
			"content": json.dumps(payload, ensure_ascii=False),
		},
	]

	t0 = time.time()
	try:
		result = _call_openai_chat(ai_messages)
	except Exception:
		duration_ai = int((time.time() - t0) * 1000)
		log_build_step(session, stage="ai_generate", status="Failed",
		               details=f"Partial revision failed: {target_label}",
		               duration_ms=duration_ai)
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("Unable to process partial revision right now. Please try again."))

	duration_ai = int((time.time() - t0) * 1000)

	if is_workflow_target:
		new_workflow = result.get("workflow", {})
		schema["workflow"] = new_workflow
	else:
		new_fields = result.get("fields", [])
		sanitized = _sanitize_blueprint({"fields": new_fields})
		if target == "main":
			schema["main_doctype"]["fields"] = sanitized.get("fields", [])
		else:
			child_ref["fields"] = sanitized.get("fields", [])

	session.current_schema_json = json.dumps(schema, ensure_ascii=False)
	summary_text = result.get("summary", "Section updated.")
	display_text = f"Regenerate {target_label}: {instruction}"

	log_build_step(session, stage="ai_generate", status="Success",
	               details=f"Partial revision: {target_label}",
	               payload={"instruction": instruction, "target": target},
	               duration_ms=duration_ai)

	conv = get_conversation_history(session)
	conv.append({"role": "user", "content": display_text})
	conv.append({"role": "assistant", "content": summary_text})
	set_conversation_history(session, conv)

	add_message(session, "user", display_text)
	add_message(session, "assistant", summary_text)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	version = create_version(session, "schema", schema)
	frappe.db.commit()

	return {"schema": schema, "session_name": session.name}


# ─── Workflow Validation ──────────────────────────────────────────────────────


def validate_workflow(schema: dict[str, Any], workflow: dict[str, Any]) -> dict[str, Any]:
	"""Validate a generated workflow against the schema and system state."""
	warnings: list[dict[str, str]] = []

	if not workflow or not workflow.get("required"):
		return {"valid": True, "warnings": []}

	states = workflow.get("states") or []
	transitions = workflow.get("transitions") or []
	state_names = {s.get("state") for s in states}
	main = schema.get("main_doctype", {})
	is_submittable = main.get("is_submittable", False)

	if not states:
		warnings.append({"stage": "workflow_validation", "message": "Workflow has no states defined"})
		return {"valid": False, "warnings": warnings}

	seen_states = set()
	for s in states:
		sname = s.get("state", "")
		if sname in seen_states:
			warnings.append({"stage": "workflow_validation", "message": f"Duplicate state: '{sname}'"})
		seen_states.add(sname)

	has_draft = any(s.get("doc_status") == 0 or s.get("doc_status") == "0" for s in states)
	if not has_draft:
		warnings.append({"stage": "workflow_validation", "message": "No state with doc_status 0 (Draft)"})

	for s in states:
		doc_status = s.get("doc_status")
		if doc_status in (1, "1") and not is_submittable:
			warnings.append({
				"stage": "workflow_validation",
				"message": f"State '{s.get('state')}' uses doc_status 1 but DocType is not submittable",
			})

		role = s.get("allow_edit", "")
		if role and not frappe.db.exists("Role", role):
			warnings.append({
				"stage": "workflow_validation",
				"message": f"Role '{role}' in state '{s.get('state')}' does not exist",
			})

	for t in transitions:
		src = t.get("state", "")
		dst = t.get("next_state", "")
		if src not in state_names:
			warnings.append({
				"stage": "workflow_validation",
				"message": f"Transition from '{src}' references non-existent state",
			})
		if dst not in state_names:
			warnings.append({
				"stage": "workflow_validation",
				"message": f"Transition to '{dst}' references non-existent state",
			})
		role = t.get("allowed", "")
		if role and not frappe.db.exists("Role", role):
			warnings.append({
				"stage": "workflow_validation",
				"message": f"Role '{role}' in transition '{t.get('action', '')}' does not exist",
			})

	if not workflow.get("workflow_state_field"):
		warnings.append({"stage": "workflow_validation", "message": "workflow_state_field is not set"})

	return {"valid": len(warnings) == 0, "warnings": warnings}


# ─── Dry-Run Validation ──────────────────────────────────────────────────────


def dry_run_validate(schema: dict[str, Any]) -> dict[str, Any]:
	warnings: list[dict[str, str]] = []
	main = schema.get("main_doctype", {})
	fields = main.get("fields", [])
	child_names = [c.get("name") for c in schema.get("child_doctypes", [])]
	fieldnames = {f.get("fieldname", "") for f in fields if f.get("fieldname")}

	for field in fields:
		ft = field.get("fieldtype", "")
		opts = field.get("options", "")
		fname = field.get("fieldname", "")

		if ft == "Link" and opts and not frappe.db.exists("DocType", opts):
			warnings.append({
				"stage": "dry_run",
				"message": f"Link target '{opts}' does not exist",
				"field": fname,
			})
		elif ft == "Table" and opts:
			if not frappe.db.exists("DocType", opts) and opts not in child_names:
				warnings.append({
					"stage": "dry_run",
					"message": f"Table target '{opts}' does not exist and is not in child_doctypes",
					"field": fname,
				})

	if not fields:
		warnings.append({"stage": "dry_run", "message": "Main DocType has no fields"})

	if main.get("is_calendar_and_gantt"):
		has_date = any(
			f.get("fieldtype") in ("Date", "Datetime")
			for f in fields
		)
		if not has_date:
			warnings.append({
				"stage": "dry_run",
				"message": "is_calendar_and_gantt is true but no Date/Datetime fields found",
			})

	title_field = main.get("title_field", "")
	if title_field and title_field not in fieldnames:
		warnings.append({
			"stage": "dry_run",
			"message": f"title_field '{title_field}' not found in fields",
		})

	search_fields = main.get("search_fields", "")
	if search_fields:
		for sf in search_fields.split(","):
			sf = sf.strip()
			if sf and sf not in fieldnames:
				warnings.append({
					"stage": "dry_run",
					"message": f"search_fields entry '{sf}' not found in fields",
				})

	image_field = main.get("image_field", "")
	if image_field:
		img_match = next((f for f in fields if f.get("fieldname") == image_field), None)
		if not img_match:
			warnings.append({
				"stage": "dry_run",
				"message": f"image_field '{image_field}' not found in fields",
			})
		elif img_match.get("fieldtype") not in ("Attach Image", "Attach"):
			warnings.append({
				"stage": "dry_run",
				"message": f"image_field '{image_field}' is not an Attach Image field",
			})

	if main.get("is_tree") and main.get("autoname") == "autoincrement":
		warnings.append({
			"stage": "dry_run",
			"message": "is_tree is incompatible with autoname 'autoincrement'",
		})

	workflow = schema.get("workflow")
	if workflow and workflow.get("required"):
		wf_result = validate_workflow(schema, workflow)
		warnings.extend(wf_result.get("warnings", []))

	return {"valid": len(warnings) == 0, "warnings": warnings}


# ─── Pipeline: Execution ──────────────────────────────────────────────────────


def run_execution(session) -> dict[str, Any]:
	schema = json.loads(session.current_schema_json or "{}")
	auto_created: dict[str, list[str]] = {"modules": [], "doctypes": []}

	session.status = "Applying"
	session.save(ignore_permissions=True)
	frappe.db.commit()

	t0 = time.time()
	validation = dry_run_validate(schema)
	duration_dr = int((time.time() - t0) * 1000)
	log_build_step(
		session, stage="dry_run",
		status="Success" if validation["valid"] else "Failed",
		details=json.dumps(validation.get("warnings", []), ensure_ascii=False),
		duration_ms=duration_dr,
	)

	if not validation["valid"]:
		non_blocking = all(
			"does not exist" in w.get("message", "")
			for w in validation["warnings"]
		)
		if not non_blocking:
			session.status = "Generated"
			session.latest_error = json.dumps(validation["warnings"], ensure_ascii=False)
			session.save(ignore_permissions=True)
			frappe.db.commit()
			return {
				"success": False,
				"errors": validation["warnings"],
				"session_name": session.name,
			}

	module_name = (schema.get("module") or "").strip()
	module_existed = bool(module_name and frappe.db.exists("Module Def", module_name))
	t0 = time.time()
	module = _ensure_module_exists(module_name)
	duration_mod = int((time.time() - t0) * 1000)
	if not module_existed and module == module_name:
		auto_created["modules"].append(module)
		log_build_step(session, stage="create_module", status="Success",
		               details=f"Created module: {module}", duration_ms=duration_mod)
	else:
		log_build_step(session, stage="create_module", status="Skipped",
		               details=f"Module exists: {module}", duration_ms=duration_mod)

	for child in schema.get("child_doctypes") or []:
		child_name = (child.get("name") or "").strip()
		if not child_name:
			continue
		if frappe.db.exists("DocType", child_name):
			log_build_step(session, stage="create_child_doctype", status="Skipped",
			               details=f"Already exists: {child_name}")
			continue

		t0 = time.time()
		try:
			child_bp = _sanitize_blueprint({"fields": child.get("fields", [])})
			doc = frappe.new_doc("DocType")
			doc.name = child_name
			doc.module = module
			doc.custom = 0
			doc.istable = 1
			doc.description = child.get("description", "")
			for field_data in child_bp.get("fields", []):
				doc.append("fields", field_data)
			doc.flags.ignore_links = True
			doc.insert(ignore_permissions=True)
			frappe.db.commit()
			auto_created["doctypes"].append(child_name)
			duration_child = int((time.time() - t0) * 1000)
			log_build_step(session, stage="create_child_doctype", status="Success",
			               details=f"Created: {child_name}", duration_ms=duration_child)
		except Exception:
			duration_child = int((time.time() - t0) * 1000)
			log_build_step(session, stage="create_child_doctype", status="Failed",
			               details=f"Failed: {child_name}\n{frappe.get_traceback()}",
			               duration_ms=duration_child)
			session.status = "Failed"
			session.latest_error = frappe.get_traceback()
			session.save(ignore_permissions=True)
			frappe.db.commit()
			frappe.throw(_(f"Failed to create child DocType '{child_name}'. Check the build log."))

	main_name = (session.target_doctype_name or "").strip()
	if not main_name:
		main_name = (schema.get("main_doctype", {}).get("name") or "").strip()
	if not main_name:
		session.status = "Generated"
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_("No DocType name set. Cannot create DocType without a name."))

	if frappe.db.exists("DocType", main_name):
		session.status = "Generated"
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_(f"DocType '{main_name}' already exists."))

	t0 = time.time()
	main = schema.get("main_doctype", {})
	main["module"] = module
	blueprint = _sanitize_blueprint(main)
	blueprint["custom"] = 0
	if session.include_workflow:
		blueprint["fields"] = [
			f for f in blueprint.get("fields", [])
			if f.get("fieldname") != "workflow_state"
		]
	duration_norm = int((time.time() - t0) * 1000)
	log_build_step(session, stage="normalize", status="Success",
	               details="Main blueprint sanitized", duration_ms=duration_norm)

	t0 = time.time()
	try:
		doc = frappe.new_doc("DocType")
		doc.name = main_name
		doc.module = module
		doc.custom = 0

		metadata_keys = [
			"description", "autoname", "issingle", "istable",
			"is_submittable", "quick_entry", "track_changes", "allow_rename",
			"is_tree", "is_calendar_and_gantt", "title_field", "search_fields",
			"sort_field", "sort_order", "show_title_field_in_link", "image_field",
			"track_seen", "track_views",
		]
		for key in metadata_keys:
			if key in blueprint:
				doc.set(key, blueprint[key])

		for field_data in blueprint.get("fields", []):
			doc.append("fields", field_data)

		doc.append("permissions", {
			"role": "System Manager",
			"read": 1,
			"write": 1,
			"create": 1,
			"delete": 1,
		})

		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
		frappe.db.commit()
		auto_created["doctypes"].append(main_name)
		duration_main = int((time.time() - t0) * 1000)
		log_build_step(session, stage="create_main_doctype", status="Success",
		               details=f"Created: {main_name}", duration_ms=duration_main)
	except Exception:
		duration_main = int((time.time() - t0) * 1000)
		log_build_step(session, stage="create_main_doctype", status="Failed",
		               details=f"Failed: {main_name}\n{frappe.get_traceback()}",
		               duration_ms=duration_main)
		session.status = "Failed"
		session.latest_error = frappe.get_traceback()
		session.save(ignore_permissions=True)
		frappe.db.commit()
		frappe.throw(_(f"Failed to create DocType '{main_name}'. Check the build log."))

	auto_created["workflows"] = []
	workflow = schema.get("workflow")
	if (
		session.include_workflow
		and workflow
		and workflow.get("required")
	):
		wf_validation = validate_workflow(schema, workflow)
		if wf_validation["valid"]:
			try:
				for ws in workflow.get("states", []):
					state_name = ws.get("state", "")
					if state_name and not frappe.db.exists("Workflow State", state_name):
						wf_state_doc = frappe.get_doc({
							"doctype": "Workflow State",
							"workflow_state_name": state_name,
							"style": ws.get("style", ""),
						})
						wf_state_doc.insert(ignore_permissions=True)
				frappe.db.commit()
				log_build_step(session, stage="create_workflow_states", status="Success",
				               details="Workflow states created/verified")

				for tr in workflow.get("transitions", []):
					action_name = (tr.get("action") or "").strip()
					if action_name and not frappe.db.exists("Workflow Action Master", action_name):
						frappe.get_doc({
							"doctype": "Workflow Action Master",
							"workflow_action_name": action_name,
						}).insert(ignore_permissions=True)
				frappe.db.commit()

				dt_doc = frappe.get_doc("DocType", main_name)
				needs_save = False
				wf_field_idx = None
				for i, f in enumerate(dt_doc.fields):
					if f.fieldname == "workflow_state":
						wf_field_idx = i
						break

				if wf_field_idx is not None:
					existing = dt_doc.fields[wf_field_idx]
					if existing.fieldtype != "Data":
						existing.fieldtype = "Data"
						existing.options = ""
						existing.read_only = 1
						existing.hidden = 1
						existing.allow_on_submit = 1
						existing.no_copy = 1
						needs_save = True
				else:
					dt_doc.append("fields", {
						"fieldname": "workflow_state",
						"fieldtype": "Data",
						"label": "Workflow State",
						"read_only": 1,
						"hidden": 1,
						"allow_on_submit": 1,
						"no_copy": 1,
					})
					needs_save = True

				if needs_save:
					dt_doc.flags.ignore_links = True
					dt_doc.save(ignore_permissions=True)
					frappe.db.commit()
				log_build_step(session, stage="inject_workflow_field", status="Success",
				               details="workflow_state field ensured on DocType")

				wf_doc = frappe.new_doc("Workflow")
				wf_doc.workflow_name = workflow.get("workflow_name", f"{main_name} Workflow")
				wf_doc.document_type = main_name
				wf_doc.is_active = 1
				wf_doc.workflow_state_field = "workflow_state"
				for state in workflow.get("states", []):
					wf_doc.append("states", state)
				for transition in workflow.get("transitions", []):
					wf_doc.append("transitions", transition)
				wf_doc.insert(ignore_permissions=True)
				frappe.db.commit()
				auto_created["workflows"].append(wf_doc.workflow_name)
				log_build_step(session, stage="create_workflow", status="Success",
				               details=f"Created workflow: {wf_doc.workflow_name}")
			except Exception:
				log_build_step(session, stage="create_workflow", status="Failed",
				               details=f"Workflow creation failed:\n{frappe.get_traceback()}")
				frappe.log_error(title="Workflow Creation Failed", message=frappe.get_traceback())
		else:
			wf_warnings = json.dumps(wf_validation.get("warnings", []), ensure_ascii=False)
			log_build_step(session, stage="workflow_validation", status="Failed",
			               details=f"Workflow validation failed: {wf_warnings}")

	session.target_doctype_name = main_name
	session.status = "Applied"
	session.current_phase = "done"
	session.auto_created_json = json.dumps(auto_created, ensure_ascii=False)
	session.completed_on = now_datetime()
	session.save(ignore_permissions=True)
	frappe.db.commit()

	frappe.clear_cache()

	log_build_step(session, stage="finalize", status="Success",
	               details="Execution complete")

	latest_version = frappe.get_all(
		"AI DocType Version",
		filters={"session": session.name, "phase": "schema"},
		order_by="version_no desc",
		limit=1,
	)
	if latest_version:
		frappe.db.set_value("AI DocType Version", latest_version[0].name, {
			"status": "Applied",
			"applied_by": frappe.session.user,
			"applied_on": now_datetime(),
		})
		frappe.db.commit()

	return {
		"success": True,
		"doctype_name": main_name,
		"auto_created": auto_created,
		"session_name": session.name,
	}


# ─── Version Restore ─────────────────────────────────────────────────────────


def restore_version_data(session, version_name: str) -> dict[str, Any]:
	version = frappe.get_doc("AI DocType Version", version_name)
	if version.session != session.name:
		frappe.throw(_("Version does not belong to this session."))

	data = json.loads(version.data_json or "{}")

	if version.phase == "plan":
		session.current_plan_json = version.data_json
		session.current_phase = "plan"
		session.status = "Planned"
	else:
		session.current_schema_json = version.data_json
		session.current_phase = "schema"
		session.status = "Generated"

	add_message(session, "system", f"Restored version {version.version_no} ({version.phase})")
	session.save(ignore_permissions=True)
	frappe.db.commit()

	new_version = create_version(session, version.phase, data)
	frappe.db.commit()

	return {version.phase: data, "session_name": session.name, "phase": version.phase}
