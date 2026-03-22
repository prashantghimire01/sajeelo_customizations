frappe.ui.form.on("DocType", {
	refresh(frm) {
		// Make AI builder available to any user who can edit DocType.
		if (!frm.has_perm("write")) {
			return;
		}

		frm.add_custom_button(__("Generate from AI"), () => {
			open_ai_generation_dialog(frm);
		}, __("Actions"));
	},
});

function open_ai_generation_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Generate DocType from AI"),
		size: "large",
		fields: [
			{
				fieldtype: "Small Text",
				fieldname: "prompt",
				label: __("Describe your use case"),
				reqd: 1,
				description: __(
					"Explain the business workflow, major fields, validations, and reporting needs."
				),
			},
			{
				fieldtype: "Check",
				fieldname: "replace_existing_fields",
				label: __("Replace existing Fields table"),
				default: 0,
			},
		],
		primary_action_label: __("Generate"),
		primary_action(values) {
			run_ai_generation(frm, values, dialog);
		},
	});

	dialog.show();
	dialog.get_input("prompt").css("min-height", "240px");
}

function run_ai_generation(frm, values, dialog) {
	frappe.call({
		method: "sajeelo_customizations.api.doctype_ai.generate_doctype_from_ai",
		freeze: true,
		freeze_message: __("Generating DocType blueprint..."),
		args: {
			prompt: values.prompt,
			doctype_name: frm.doc.name,
			istable: frm.doc.istable ? 1 : 0,
		},
		callback: (r) => {
			const blueprint = r?.message?.blueprint;
			if (!blueprint || !Array.isArray(blueprint.fields)) {
				frappe.msgprint(__("AI response is invalid. Please try again with more context."));
				return;
			}

			apply_doctype_blueprint(frm, blueprint, Boolean(values.replace_existing_fields));
			dialog.hide();
		},
	});
}

function apply_doctype_blueprint(frm, blueprint, replaceExistingFields) {
	const metadataKeys = [
		"description",
		"module",
		"autoname",
		"issingle",
		"istable",
		"is_submittable",
		"quick_entry",
		"track_changes",
		"allow_rename",
	];

	metadataKeys.forEach((key) => {
		if (Object.prototype.hasOwnProperty.call(blueprint, key)) {
			frm.set_value(key, blueprint[key]);
		}
	});

	if (replaceExistingFields) {
		frm.clear_table("fields");
	}

	(blueprint.fields || []).forEach((field) => {
		frm.add_child("fields", normalize_field_row(field));
	});

	frm.refresh_field("fields");
	frm.dirty();

	if (frappe.form_builder?.store && frappe.form_builder.doctype === frm.doc.name) {
		frappe.form_builder.store.fetch();
	}

	frappe.show_alert({
		message: __("AI blueprint applied. Review the fields and click Save."),
		indicator: "green",
	});
}

function normalize_field_row(field) {
	const allowedKeys = [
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
	];

	const clean = {};

	allowedKeys.forEach((key) => {
		if (Object.prototype.hasOwnProperty.call(field, key)) {
			clean[key] = field[key];
		}
	});

	if (!clean.fieldtype) {
		clean.fieldtype = "Data";
	}

	if (!clean.fieldname && !["Section Break", "Column Break", "Tab Break"].includes(clean.fieldtype)) {
		clean.fieldname = frappe.scrub(clean.label || clean.fieldtype);
	}

	if (!clean.label) {
		clean.label = clean.fieldname
			? frappe.model.unscrub(clean.fieldname)
			: clean.fieldtype;
	}

	return clean;
}
