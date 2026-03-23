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
	_resolve_at_references,
	_call_openai_chat,
	_sanitize_blueprint,
	_ensure_module_exists,
	PASS1_SYSTEM_PROMPT,
	PASS2_SYSTEM_PROMPT,
	REVISION_PLAN_PROMPT,
	REVISION_SCHEMA_PROMPT,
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
	"- Keep the result production-ready\n\n"
	'Return JSON: {"fields": [...], "summary": "what changed"}'
)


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

	messages = [
		{"role": "system", "content": PASS1_SYSTEM_PROMPT},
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

	conv = [
		{"role": "user", "content": prompt.strip()},
		{"role": "assistant", "content": summary},
	]
	set_conversation_history(session, conv)

	add_message(session, "user", prompt.strip())
	add_message(session, "assistant", summary)

	session.save(ignore_permissions=True)
	frappe.db.commit()

	version = create_version(session, "plan", plan)
	frappe.db.commit()

	return {"plan": plan, "session_name": session.name}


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

	system_content = (
		f"{PASS2_SYSTEM_PROMPT}\n\n"
		f"Detailed reference DocType metadata:\n{details_json}"
	)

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

	if target == "main":
		target_fields = (schema.get("main_doctype") or {}).get("fields", [])
		target_label = "main DocType fields"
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
		frappe.throw(_("Invalid target format. Use 'main' or 'child:<name>'."))

	ai_messages = [
		{"role": "system", "content": PARTIAL_REVISION_PROMPT},
		{
			"role": "user",
			"content": json.dumps({
				"full_schema": schema,
				"target": target_label,
				"current_target_fields": target_fields,
				"instruction": instruction,
			}, ensure_ascii=False),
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


# ─── Dry-Run Validation ──────────────────────────────────────────────────────


def dry_run_validate(schema: dict[str, Any]) -> dict[str, Any]:
	warnings: list[dict[str, str]] = []
	main = schema.get("main_doctype", {})
	fields = main.get("fields", [])
	child_names = [c.get("name") for c in schema.get("child_doctypes", [])]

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
