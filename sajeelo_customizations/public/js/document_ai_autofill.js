(() => {
	if (frappe.__sajeelo_doc_ai_autofill_initialized) {
		return;
	}
	frappe.__sajeelo_doc_ai_autofill_initialized = true;

	initialize_form_refresh_hook();

	function initialize_form_refresh_hook(attempt = 0) {
		const formClass = frappe?.ui?.form?.Form;
		if (!formClass?.prototype?.refresh) {
			if (attempt < 20) {
				setTimeout(() => initialize_form_refresh_hook(attempt + 1), 250);
			} else {
				console.warn("Document AI autofill: Form class not ready");
			}
			return;
		}

		const originalRefresh = formClass.prototype.refresh;
		formClass.prototype.refresh = async function (...args) {
			const result = await originalRefresh.apply(this, args);
			try {
				add_extraction_button(this);
			} catch (error) {
				console.warn("Document AI autofill button failed to render", error);
			}
			return result;
		};
	}

	function add_extraction_button(frm) {
		const isNew = typeof frm?.is_new === "function" ? !!frm.is_new() : !!frm?.doc?.__islocal;
		if (!frm || !frm.meta || !frm.doc || !frm.has_perm("write")) {
			return;
		}

		const attachField = resolve_attach_field(frm, isNew);
		if (!attachField) {
			return;
		}

		frm.remove_custom_button(__("Extract from Photo/PDF"), __("Actions"));
		frm.add_custom_button(__("Extract from Photo/PDF"), () => run_extraction(frm, attachField), __("Actions"));
	}

	function resolve_attach_field(frm, isNew) {
		const attachFields = (frm.meta.fields || []).filter((field) => field.fieldtype === "Attach");
		if (!attachFields.length) {
			return null;
		}

		const sourceField = attachFields.find((field) => field.fieldname === "source_document");
		if (isNew) {
			if (sourceField && frm.doc[sourceField.fieldname]) {
				return sourceField.fieldname;
			}
			return null;
		}

		if (sourceField && frm.doc[sourceField.fieldname]) {
			return sourceField.fieldname;
		}

		const firstWithValue = attachFields.find((field) => frm.doc[field.fieldname]);
		if (firstWithValue) {
			return firstWithValue.fieldname;
		}

		return sourceField ? sourceField.fieldname : attachFields[0].fieldname;
	}

	function run_extraction(frm, attachFieldname) {
		if (!frm.doc[attachFieldname]) {
			frappe.msgprint(__("Please upload an image/PDF in {0} first.", [frappe.model.unscrub(attachFieldname)]));
			return;
		}
		const isNew = typeof frm?.is_new === "function" ? !!frm.is_new() : !!frm?.doc?.__islocal;
		const args = {
			doctype: frm.doctype,
			attach_fieldname: attachFieldname,
		};
		if (isNew) {
			args.file_url = frm.doc[attachFieldname];
		} else {
			args.docname = frm.doc.name;
		}

		frappe.call({
			method: "sajeelo_customizations.api.doctype_ai.extract_fields_from_attachment",
			freeze: true,
			freeze_message: __("Extracting values from attachment..."),
			args,
			callback: (r) => {
				const payload = r?.message || {};
				const values = payload.values || {};
				const appliedFields = [];

				Object.entries(values).forEach(([fieldname, value]) => {
					if (Object.prototype.hasOwnProperty.call(frm.doc, fieldname)) {
						frm.set_value(fieldname, value);
						appliedFields.push(fieldname);
					}
				});

				if (appliedFields.length) {
					frm.dirty();
				}

				const notes = payload.notes ? `<br>${__("AI notes")}: ${frappe.utils.escape_html(payload.notes)}` : "";
				frappe.msgprint({
					title: __("Document Extraction Complete"),
					indicator: appliedFields.length ? "green" : "orange",
					message:
						__("Applied {0} field(s) using {1}.", [
							appliedFields.length,
							frappe.model.unscrub(payload.attach_fieldname_used || attachFieldname),
						]) + notes,
				});
			},
		});
	}
})();
