from __future__ import annotations

import base64
import json
from typing import Any

import frappe
from frappe import _
from frappe.integrations.utils import make_post_request
from frappe.utils import cint


OPENAI_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_OPENAI_MODEL = "gpt-5.1"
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
	)
	user_prompt = (
		f"DocType name: {doc_name}\n"
		f"Is Child Table (istable): {is_child_table}\n"
		f"Use case:\n{prompt.strip()}\n\n"
		"Requirements:\n"
		"- Include layout break fields where useful (Section Break / Column Break / Tab Break).\n"
		"- For Link/Table fields, always provide options.\n"
		"- Keep fieldnames snake_case and unique.\n"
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


def _sanitize_blueprint(payload: dict[str, Any] | str) -> dict[str, Any]:
	payload_obj = _coerce_json_object(payload, "AI response")

	# Support both {"doctype": {...}} and top-level {"fields": [...]} shapes.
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

	fields = doctype.get("fields") if isinstance(doctype.get("fields"), list) else []
	clean_fields = []
	seen_fieldnames = set()

	for field in fields:
		if not isinstance(field, dict):
			continue
		clean_field = {k: field[k] for k in ALLOWED_FIELD_KEYS if k in field}
		fieldname = (clean_field.get("fieldname") or "").strip()
		fieldtype = (clean_field.get("fieldtype") or "").strip()
		label = (clean_field.get("label") or "").strip()

		if not fieldtype:
			continue

		if fieldtype in {"Section Break", "Column Break", "Tab Break"}:
			clean_field["fieldname"] = ""
		else:
			if not fieldname:
				fieldname = frappe.scrub(label or fieldtype)
			if fieldname in seen_fieldnames:
				continue
			seen_fieldnames.add(fieldname)
			clean_field["fieldname"] = fieldname

		if not label:
			clean_field["label"] = fieldname.replace("_", " ").title() if fieldname else fieldtype

		if isinstance(clean_field.get("reqd"), bool):
			clean_field["reqd"] = cint(clean_field["reqd"])
		if isinstance(clean_field.get("hidden"), bool):
			clean_field["hidden"] = cint(clean_field["hidden"])
		if isinstance(clean_field.get("in_list_view"), bool):
			clean_field["in_list_view"] = cint(clean_field["in_list_view"])
		if isinstance(clean_field.get("in_standard_filter"), bool):
			clean_field["in_standard_filter"] = cint(clean_field["in_standard_filter"])
		if isinstance(clean_field.get("in_global_search"), bool):
			clean_field["in_global_search"] = cint(clean_field["in_global_search"])
		if isinstance(clean_field.get("read_only"), bool):
			clean_field["read_only"] = cint(clean_field["read_only"])
		if isinstance(clean_field.get("translatable"), bool):
			clean_field["translatable"] = cint(clean_field["translatable"])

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
