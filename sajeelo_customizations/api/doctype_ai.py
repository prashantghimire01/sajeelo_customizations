from __future__ import annotations

import base64
import json
import re
from typing import Any

import frappe
from frappe import _
from frappe.integrations.utils import make_post_request
from frappe.model.document import Document as _FrappeDocument
from frappe.utils import cint

_RESERVED_FIELDNAMES = frozenset(
	attr for attr in dir(_FrappeDocument) if not attr.startswith("_")
)


OPENAI_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_OPENAI_MODEL = "gpt-5.2"
EXTRACTABLE_FIELDTYPES = {
	"Data",
	"Small Text",
	"Long Text",
	"Text",
	"Text Editor",
	"Int",
	"Float",
	"Currency",
	"Percent",
	"Date",
	"Datetime",
	"Time",
	"Check",
	"Select",
	"Link",
	"Phone",
	"Email",
	"Password",
}

DOCTYPE_BLUEPRINT_SCHEMA: dict[str, Any] = {
	"name": "doctype_blueprint",
	"strict": True,
	"schema": {
		"type": "object",
		"additionalProperties": False,
		"required": ["doctype"],
		"properties": {
			"doctype": {
				"type": "object",
				"additionalProperties": False,
				"required": ["description", "fields"],
				"properties": {
					"description": {"type": "string"},
					"module": {"type": "string"},
					"autoname": {"type": "string"},
					"issingle": {"type": "boolean"},
					"istable": {"type": "boolean"},
					"is_submittable": {"type": "boolean"},
					"quick_entry": {"type": "boolean"},
					"track_changes": {"type": "boolean"},
					"allow_rename": {"type": "boolean"},
					"fields": {
						"type": "array",
						"minItems": 1,
						"items": {
							"type": "object",
							"additionalProperties": False,
							"required": ["label", "fieldtype", "fieldname"],
							"properties": {
								"label": {"type": "string"},
								"fieldtype": {"type": "string"},
								"fieldname": {"type": "string"},
								"options": {"type": "string"},
								"description": {"type": "string"},
								"default": {"type": "string"},
								"reqd": {"type": "boolean"},
								"hidden": {"type": "boolean"},
								"in_list_view": {"type": "boolean"},
								"in_standard_filter": {"type": "boolean"},
								"in_global_search": {"type": "boolean"},
								"read_only": {"type": "boolean"},
								"depends_on": {"type": "string"},
								"mandatory_depends_on": {"type": "string"},
								"read_only_depends_on": {"type": "string"},
								"fetch_from": {"type": "string"},
								"translatable": {"type": "boolean"},
								"length": {"type": "integer"},
								"precision": {"type": "integer"},
							},
						},
					},
				},
			}
		},
	},
}

ALLOWED_DOCTYPE_KEYS = {
	"description",
	"module",
	"autoname",
	"issingle",
	"istable",
	"is_submittable",
	"quick_entry",
	"track_changes",
	"allow_rename",
	"is_tree",
	"is_calendar_and_gantt",
	"title_field",
	"search_fields",
	"sort_field",
	"sort_order",
	"show_title_field_in_link",
	"image_field",
	"track_seen",
	"track_views",
}

ALLOWED_FIELD_KEYS = {
	"label",
	"fieldtype",
	"fieldname",
	"options",
	"description",
	"default",
	"reqd",
	"hidden",
	"in_list_view",
	"in_standard_filter",
	"in_global_search",
	"read_only",
	"depends_on",
	"mandatory_depends_on",
	"read_only_depends_on",
	"fetch_from",
	"translatable",
	"length",
	"precision",
}

LAYOUT_FIELDTYPES = {"Section Break", "Column Break", "Tab Break"}

MAX_REFERENCE_DOCTYPES = 20

_AT_REFERENCE_RE = re.compile(r"@\[([^\]]+?)(?:\.([^\]]+?))?\]")

BRANDING_INSTRUCTION = (
	"\n\nBRANDING RULE (mandatory):\n"
	"This system is branded as \"Sajeelo\". You must NEVER mention \"ERPNext\" by name "
	"in any user-facing text — including questions, summaries, plan descriptions, and schema descriptions. "
	"If you need to refer to the platform or ERP system, use \"Sajeelo\" instead. "
	"You may still reference \"Frappe\" when discussing the underlying framework's technical conventions "
	"(e.g. Frappe DocType, Frappe fieldtypes) since that is the framework name, not the product brand."
)

PASS1_SYSTEM_PROMPT = (
	"You are an expert Frappe/ERPNext architect. You analyze user requirements and plan DocType structures.\n\n"
	"You are given:\n"
	"1. A user's description of the DocType they want to create\n"
	"2. A catalog of all existing modules and DocTypes in their ERP system\n\n"
	"Your task:\n"
	"- Analyze the user's requirements\n"
	"- Identify which existing DocTypes should be referenced (for Link/Table fields)\n"
	"- Determine if any new child table DocTypes need to be created\n"
	"- Suggest which module to use (prefer existing modules when appropriate)\n\n"
	"IMPORTANT:\n"
	"- Strictly use only the DocTypes provided in the catalog; do not assume or invent any new DocTypes unless absolutely necessary\n"
	"- Validate that every referenced DocType and field exists and is correctly defined before using it\n"
	"- For child tables, always prefer existing ones; create a new child table only if no suitable option is available\n"
	"- Never reference or nest a child table inside another child table\n"
	"- Ensure all names and fieldnames follow system-safe conventions (no special characters, spaces handled properly)\n"
	"- NEVER use system-reserved fieldnames: name, owner, creation, modified, modified_by, "
	"docstatus, idx, parent, parenttype, parentfield, doctype\n"
	"- Avoid invalid links, missing dependencies, or undefined modules\n"
	"- Output must be complete, clean, and directly deployable without errors\n"
	"- Keep the design logical, and aligned with real-world production use cases\n\n"
	"Return a JSON object with this exact structure:\n"
	"{\n"
	'  "plan": {\n'
	'    "doctype_name": "The appropriate name for this DocType in Title Case (e.g. Sales Order, Employee Checkin). '
	"Must be a valid Frappe DocType name: Title Case, no special characters, concise and descriptive.\",\n"
	'    "summary": "A clear natural-language explanation of the plan for a non-technical user.",\n'
	'    "module": "The module name to use",\n'
	'    "module_exists": true or false,\n'
	'    "referenced_doctypes": [\n'
	'      {"name": "Exact DocType name from catalog", "reason": "Why this DocType is referenced"}\n'
	"    ],\n"
	'    "child_tables_needed": [\n'
	'      {"name": "Name for the new child table", "purpose": "What rows in this table represent"}\n'
	"    ],\n"
	'    "key_fields_planned": [\n'
	'      "field_name (FieldType) - brief description"\n'
	"    ],\n"
	'    "referenced_roles": [\n'
	'      {"name": "Exact Role Name", "reason": "Why this role participates in the workflow"}\n'
	"    ]\n"
	"  }\n"
	"}\n\n"
	"NOTE: The 'referenced_roles' array is ONLY required when workflow generation is enabled "
	"(you will be told explicitly). When workflow is not mentioned, omit referenced_roles entirely."
) + BRANDING_INSTRUCTION

PASS1_WORKFLOW_ADDENDUM = (
	"\n\nWORKFLOW PLANNING (enabled for this request):\n"
	"You must also:\n"
	"- Review the list of available system roles provided below\n"
	"- Select 2-5 roles that are most relevant to this DocType's approval/state-transition workflow\n"
	"- Include them in your plan output as \"referenced_roles\"\n"
	"- For each role, explain why it is relevant (e.g. \"Approves purchase requests\", "
	"\"Creates initial draft\")\n\n"
	"Add this to your plan output:\n"
	"\"referenced_roles\": [\n"
	"    {\"name\": \"Exact Role Name from the roles list\", "
	"\"reason\": \"Why this role participates in the workflow\"}\n"
	"]\n\n"
	"IMPORTANT: Only use role names from the provided roles list. Do NOT invent roles."
)

PASS2_SYSTEM_PROMPT = (
	"You are an expert Frappe/ERPNext developer. You generate complete DocType schemas.\n\n"
	"You are given:\n"
	"1. A confirmed plan from the planning phase\n"
	"2. Detailed field metadata for referenced existing DocTypes\n"
	"3. The user's original requirements via conversation history\n\n"
	"Rules:\n"
	"- fieldnames must be snake_case using only lowercase letters, numbers, and underscores\n"
	"- fieldnames and labels must be unique within each DocType\n"
	"- NEVER use system-reserved fieldnames: name, owner, creation, modified, modified_by, "
	"docstatus, idx, parent, parenttype, parentfield, doctype, _user_tags, _comments, "
	"_assign, _liked_by. These are internal Frappe columns and will cause errors.\n"
	"- Labels must NOT contain '&' or '/' characters — use 'and' or 'or' instead\n"
	"- Include layout fields (Section Break, Column Break, Tab Break) for good form structure\n"
	"- Section Break and Tab Break labels should describe the section (e.g. 'Details', 'Pricing')\n"
	"- Column Break labels must describe the group of fields they contain (e.g. 'Contact Info', "
	"'Dates'), NEVER leave them as just 'Column Break' — that looks unprofessional\n"
	"- For Link fields, options must be an existing DocType name from the references or "
	"standard Frappe DocTypes (User, Role, Currency, Country, etc.)\n"
	"- For Table fields, options must be a child DocType name (existing or from child_tables_needed)\n"
	"- For Select fields, options should be newline-separated values\n"
	'- fetch_from format: "link_fieldname.source_fieldname"\n'
	"- Child table DocTypes should only use simple field types or Link to well-known standard DocTypes\n"
	"- Keep the schema production-ready and practical\n"
	"- For default values: use simple human-readable words with the first letter capitalized. "
	"For example, a Link field referencing User should have default as \"User\", "
	"a Date field should have default as \"Today\", "
	"a Time field should have default as \"Now\", "
	"a Datetime field should have default as \"Now\". "
	"NEVER use programmatic expressions like __user, get.default.user, get.current.time, "
	"frappe.session.user, or any similar code-style defaults.\n\n"
	"IMPORTANT autoname rules — NEVER use 'format:' prefix, it is deprecated. Use one of these:\n"
	'- "autoincrement" for numeric IDs\n'
	'- "hash" for hash-based names\n'
	'- "field:fieldname" to use a specific field value as the name\n'
	'- "naming_series" if you add a Naming Series field\n'
	'- "prompt" to ask the user for a name\n'
	'- "always create child doctype first before referencing in the field of parent DocType\n'
	'- A series pattern directly like "PREFIX-.#####"\n\n'
	"DocType settings rules:\n"
	"- \"is_tree\": set true ONLY for hierarchical data (departments, categories, chart of accounts). "
	"When true, autoname MUST be \"prompt\" or \"field:name1\" (tree nodes need meaningful names).\n"
	"- \"is_calendar_and_gantt\": set true for date-range entities (leave, meetings, tasks, events). "
	"When true, the schema MUST include start and end Date or Datetime fields.\n"
	"- \"title_field\": pick the most human-readable Data field (e.g. \"employee_name\", \"title\", \"subject\"). "
	"Must reference an actual fieldname in the fields array.\n"
	"- \"show_title_field_in_link\": set true whenever title_field is set.\n"
	"- \"search_fields\": comma-separated list of 2-3 key fields for link search (e.g. \"employee_name,department\").\n"
	"- \"sort_field\": a sensible default sort field (e.g. \"creation\", a date field, or \"modified\").\n"
	"- \"sort_order\": \"ASC\" or \"DESC\" (default \"DESC\" for date-based, \"ASC\" for alphabetical).\n"
	"- \"image_field\": if an Attach Image field exists, set this to its fieldname.\n"
	"- \"track_seen\": set true for notification-heavy documents (notices, announcements, assigned tasks).\n"
	"- \"track_views\": set true for content or ticket-like documents where view counting matters.\n\n"
	"Return a JSON object with this exact structure:\n"
	"{\n"
	'  "schema": {\n'
	'    "summary": "A detailed natural-language description of the complete schema.",\n'
	'    "module": "module name",\n'
	'    "main_doctype": {\n'
	'      "name": "The DocType name in Title Case (e.g. Sales Order, Employee Checkin)",\n'
	'      "description": "DocType description",\n'
	'      "autoname": "naming pattern e.g. field:title or autoincrement or PREFIX-.#####",\n'
	'      "issingle": false,\n'
	'      "istable": false,\n'
	'      "is_submittable": false,\n'
	'      "quick_entry": false,\n'
	'      "track_changes": true,\n'
	'      "allow_rename": false,\n'
	'      "title_field": "the_best_field",\n'
	'      "search_fields": "field1,field2",\n'
	'      "sort_field": "creation",\n'
	'      "sort_order": "DESC",\n'
	'      "show_title_field_in_link": true,\n'
	'      "is_tree": false,\n'
	'      "is_calendar_and_gantt": false,\n'
	'      "track_seen": false,\n'
	'      "track_views": false,\n'
	'      "image_field": "",\n'
	'      "fields": [{"label":"...","fieldtype":"...","fieldname":"...","options":"...",...}]\n'
	"    },\n"
	'    "child_doctypes": [\n'
	'      {"name": "Child Table Name", "description": "...", "fields": [same structure]}\n'
	"    ]\n"
	"  }\n"
	"}"
) + BRANDING_INSTRUCTION

WORKFLOW_SCHEMA_ADDENDUM = (
	"\n\nWORKFLOW GENERATION (enabled for this request):\n\n"
	"You are provided with detailed permission data for the roles selected during planning.\n"
	"Use this to design an accurate workflow grounded in the real permission structure.\n\n"
	"Evaluate whether a workflow is relevant for this DocType:\n"
	"- If NOT relevant, return \"workflow\": {\"required\": false}\n"
	"- If relevant, return a \"workflow\" key alongside \"schema\" with this structure:\n\n"
	"{\n"
	"  \"workflow\": {\n"
	"    \"required\": true,\n"
	"    \"workflow_name\": \"Descriptive Name Workflow\",\n"
	"    \"is_active\": 1,\n"
	"    \"workflow_state_field\": \"workflow_state\",\n"
	"    \"states\": [\n"
	"      {\n"
	"        \"state\": \"Draft\",\n"
	"        \"doc_status\": 0,\n"
	"        \"allow_edit\": \"Role Name\",\n"
	"        \"style\": \"Primary\"\n"
	"      }\n"
	"    ],\n"
	"    \"transitions\": [\n"
	"      {\n"
	"        \"state\": \"Draft\",\n"
	"        \"action\": \"Submit for Review\",\n"
	"        \"next_state\": \"Pending Approval\",\n"
	"        \"allowed\": \"Role Name\",\n"
	"        \"allow_self_approval\": 0,\n"
	"        \"condition\": \"\"\n"
	"      }\n"
	"    ]\n"
	"  }\n"
	"}\n\n"
	"Workflow rules:\n"
	"- Do NOT add a \"workflow_state\" field to the schema fields array. "
	"The system will inject it automatically. Including it will cause errors.\n"
	"- Every workflow MUST start with a \"Draft\" state (doc_status: 0)\n"
	"- ONLY use roles from the provided role permission details -- never invent roles\n"
	"- Assign allow_edit and transition.allowed based on what each role actually does "
	"(e.g. a role that has \"create\" on related doctypes likely drafts; a role with broader "
	"\"submit\"/\"cancel\" permissions likely approves)\n"
	"- doc_status values: 0 = Draft/Saved, 1 = Submitted, 2 = Cancelled\n"
	"- Only use doc_status 1 if is_submittable is true on the main_doctype\n"
	"- State styles: Primary, Success, Danger, Warning, Info, Inverse\n"
	"- Transitions must form a connected graph; every non-terminal state needs an outgoing transition\n"
	"- Keep workflows practical: 3-5 states for most use cases\n"
	"- Use descriptive action names: \"Approve\", \"Reject\", \"Submit for Review\", etc."
)

WORKFLOW_DISABLED_NOTE = (
	"\n\nWorkflow generation is DISABLED. Do NOT include any workflow block, workflow states, "
	"transitions, or approval logic in the response. Only return the schema object."
)

REVISION_PLAN_PROMPT = (
	"You are revising a DocType creation plan based on user feedback.\n\n"
	"The current plan, system catalog, and conversation history are provided. "
	"Apply the user's requested changes and return an updated plan.\n"
	"Only reference DocTypes that exist in the system catalog.\n\n"
	"Return a JSON object with the same structure:\n"
	'{"plan": {"summary": "...", "module": "...", "module_exists": true/false, '
	'"referenced_doctypes": [...], "child_tables_needed": [...], "key_fields_planned": [...]}}'
) + BRANDING_INSTRUCTION

REVISION_SCHEMA_PROMPT = (
	"You are revising a complete DocType schema based on user feedback.\n\n"
	"The current schema and conversation history are provided. "
	"Apply the user's requested changes and return an updated schema.\n"
	"Rules: fieldnames must be snake_case (lowercase, numbers, underscores only), "
	"fieldnames and labels must be unique, "
	"NEVER use system-reserved fieldnames (name, owner, creation, modified, modified_by, "
	"docstatus, idx, parent, parenttype, parentfield, doctype, _user_tags, _comments, "
	"_assign, _liked_by), "
	"labels must NOT contain '&' or '/' characters, "
	"Column Break labels must describe the fields they contain (never just 'Column Break'), "
	"NEVER use 'format:' prefix for autoname (use field:, autoincrement, hash, or series pattern), "
	"only reference existing DocTypes for Link/Table fields.\n"
	"For default values: use simple human-readable words with the first letter capitalized — "
	"e.g. \"User\" for a Link to User, \"Today\" for Date, \"Now\" for Time/Datetime. "
	"NEVER use programmatic expressions like __user, get.default.user, get.current.time, etc.\n\n"
	"DocType settings: preserve or update title_field, search_fields, sort_field, sort_order, "
	"show_title_field_in_link, is_tree, is_calendar_and_gantt, image_field, track_seen, track_views "
	"as appropriate based on the user's request.\n\n"
	"If the schema includes a workflow block, preserve or update it as appropriate based on "
	"the user's request. Only use roles that exist in the system.\n\n"
	"Return a JSON object with the same structure:\n"
	'{"schema": {"summary": "...", "module": "...", "main_doctype": {...}, "child_doctypes": [...]}, '
	'"workflow": {...} (if present in input, preserve or update)}'
) + BRANDING_INSTRUCTION

CLARIFICATION_PROMPT = (
	"You are an expert Frappe/ERPNext architect. The user has described a DocType they want to create.\n\n"
	"Your task is to ask 3-5 focused clarifying questions that will help you produce a much better "
	"DocType plan. The questions should uncover requirements that the user has not explicitly stated.\n\n"
	"Guidelines:\n"
	"- Ask about key business logic, naming conventions, approval workflows, permission needs, "
	"or integration with other DocTypes\n"
	"- Questions should target genuine ambiguity or missing detail in the user's prompt\n"
	"- Do NOT ask questions whose answers are already obvious from the prompt\n"
	"- Do NOT ask generic or filler questions — every question must add value\n"
	"- Keep questions concise, specific, and easy for a non-technical user to answer\n"
	"- Provide a short hint for each question to guide the user\n\n"
	"Return JSON:\n"
	"{\n"
	'  "questions": [\n'
	'    {"id": "q1", "question": "Your question here", "hint": "Brief context or example to help the user answer"}\n'
	"  ]\n"
	"}"
) + BRANDING_INSTRUCTION

VARIANT_PLAN_PROMPT = (
	"You are an expert Frappe/ERPNext architect. You analyze user requirements and plan DocType structures.\n\n"
	"You are given:\n"
	"1. A user's description of the DocType they want to create (potentially with clarification answers)\n"
	"2. A catalog of all existing modules and DocTypes in their ERP system\n\n"
	"Your task: Generate EXACTLY 3 variants of a DocType plan at different complexity levels.\n\n"
	"Variant levels:\n"
	"1. Basic — minimal viable structure with only the essential fields needed to fulfill the core use case. "
	"Simple naming, no child tables unless absolutely required, minimal references.\n"
	"2. Intermediate — balanced design with common business fields, sensible validations, "
	"child tables where appropriate, and standard references to existing DocTypes.\n"
	"3. Advanced — comprehensive structure with rich field coverage, multiple child tables, "
	"workflow-ready fields (status, approval), dashboard-friendly fields, "
	"full integration references, and automation-ready design.\n\n"
	"IMPORTANT:\n"
	"- Strictly use only the DocTypes provided in the catalog; do not assume or invent any new DocTypes unless absolutely necessary\n"
	"- Validate that every referenced DocType exists in the catalog\n"
	"- For child tables, always prefer existing ones; create new only if no suitable option is available\n"
	"- Never reference or nest a child table inside another child table\n"
	"- Ensure all names and fieldnames follow system-safe conventions\n"
	"- NEVER use system-reserved fieldnames: name, owner, creation, modified, modified_by, "
	"docstatus, idx, parent, parenttype, parentfield, doctype\n"
	"- All three variants must share the same DocType name and module\n\n"
	"Return a JSON object with this exact structure:\n"
	"{\n"
	'  "variants": [\n'
	"    {\n"
	'      "level": "basic",\n'
	'      "plan": {\n'
	'        "doctype_name": "Name in Title Case",\n'
	'        "summary": "Clear explanation of what this basic variant includes.",\n'
	'        "module": "module name",\n'
	'        "module_exists": true or false,\n'
	'        "referenced_doctypes": [{"name": "...", "reason": "..."}],\n'
	'        "child_tables_needed": [{"name": "...", "purpose": "..."}],\n'
	'        "key_fields_planned": ["field_name (FieldType) - description"],\n'
	'        "referenced_roles": [{"name": "...", "reason": "..."}]\n'
	"      }\n"
	"    },\n"
	'    {"level": "intermediate", "plan": { ...same structure... }},\n'
	'    {"level": "advanced", "plan": { ...same structure... }}\n'
	"  ]\n"
	"}\n\n"
	"NOTE: The 'referenced_roles' array is ONLY required when workflow generation is enabled "
	"(you will be told explicitly). When workflow is not mentioned, omit referenced_roles entirely."
) + BRANDING_INSTRUCTION


EXTRACTION_OUTPUT_SCHEMA: dict[str, Any] = {
	"name": "doctype_field_extraction",
	"strict": True,
	"schema": {
		"type": "object",
		"additionalProperties": False,
		"required": ["items", "notes"],
		"properties": {
			"items": {
				"type": "array",
				"items": {
					"type": "object",
					"additionalProperties": False,
					"required": ["fieldname", "value", "confidence"],
					"properties": {
						"fieldname": {"type": "string"},
						"value": {"type": ["string", "number", "boolean", "null"]},
						"confidence": {"type": "number"},
					},
				},
			},
			"notes": {"type": "string"},
		},
	},
}


@frappe.whitelist()
def generate_doctype_from_ai(prompt: str, doctype_name: str | None = None, istable: int | str = 0) -> dict[str, Any]:
	"""Generate a strict JSON blueprint for DocType metadata + fields."""
	if not prompt or not prompt.strip():
		frappe.throw(_("Please describe the DocType use case first."))

	if not frappe.has_permission("DocType", ptype="write"):
		frappe.throw(_("You are not allowed to modify DocTypes."), frappe.PermissionError)

	openai_api_key = frappe.conf.get("openai_api_key")
	if not openai_api_key:
		frappe.throw(
			_(
				"Missing OpenAI API key. Set 'openai_api_key' in site_config.json "
				"(for example: bench --site <site> set-config openai_api_key <key>)."
			)
		)

	model = frappe.conf.get("openai_doctype_model") or DEFAULT_OPENAI_MODEL
	is_child_table = bool(cint(istable))
	doc_name = (doctype_name or "").strip() or "New DocType"

	system_prompt = (
		"You generate Frappe/ERPNext DocType blueprints. "
		"Return only valid JSON that follows the provided schema. "
		"Use practical defaults and consistent field names."
	) + BRANDING_INSTRUCTION
	user_prompt = (
		f"DocType name: {doc_name}\n"
		f"Is Child Table (istable): {is_child_table}\n"
		f"Use case:\n{prompt.strip()}\n\n"
		"Requirements:\n"
		"- Include layout break fields where useful (Section Break / Column Break / Tab Break).\n"
		"- For Link/Table fields, always provide options.\n"
		"- Keep fieldnames snake_case and unique.\n"
		"- NEVER use system-reserved fieldnames: name, owner, creation, modified, modified_by, "
		"docstatus, idx, parent, parenttype, parentfield, doctype.\n"
		"- For default values: use simple human-readable words with the first letter capitalized. "
		"For example, \"User\" for a Link to User, \"Today\" for Date, \"Now\" for Time/Datetime. "
		"NEVER use programmatic expressions like __user, get.default.user, get.current.time, etc.\n"
		"- Return doctype as a JSON object, not a string.\n"
		"- Keep response compact and production-friendly."
	)

	payload = {
		"model": model,
		"temperature": 0.2,
		"messages": [
			{"role": "system", "content": system_prompt},
			{"role": "user", "content": user_prompt},
		],
		"response_format": {"type": "json_object"},
	}
	headers = {"Authorization": f"Bearer {openai_api_key}", "Content-Type": "application/json"}

	try:
		response = make_post_request(OPENAI_URL, headers=headers, json=payload)
		content = response["choices"][0]["message"]["content"]
		blueprint_response = json.loads(content)
		blueprint = _sanitize_blueprint(blueprint_response)
	except Exception:
		frappe.log_error(title="AI DocType Generation Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to generate DocType from AI right now. Please try again."))

	return {"blueprint": blueprint}


@frappe.whitelist()
def extract_fields_from_attachment(
	doctype: str,
	docname: str | None = None,
	attach_fieldname: str | None = None,
	file_url: str | None = None,
) -> dict[str, Any]:
	"""Extract field values from an attached image/PDF and map to editable fields."""
	if not doctype:
		frappe.throw(_("doctype is required."))

	meta = frappe.get_meta(doctype)
	attach_field = _resolve_attach_fieldname(meta, attach_fieldname)
	if docname:
		if not frappe.has_permission(doctype, ptype="write", doc=docname):
			frappe.throw(_("You are not allowed to edit this document."), frappe.PermissionError)
		if not attach_field:
			frappe.throw(_("No Attach field found on this DocType."))
		doc = frappe.get_doc(doctype, docname)
		resolved_file_url = (doc.get(attach_field) or "").strip()
		if not resolved_file_url:
			frappe.throw(_("Please upload a file in {0} first.").format(frappe.bold(attach_field)))
	else:
		can_create = frappe.has_permission(doctype, ptype="create")
		can_write = frappe.has_permission(doctype, ptype="write")
		if not (can_create or can_write):
			frappe.throw(_("You are not allowed to create or edit this DocType."), frappe.PermissionError)
		resolved_file_url = (file_url or "").strip()
		if not resolved_file_url:
			frappe.throw(_("Please upload a file in source_document first."))
		if attach_field and not any(field.fieldname == attach_field for field in meta.fields):
			frappe.throw(_("Invalid Attach field provided: {0}").format(attach_field))
		if not attach_field:
			attach_field = "source_document"

	file_doc = _get_file_doc_by_url(resolved_file_url)
	file_name = (file_doc.file_name or file_doc.file_url or "").lower()

	editable_fields = _get_extractable_fields(meta)
	if not editable_fields:
		return {
			"values": {},
			"confidence": {},
			"notes": "No editable fields were eligible for AI mapping.",
			"attach_fieldname_used": attach_field,
		}

	content_blocks = []
	if file_name.endswith(".pdf"):
		pdf_text = _extract_pdf_text(file_doc)
		if not pdf_text.strip():
			frappe.throw(
				_(
					"Unable to read text from the selected PDF. "
					"Please upload a text-based PDF or use an image."
				)
			)
		content_blocks.append(
			{
				"type": "text",
				"text": f"Extracted PDF text:\n{pdf_text[:12000]}",
			}
		)
	elif file_name.endswith((".jpg", ".jpeg", ".png", ".webp")):
		content_blocks.append(
			{
				"type": "image_url",
				"image_url": {"url": _file_to_data_url(file_doc)},
			}
		)
	else:
		frappe.throw(_("Only JPG, JPEG, PNG, WEBP, and PDF files are supported."))

	response = _call_openai_for_extraction(
		doctype=doctype,
		fields=editable_fields,
		content_blocks=content_blocks,
	)
	items = response.get("items") or []
	notes = (response.get("notes") or "").strip()

	allowed_fieldnames = {field["fieldname"] for field in editable_fields}
	safe_values: dict[str, Any] = {}
	safe_confidence: dict[str, float] = {}

	for item in items:
		if not isinstance(item, dict):
			continue
		fieldname = (item.get("fieldname") or "").strip()
		if not fieldname or fieldname not in allowed_fieldnames:
			continue

		score = item.get("confidence")
		try:
			score_value = float(score)
		except (TypeError, ValueError):
			score_value = 0.0

		# If model returns duplicate fieldnames, keep the highest-confidence candidate.
		if fieldname in safe_confidence and score_value <= safe_confidence[fieldname]:
			continue

		safe_values[fieldname] = item.get("value")
		safe_confidence[fieldname] = score_value

	return {
		"values": safe_values,
		"confidence": safe_confidence,
		"notes": notes,
		"attach_fieldname_used": attach_field or "source_document",
	}


def _coerce_json_object(value: Any, label: str) -> dict[str, Any]:
	if isinstance(value, dict):
		return value
	if isinstance(value, str):
		parsed = _parse_possible_json(value)
		if isinstance(parsed, dict):
			return parsed
		if not value.strip():
			return {}
	raise frappe.ValidationError(_("{0} must be a JSON object.").format(label))


def _parse_possible_json(value: str) -> Any:
	content = value.strip()
	if not content:
		return {}

	# Tolerate markdown fenced JSON outputs.
	if content.startswith("```"):
		lines = content.splitlines()
		if lines and lines[0].startswith("```"):
			lines = lines[1:]
		if lines and lines[-1].startswith("```"):
			lines = lines[:-1]
		content = "\n".join(lines).strip()

	try:
		return json.loads(content)
	except Exception:
		start = content.find("{")
		end = content.rfind("}")
		if start != -1 and end != -1 and end > start:
			try:
				return json.loads(content[start : end + 1])
			except Exception:
				return None
		return None


def _clean_fieldname(raw: str) -> str:
	"""Force a string into a valid Frappe fieldname (lowercase snake_case, no special chars)."""
	cleaned = raw.replace("&", "_and_").replace("-", "_").replace("/", "_or_")
	cleaned = re.sub(r"[^a-z0-9_]", "", cleaned.lower())
	cleaned = re.sub(r"_+", "_", cleaned).strip("_")
	if cleaned and cleaned[0].isdigit():
		cleaned = "field_" + cleaned
	return cleaned or "unnamed_field"


def _sanitize_blueprint(payload: dict[str, Any] | str) -> dict[str, Any]:
	payload_obj = _coerce_json_object(payload, "AI response")

	if isinstance(payload_obj.get("fields"), list):
		doctype = payload_obj
	else:
		doctype_source = payload_obj.get("doctype")
		parsed_doctype = _parse_possible_json(doctype_source) if isinstance(doctype_source, str) else None
		if isinstance(doctype_source, dict):
			doctype = doctype_source
		elif isinstance(parsed_doctype, dict):
			doctype = parsed_doctype
		else:
			fallback_payload = {k: v for k, v in payload_obj.items() if k != "doctype"}
			doctype = fallback_payload if isinstance(fallback_payload.get("fields"), list) else {}

	clean_doctype = {k: doctype[k] for k in ALLOWED_DOCTYPE_KEYS if k in doctype}

	# Strip deprecated format: prefix from autoname
	autoname = clean_doctype.get("autoname", "")
	if isinstance(autoname, str) and autoname.lower().startswith("format:"):
		clean_doctype["autoname"] = autoname[len("format:") :]

	fields = doctype.get("fields") if isinstance(doctype.get("fields"), list) else []
	clean_fields: list[dict[str, Any]] = []
	seen_fieldnames: set[str] = set()
	seen_labels: set[str] = set()

	for field in fields:
		if not isinstance(field, dict):
			continue
		clean_field = {k: field[k] for k in ALLOWED_FIELD_KEYS if k in field}
		fieldname = (clean_field.get("fieldname") or "").strip()
		fieldtype = (clean_field.get("fieldtype") or "").strip()
		label = (clean_field.get("label") or "").strip()

		if not fieldtype:
			continue

			# Clean label: replace & and other chars that break fieldname derivation
		label = label.replace("&", "and").replace("/", " or ")

		if fieldtype in LAYOUT_FIELDTYPES and not label:
			clean_field["fieldname"] = ""
		else:
			raw = fieldname or frappe.scrub(label or fieldtype)
			fieldname = _clean_fieldname(raw)

			if fieldname in _RESERVED_FIELDNAMES:
				fieldname = f"{fieldname}_value"

			base = fieldname
			counter = 2
			while fieldname in seen_fieldnames:
				fieldname = f"{base}_{counter}"
				counter += 1
			seen_fieldnames.add(fieldname)
			clean_field["fieldname"] = fieldname

		if not label:
			label = fieldname.replace("_", " ").title() if fieldname else fieldtype

		label_key = label.lower()
		base_label = label
		counter = 2
		while label_key in seen_labels:
			label = f"{base_label} {counter}"
			label_key = label.lower()
			counter += 1
		seen_labels.add(label_key)
		clean_field["label"] = label

		for bool_key in (
			"reqd", "hidden", "in_list_view", "in_standard_filter",
			"in_global_search", "read_only", "translatable",
		):
			if isinstance(clean_field.get(bool_key), bool):
				clean_field[bool_key] = cint(clean_field[bool_key])

		clean_fields.append(clean_field)

	clean_doctype["fields"] = clean_fields
	return clean_doctype


def _resolve_attach_fieldname(meta: Any, attach_fieldname: str | None) -> str | None:
	fieldname = (attach_fieldname or "").strip()
	attach_fields = [field for field in meta.fields if field.fieldtype == "Attach"]

	if fieldname and any(field.fieldname == fieldname for field in attach_fields):
		return fieldname
	if any(field.fieldname == "source_document" for field in attach_fields):
		return "source_document"
	return attach_fields[0].fieldname if attach_fields else None


def _get_extractable_fields(meta: Any) -> list[dict[str, str]]:
	fields: list[dict[str, str]] = []
	for field in meta.fields:
		if field.fieldtype not in EXTRACTABLE_FIELDTYPES:
			continue
		if field.read_only or cint(field.hidden):
			continue
		fields.append(
			{
				"fieldname": field.fieldname,
				"label": field.label or field.fieldname,
				"fieldtype": field.fieldtype,
				"options": field.options or "",
			}
		)
	return fields


def _get_file_doc_by_url(file_url: str) -> Any:
	file_name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not file_name:
		frappe.throw(_("Attachment {0} is not linked to a File document.").format(file_url))
	file_doc = frappe.get_doc("File", file_name)
	if not file_doc.has_permission("read"):
		frappe.throw(_("You are not allowed to access this attachment."), frappe.PermissionError)
	return file_doc


def _file_to_data_url(file_doc: Any) -> str:
	try:
		file_bytes = file_doc.get_content()
	except Exception:
		frappe.throw(_("Unable to read attached file content."))

	file_name = (file_doc.file_name or file_doc.file_url or "").lower()
	if file_name.endswith(".png"):
		mime = "image/png"
	elif file_name.endswith(".webp"):
		mime = "image/webp"
	else:
		mime = "image/jpeg"

	data_b64 = base64.b64encode(file_bytes).decode("utf-8")
	return f"data:{mime};base64,{data_b64}"


def _extract_pdf_text(file_doc: Any) -> str:
	from io import BytesIO

	try:
		file_bytes = file_doc.get_content()
	except Exception:
		frappe.throw(_("Unable to read attached PDF content."))

	try:
		from pypdf import PdfReader
	except Exception:
		try:
			from PyPDF2 import PdfReader  # type: ignore
		except Exception:
			frappe.throw(_("PDF extraction dependency is missing (pypdf/PyPDF2)."))

	try:
		reader = PdfReader(BytesIO(file_bytes))
		return "\n".join((page.extract_text() or "") for page in reader.pages)
	except Exception:
		frappe.log_error(title="PDF Extraction Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to extract text from PDF."))


def _call_openai_for_extraction(
	doctype: str, fields: list[dict[str, str]], content_blocks: list[dict[str, Any]]
) -> dict[str, Any]:
	openai_api_key = frappe.conf.get("openai_api_key")
	if not openai_api_key:
		frappe.throw(
			_(
				"Missing OpenAI API key. Set 'openai_api_key' in site_config.json "
				"(for example: bench --site <site> set-config openai_api_key <key>)."
			)
		)

	model = (
		frappe.conf.get("openai_attachment_model")
		or frappe.conf.get("openai_doctype_model")
		or DEFAULT_OPENAI_MODEL
	)
	system_prompt = (
		"You extract values from business documents and map them to Frappe DocType fields. "
		"Return only strict JSON matching the schema."
	)
	user_prompt = (
		f"DocType: {doctype}\n"
		f"Candidate fields:\n{json.dumps(fields, ensure_ascii=False)}\n\n"
		"Rules:\n"
		"- Use only fieldname keys from Candidate fields.\n"
		"- If uncertain, do not include the field in values.\n"
		"- Normalize dates to YYYY-MM-DD when possible.\n"
		"- Keep text concise and faithful to source content.\n"
		"- Return values in 'items' as [{fieldname, value, confidence}]."
	)
	blocks = [{"type": "text", "text": user_prompt}] + content_blocks

	payload = {
		"model": model,
		"temperature": 0,
		"messages": [
			{"role": "system", "content": system_prompt},
			{"role": "user", "content": blocks},
		],
		"response_format": {"type": "json_schema", "json_schema": EXTRACTION_OUTPUT_SCHEMA},
	}
	headers = {"Authorization": f"Bearer {openai_api_key}", "Content-Type": "application/json"}

	try:
		response = make_post_request(OPENAI_URL, headers=headers, json=payload)
		content = response["choices"][0]["message"]["content"]
		return _coerce_json_object(content, "AI extraction output")
	except Exception as exc:
		error_response = ""
		response = getattr(exc, "response", None)
		if response is not None:
			try:
				error_response = response.text
			except Exception:
				error_response = repr(response)

		frappe.log_error(
			title="AI Attachment Extraction Failed",
			message=(
				f"{frappe.get_traceback()}\n\n"
				f"Model: {model}\n"
				f"OpenAI error response:\n{error_response}"
			),
		)
		frappe.throw(_("Unable to extract fields from attachment right now. Please try again."))


# ─── TWO-PASS AI BUILDER ──────────────────────────────────────────────────────


def _ensure_module_exists(module_name: str | None) -> str:
	"""Return a valid module name, creating one if it does not exist."""
	default = "Custom"



	
	if not module_name or not module_name.strip():
		return default

	module_name = module_name.strip()
	if frappe.db.exists("Module Def", module_name):
		return module_name

	try:
		doc = frappe.get_doc({"doctype": "Module Def", "module_name": module_name, "custom": 0})
		doc.insert(ignore_permissions=True)
		frappe.db.commit()
		return module_name
	except Exception:
		frappe.log_error(title="Auto-create Module Failed", message=frappe.get_traceback())
		return default


def _gather_system_catalog() -> dict[str, list[dict[str, Any]]]:
	"""Build a compact catalog of all modules, DocTypes, and child-table associations."""
	all_doctypes = frappe.get_all(
		"DocType",
		fields=["name", "module", "istable"],
		order_by="module, name",
	)

	table_fields = frappe.get_all(
		"DocField",
		filters={"fieldtype": "Table", "parenttype": "DocType"},
		fields=["parent", "options"],
	)
	children_map: dict[str, list[str]] = {}
	for tf in table_fields:
		if tf.options:
			children_map.setdefault(tf.parent, []).append(tf.options)

	catalog: dict[str, list[dict[str, Any]]] = {}
	for dt in all_doctypes:
		module = dt.module or "Other"
		entry: dict[str, Any] = {"name": dt.name, "is_child": bool(dt.istable)}
		children = children_map.get(dt.name)
		if children:
			entry["children"] = children
		catalog.setdefault(module, []).append(entry)

	return catalog


def _get_doctype_details(doctype_names: list[str]) -> list[dict[str, Any]]:
	"""Fetch compact field metadata for a list of DocType names."""
	details: list[dict[str, Any]] = []
	for name in doctype_names:
		if not frappe.db.exists("DocType", name):
			continue
		meta = frappe.get_meta(name)
		fields = []
		for f in meta.fields:
			if f.fieldtype in LAYOUT_FIELDTYPES:
				continue
			fields.append({
				"fieldname": f.fieldname,
				"label": f.label or f.fieldname,
				"fieldtype": f.fieldtype,
				"options": f.options or "",
			})
		details.append({
			"name": name,
			"module": meta.module,
			"istable": bool(meta.istable),
			"is_submittable": bool(meta.is_submittable),
			"fields": fields,
		})
	return details


def _gather_system_roles() -> list[dict[str, Any]]:
	"""Return all enabled roles with basic metadata for AI context."""
	roles = frappe.get_all(
		"Role",
		filters={"disabled": 0},
		fields=["name", "desk_access"],
		order_by="name",
	)
	return [{"name": r.name, "desk_access": bool(r.desk_access)} for r in roles]


def _get_role_permission_details(role_names: list[str]) -> list[dict[str, Any]]:
	"""Fetch permission details for selected roles so AI can design accurate workflows."""
	details = []
	for role_name in role_names:
		if not frappe.db.exists("Role", role_name):
			continue
		perms = frappe.get_all(
			"DocPerm",
			filters={"role": role_name, "permlevel": 0},
			fields=["parent", "read", "write", "create", "delete", "submit", "cancel", "amend"],
			order_by="parent",
		)
		perm_summary = []
		for p in perms:
			actions = [
				action for action in ["read", "write", "create", "delete", "submit", "cancel", "amend"]
				if p.get(action)
			]
			if actions:
				perm_summary.append({"doctype": p.parent, "actions": actions})
		details.append({
			"role": role_name,
			"permissions": perm_summary[:30],
		})
	return details


def _resolve_at_references(message: str) -> tuple[str, list[dict[str, Any]]]:
	"""Parse @[DocType] and @[DocType.field] references and fetch their metadata."""
	seen: set[str] = set()
	ref_details: list[dict[str, Any]] = []
	for match in _AT_REFERENCE_RE.finditer(message):
		dt_name = match.group(1).strip()
		if dt_name in seen:
			continue
		seen.add(dt_name)
		if frappe.db.exists("DocType", dt_name):
			details = _get_doctype_details([dt_name])
			ref_details.extend(details)

	return message, ref_details


def _call_openai_chat(
	messages: list[dict[str, Any]],
	api_key: str | None = None,
	model: str | None = None,
	temperature: float = 0.2,
) -> dict[str, Any]:
	"""Send messages to OpenAI and return the parsed JSON response."""
	api_key = api_key or frappe.conf.get("openai_api_key")
	if not api_key:
		frappe.throw(
			_(
				"Missing OpenAI API key. Set 'openai_api_key' in site_config.json "
				"(for example: bench --site <site> set-config openai_api_key <key>)."
			)
		)

	model = model or frappe.conf.get("openai_doctype_model") or DEFAULT_OPENAI_MODEL

	payload = {
		"model": model,
		"temperature": temperature,
		"messages": messages,
		"response_format": {"type": "json_object"},
	}
	headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

	response = make_post_request(OPENAI_URL, headers=headers, json=payload)
	content = response["choices"][0]["message"]["content"]
	return json.loads(content)


def _validate_doctype_permission() -> None:
	if not frappe.has_permission("DocType", ptype="write"):
		frappe.throw(_("You are not allowed to modify DocTypes."), frappe.PermissionError)


def _require_openai_key() -> str:
	key = frappe.conf.get("openai_api_key")
	if not key:
		frappe.throw(
			_(
				"Missing OpenAI API key. Set 'openai_api_key' in site_config.json "
				"(for example: bench --site <site> set-config openai_api_key <key>)."
			)
		)
	return key


# ─── Pass 1: Discover / Plan ──────────────────────────────────────────────────


@frappe.whitelist()
def pass1_discover(
	prompt: str, doctype_name: str | None = None, istable: int | str = 0
) -> dict[str, Any]:
	"""Gather the system catalog and ask AI to produce a DocType creation plan."""
	if not prompt or not prompt.strip():
		frappe.throw(_("Please describe the DocType use case first."))

	_validate_doctype_permission()
	api_key = _require_openai_key()
	model = frappe.conf.get("openai_doctype_model") or DEFAULT_OPENAI_MODEL

	is_child_table = bool(cint(istable))
	doc_name = (doctype_name or "").strip() or "New DocType"

	catalog = _gather_system_catalog()
	catalog_json = json.dumps(catalog, ensure_ascii=False)

	user_content = (
		f"DocType name: {doc_name}\n"
		f"Is Child Table (istable): {is_child_table}\n"
		f"Use case:\n{prompt.strip()}\n\n"
		f"System Catalog (all existing modules and their DocTypes):\n{catalog_json}"
	)

	messages = [
		{"role": "system", "content": PASS1_SYSTEM_PROMPT},
		{"role": "user", "content": user_content},
	]

	try:
		result = _call_openai_chat(messages, api_key=api_key, model=model)
	except Exception:
		frappe.log_error(title="AI Pass1 Discover Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to generate plan from AI right now. Please try again."))

	plan = result.get("plan", result)
	summary = plan.get("summary", "")

	conversation_history = [
		{"role": "user", "content": prompt.strip()},
		{"role": "assistant", "content": summary},
	]

	return {"plan": plan, "conversation_history": conversation_history}


# ─── Pass 2: Generate Full Schema ─────────────────────────────────────────────


@frappe.whitelist()
def pass2_generate(plan_json: str, conversation_history: str) -> dict[str, Any]:
	"""Take the confirmed plan and generate a complete DocType schema."""
	_validate_doctype_permission()
	api_key = _require_openai_key()
	model = frappe.conf.get("openai_doctype_model") or DEFAULT_OPENAI_MODEL

	plan = json.loads(plan_json) if isinstance(plan_json, str) else plan_json
	conv = json.loads(conversation_history) if isinstance(conversation_history, str) else conversation_history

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
		"content": f"Generate the complete schema based on this confirmed plan:\n{json.dumps(plan, ensure_ascii=False)}",
	})

	try:
		result = _call_openai_chat(ai_messages, api_key=api_key, model=model)
	except Exception:
		frappe.log_error(title="AI Pass2 Generate Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to generate schema from AI right now. Please try again."))

	schema = result.get("schema", result)
	summary = schema.get("summary", "")

	conv.append({"role": "user", "content": "Plan confirmed. Generate the complete schema."})
	conv.append({"role": "assistant", "content": summary})

	return {"schema": schema, "conversation_history": conv}


# ─── Chat Revise ───────────────────────────────────────────────────────────────


@frappe.whitelist()
def chat_revise(
	user_message: str,
	conversation_history: str,
	current_phase: str,
	current_data: str,
) -> dict[str, Any]:
	"""Revise the current plan or schema based on user feedback."""
	if not user_message or not user_message.strip():
		frappe.throw(_("Please provide your revision request."))

	_validate_doctype_permission()
	api_key = _require_openai_key()
	model = frappe.conf.get("openai_doctype_model") or DEFAULT_OPENAI_MODEL

	conv = json.loads(conversation_history) if isinstance(conversation_history, str) else conversation_history
	data = json.loads(current_data) if isinstance(current_data, str) else current_data

	enriched_message, refs = _resolve_at_references(user_message.strip())
	ref_context = ""
	if refs:
		ref_context = f"\n\nReferenced DocType details:\n{json.dumps(refs, ensure_ascii=False)}"

	if current_phase == "plan":
		catalog = _gather_system_catalog()
		system_content = (
			f"{REVISION_PLAN_PROMPT}\n\n"
			f"System Catalog:\n{json.dumps(catalog, ensure_ascii=False)}\n\n"
			f"Current Plan:\n{json.dumps(data, ensure_ascii=False)}"
		)
	else:
		system_content = (
			f"{REVISION_SCHEMA_PROMPT}\n\n"
			f"Current Schema:\n{json.dumps(data, ensure_ascii=False)}"
		)

	ai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
	for msg in conv:
		ai_messages.append({"role": msg["role"], "content": msg["content"]})
	ai_messages.append({"role": "user", "content": enriched_message + ref_context})

	try:
		result = _call_openai_chat(ai_messages, api_key=api_key, model=model)
	except Exception:
		frappe.log_error(title="AI Chat Revise Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to process revision right now. Please try again."))

	if current_phase == "plan":
		updated_data = result.get("plan", result)
	else:
		updated_data = result.get("schema", result)

	summary = updated_data.get("summary", "")
	conv.append({"role": "user", "content": user_message.strip()})
	conv.append({"role": "assistant", "content": summary})

	return {current_phase: updated_data, "conversation_history": conv}


# ─── Execute Plan ──────────────────────────────────────────────────────────────


@frappe.whitelist()
def execute_plan(final_schema: str) -> dict[str, Any]:
	"""Create module and child DocTypes server-side, return sanitized main blueprint."""
	_validate_doctype_permission()

	schema = json.loads(final_schema) if isinstance(final_schema, str) else final_schema
	auto_created: dict[str, list[str]] = {"modules": [], "doctypes": []}

	module_name = (schema.get("module") or "").strip()
	module_existed = bool(module_name and frappe.db.exists("Module Def", module_name))
	module = _ensure_module_exists(module_name)
	if not module_existed and module == module_name:
		auto_created["modules"].append(module)

	for child in schema.get("child_doctypes") or []:
		child_name = (child.get("name") or "").strip()
		if not child_name:
			continue
		if frappe.db.exists("DocType", child_name):
			continue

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

	main = schema.get("main_doctype", {})
	main["module"] = module
	blueprint = _sanitize_blueprint(main)
	blueprint["custom"] = 0

	return {"blueprint": blueprint, "auto_created": auto_created}


# ─── Reference Fields Helper ──────────────────────────────────────────────────


@frappe.whitelist()
def get_reference_fields(doctype_name: str) -> list[dict[str, str]]:
	"""Return field metadata for a DocType (used by the frontend reference picker)."""
	if not doctype_name or not frappe.db.exists("DocType", doctype_name):
		return []

	meta = frappe.get_meta(doctype_name)
	fields: list[dict[str, str]] = []
	for f in meta.fields:
		if f.fieldtype in LAYOUT_FIELDTYPES:
			continue
		fields.append({
			"fieldname": f.fieldname,
			"label": f.label or f.fieldname,
			"fieldtype": f.fieldtype,
			"options": f.options or "",
		})
	return fields
