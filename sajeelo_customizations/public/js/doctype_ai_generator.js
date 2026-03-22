frappe.ui.form.on("DocType", {
	onload(frm) {
		_add_ai_builder_button(frm);
	},
	refresh(frm) {
		_add_ai_builder_button(frm);
	},
});

function _add_ai_builder_button(frm) {
	if (frm.custom_buttons && frm.custom_buttons[__("AI DocType Builder")]) return;
	if (!frappe.perm.has_perm("DocType", 0, "write")) return;
	frm.add_custom_button(
		__("AI DocType Builder"),
		() => new AIDocTypeBuilder(frm).open(),
		__("Actions")
	);
}

// ─── State constants ──────────────────────────────────────────────────────────

const STATE = Object.freeze({
	INITIAL: "initial",
	PASS1_LOADING: "pass1_loading",
	PLAN_REVIEW: "plan_review",
	PLAN_REVISION_LOADING: "plan_revision_loading",
	PASS2_LOADING: "pass2_loading",
	SCHEMA_REVIEW: "schema_review",
	SCHEMA_REVISION_LOADING: "schema_revision_loading",
	EXECUTING: "executing",
	DONE: "done",
});

const API_BASE = "sajeelo_customizations.api.doctype_ai";

// ─── CSS injected once ────────────────────────────────────────────────────────

const BUILDER_CSS_ID = "ai-doctype-builder-css";

function ensureCSS() {
	if (document.getElementById(BUILDER_CSS_ID)) return;
	const style = document.createElement("style");
	style.id = BUILDER_CSS_ID;
	style.textContent = `
.ai-builder { display:flex; flex-direction:column; height:60vh; min-height:360px; }
.ai-builder-thread {
	flex:1; overflow-y:auto; padding:12px 16px;
	border-bottom:1px solid var(--border-color);
	background: var(--bg-color);
}
.ai-msg {
	margin-bottom:14px; padding:10px 14px; border-radius:8px;
	max-width:92%; line-height:1.55; font-size:var(--text-md);
	white-space: pre-wrap; word-wrap: break-word;
}
.ai-msg-user {
	margin-left:auto; background:var(--blue-50, #e8f0fe);
	color:var(--text-color); border-bottom-right-radius:2px;
}
.ai-msg-assistant {
	margin-right:auto; background:var(--fg-color);
	border:1px solid var(--border-color); border-bottom-left-radius:2px;
}
.ai-msg-system {
	margin:0 auto 14px; text-align:center; font-size:var(--text-sm);
	color:var(--text-muted); background:none; padding:4px 0;
}
.ai-msg-role {
	font-size:var(--text-xs); font-weight:600; text-transform:uppercase;
	color:var(--text-muted); margin-bottom:4px;
}
.ai-builder-input-area { padding:10px 16px 14px; }
.ai-ref-bar {
	display:flex; gap:8px; align-items:flex-end; margin-bottom:8px;
	flex-wrap:wrap;
}
.ai-ref-bar .frappe-control { margin-bottom:0 !important; }
.ai-ref-bar .frappe-control .form-group { margin-bottom:0 !important; }
.ai-builder-input-area textarea {
	width:100%; min-height:60px; max-height:140px; resize:vertical;
	border:1px solid var(--border-color); border-radius:6px;
	padding:8px 10px; font-size:var(--text-md);
	font-family:inherit; background:var(--control-bg);
}
.ai-builder-input-area textarea:focus {
	outline:none; border-color:var(--primary);
	box-shadow:0 0 0 1px var(--primary);
}
.ai-builder-actions {
	display:flex; gap:8px; margin-top:8px; justify-content:flex-end;
	flex-wrap:wrap;
}
.ai-builder-actions .btn { min-width:100px; }
.ai-plan-section { margin:6px 0; }
.ai-plan-section h6 {
	font-weight:600; margin:8px 0 4px; color:var(--heading-color);
	font-size:var(--text-sm);
}
.ai-plan-section ul { margin:0 0 4px 18px; padding:0; }
.ai-plan-section li { margin-bottom:2px; }
.ai-plan-badge {
	display:inline-block; padding:1px 8px; border-radius:10px;
	font-size:var(--text-xs); font-weight:500;
}
.ai-plan-badge-new {
	background:var(--yellow-50, #fef7cd); color:var(--yellow-700, #92400e);
}
.ai-plan-badge-exists {
	background:var(--green-50, #d1fae5); color:var(--green-700, #065f46);
}
.ai-schema-field-table {
	width:100%; border-collapse:collapse; font-size:var(--text-sm); margin:6px 0;
}
.ai-schema-field-table th {
	text-align:left; padding:4px 6px; border-bottom:2px solid var(--border-color);
	font-weight:600; color:var(--heading-color);
}
.ai-schema-field-table td {
	padding:3px 6px; border-bottom:1px solid var(--border-color);
}
.ai-schema-child-block {
	margin:10px 0; padding:8px 10px; border-radius:6px;
	border:1px dashed var(--border-color); background:var(--subtle-fg);
}
.ai-loading-dots::after {
	content:''; animation: ai-dots 1.4s infinite;
}
@keyframes ai-dots {
	0%   { content:''; }
	25%  { content:'.'; }
	50%  { content:'..'; }
	75%  { content:'...'; }
}
	`;
	document.head.appendChild(style);
}

// ─── Builder class ────────────────────────────────────────────────────────────

class AIDocTypeBuilder {
	constructor(frm) {
		this.frm = frm;
		this.state = STATE.INITIAL;
		this.messages = [];
		this.conversationHistory = [];
		this.currentPlan = null;
		this.currentSchema = null;
		this.dialog = null;
		this.replaceExistingFields = false;
		this.refBarVisible = false;
		this.refDoctype = null;
		this.refFields = [];
	}

	open() {
		ensureCSS();
		this.dialog = new frappe.ui.Dialog({
			title: __("AI DocType Builder"),
			size: "extra-large",
			minimizable: true,
			static: true,
		});

		this.dialog.$body.empty();
		this.dialog.$body.addClass("p-0");
		this.dialog.get_primary_btn().hide();
		this.dialog.get_secondary_btn().hide();

		const $wrapper = $(`<div class="ai-builder"></div>`);

		this.$thread = $(`<div class="ai-builder-thread"></div>`);
		$wrapper.append(this.$thread);

		const $inputArea = $(`<div class="ai-builder-input-area"></div>`);

		this.$refBar = $(`<div class="ai-ref-bar" style="display:none;"></div>`);
		this._buildRefBar();
		$inputArea.append(this.$refToggle);
		$inputArea.append(this.$refBar);

		this.$textarea = $(`<textarea placeholder="${__("Describe the DocType you want to create...")}"></textarea>`);
		this.$textarea.on("keydown", (e) => {
			if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
				e.preventDefault();
				this._onSendClick();
			}
		});
		$inputArea.append(this.$textarea);

		this.$actions = $(`<div class="ai-builder-actions"></div>`);
		$inputArea.append(this.$actions);

		$wrapper.append($inputArea);
		this.dialog.$body.append($wrapper);

		this.dialog.onhide = () => { this.dialog = null; };
		this.dialog.show();

		this._renderState();
	}

	// ── Reference picker bar ──────────────────────────────────────────────

	_buildRefBar() {
		this.$refToggle = $(`<button class="btn btn-xs btn-default" style="margin-bottom:8px;">${__("@ Reference")}</button>`);
		this.$refToggle.on("click", () => this._toggleRefBar());

		this.$refDoctypeWrapper = $(`<div style="min-width:200px;"></div>`);
		this.$refBar.append(this.$refDoctypeWrapper);

		this.$refFieldWrapper = $(`<div style="min-width:200px;"></div>`);
		this.$refBar.append(this.$refFieldWrapper);

		this.$refInsertBtn = $(`<button class="btn btn-xs btn-primary-light">${__("Insert")}</button>`);
		this.$refInsertBtn.on("click", () => this._insertReference());
		this.$refBar.append(this.$refInsertBtn);

		setTimeout(() => this._initRefControls(), 0);
	}

	_initRefControls() {
		this.refDoctypeControl = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				options: "DocType",
				fieldname: "ref_doctype",
				placeholder: __("Pick DocType"),
				label: __("DocType"),
			},
			parent: this.$refDoctypeWrapper,
			render_input: true,
		});
		this.refDoctypeControl.$input.on("change", () => {
			const val = this.refDoctypeControl.get_value();
			this.refDoctype = val;
			this._loadRefFields(val);
		});
		this.refDoctypeControl.$wrapper.find(".form-group").css("margin-bottom", "0");

		this.refFieldControl = frappe.ui.form.make_control({
			df: {
				fieldtype: "Select",
				fieldname: "ref_field",
				placeholder: __("Pick field (optional)"),
				label: __("Field"),
				options: [],
			},
			parent: this.$refFieldWrapper,
			render_input: true,
		});
		this.refFieldControl.$wrapper.find(".form-group").css("margin-bottom", "0");
	}

	_toggleRefBar() {
		this.refBarVisible = !this.refBarVisible;
		this.$refBar.toggle(this.refBarVisible);
		this.$refToggle.toggleClass("btn-primary-light", this.refBarVisible);
	}

	_loadRefFields(doctypeName) {
		this.refFields = [];
		this.refFieldControl.df.options = "";
		this.refFieldControl.refresh();
		if (!doctypeName) return;

		frappe.call({
			method: `${API_BASE}.get_reference_fields`,
			args: { doctype_name: doctypeName },
			callback: (r) => {
				const fields = r?.message || [];
				this.refFields = fields;
				const opts = [""].concat(fields.map((f) => f.fieldname));
				this.refFieldControl.df.options = opts.join("\n");
				this.refFieldControl.refresh();
			},
		});
	}

	_insertReference() {
		const dt = this.refDoctype;
		if (!dt) {
			frappe.show_alert({ message: __("Select a DocType first"), indicator: "orange" });
			return;
		}
		const field = this.refFieldControl.get_value();
		const tag = field ? `@[${dt}.${field}]` : `@[${dt}]`;

		const ta = this.$textarea[0];
		const start = ta.selectionStart;
		const end = ta.selectionEnd;
		const text = ta.value;
		ta.value = text.substring(0, start) + tag + text.substring(end);
		ta.selectionStart = ta.selectionEnd = start + tag.length;
		ta.focus();
	}

	// ── State machine ─────────────────────────────────────────────────────

	_setState(newState) {
		this.state = newState;
		this._renderState();
	}

	_renderState() {
		this._renderThread();
		this._renderActions();
		this._updateTextarea();
	}

	_updateTextarea() {
		const loading = [
			STATE.PASS1_LOADING,
			STATE.PLAN_REVISION_LOADING,
			STATE.PASS2_LOADING,
			STATE.SCHEMA_REVISION_LOADING,
			STATE.EXECUTING,
		].includes(this.state);
		this.$textarea.prop("disabled", loading || this.state === STATE.DONE);

		if (this.state === STATE.INITIAL) {
			this.$textarea.attr("placeholder", __("Describe the DocType you want to create..."));
		} else if (this.state === STATE.PLAN_REVIEW || this.state === STATE.SCHEMA_REVIEW) {
			this.$textarea.attr(
				"placeholder",
				__("Type a revision or click Confirm to proceed... (Ctrl+Enter to send)")
			);
		} else if (this.state === STATE.DONE) {
			this.$textarea.attr("placeholder", __("Done! Blueprint has been applied to the form."));
		}
	}

	// ── Thread rendering ──────────────────────────────────────────────────

	_renderThread() {
		this.$thread.empty();
		for (const msg of this.messages) {
			this.$thread.append(this._renderMessage(msg));
		}

		if (this.state === STATE.PASS1_LOADING) {
			this.$thread.append(this._loadingBubble(__("Analyzing your requirements and system catalog")));
		} else if (this.state === STATE.PLAN_REVISION_LOADING) {
			this.$thread.append(this._loadingBubble(__("Revising the plan")));
		} else if (this.state === STATE.PASS2_LOADING) {
			this.$thread.append(this._loadingBubble(__("Generating complete schema")));
		} else if (this.state === STATE.SCHEMA_REVISION_LOADING) {
			this.$thread.append(this._loadingBubble(__("Revising the schema")));
		} else if (this.state === STATE.EXECUTING) {
			this.$thread.append(this._loadingBubble(__("Creating dependencies and applying blueprint")));
		}

		this.$thread.scrollTop(this.$thread[0].scrollHeight);
	}

	_loadingBubble(label) {
		return $(`<div class="ai-msg ai-msg-assistant">
			<div class="ai-msg-role">AI</div>
			<span>${frappe.utils.escape_html(label)}</span><span class="ai-loading-dots"></span>
		</div>`);
	}

	_renderMessage(msg) {
		const cssClass = `ai-msg ai-msg-${msg.role}`;
		if (msg.role === "system") {
			return $(`<div class="${cssClass}">${frappe.utils.escape_html(msg.text)}</div>`);
		}

		const roleLabel = msg.role === "user" ? __("You") : __("AI");
		const $el = $(`<div class="${cssClass}">
			<div class="ai-msg-role">${roleLabel}</div>
			<div class="ai-msg-body"></div>
		</div>`);

		if (msg.html) {
			$el.find(".ai-msg-body").html(msg.html);
		} else {
			$el.find(".ai-msg-body").text(msg.text || "");
		}
		return $el;
	}

	// ── Action buttons ────────────────────────────────────────────────────

	_renderActions() {
		this.$actions.empty();

		if (this.state === STATE.INITIAL) {
			this._addBtn(__("Generate Plan"), "btn-primary", () => this._onInitialSubmit());
			this._addCheckbox();
		} else if (this.state === STATE.PLAN_REVIEW) {
			this._addBtn(__("Send Revision"), "btn-default", () => this._onSendClick());
			this._addBtn(__("Confirm Plan"), "btn-primary", () => this._onConfirmPlan());
		} else if (this.state === STATE.SCHEMA_REVIEW) {
			this._addBtn(__("Send Revision"), "btn-default", () => this._onSendClick());
			this._addBtn(__("Create DocType"), "btn-primary", () => this._onConfirmSchema());
		}
	}

	_addBtn(label, cls, handler) {
		const $btn = $(`<button class="btn ${cls} btn-sm">${label}</button>`);
		$btn.on("click", handler);
		this.$actions.append($btn);
	}

	_addCheckbox() {
		const id = "ai-replace-fields-" + Date.now();
		const $chk = $(`<label class="d-flex align-items-center gap-1 text-muted"
			style="font-size:var(--text-sm); margin:0; cursor:pointer;">
			<input type="checkbox" id="${id}" style="margin-right:4px;">
			${__("Replace existing fields")}
		</label>`);
		$chk.find("input").on("change", (e) => {
			this.replaceExistingFields = e.target.checked;
		});
		this.$actions.prepend($chk);
	}

	// ── User actions ──────────────────────────────────────────────────────

	_onSendClick() {
		if (this.state === STATE.INITIAL) {
			this._onInitialSubmit();
		} else if (this.state === STATE.PLAN_REVIEW) {
			this._sendRevision("plan");
		} else if (this.state === STATE.SCHEMA_REVIEW) {
			this._sendRevision("schema");
		}
	}

	_onInitialSubmit() {
		const prompt = (this.$textarea.val() || "").trim();
		if (!prompt) {
			frappe.show_alert({ message: __("Please describe your use case"), indicator: "orange" });
			return;
		}
		this._addUserMessage(prompt);
		this.$textarea.val("");
		this._setState(STATE.PASS1_LOADING);
		this._callPass1(prompt);
	}

	_onConfirmPlan() {
		this._addSystemMessage(__("Plan confirmed — generating schema..."));
		this._setState(STATE.PASS2_LOADING);
		this._callPass2();
	}

	_onConfirmSchema() {
		this._addSystemMessage(__("Schema confirmed — creating dependencies..."));
		this._setState(STATE.EXECUTING);
		this._callExecute();
	}

	_sendRevision(phase) {
		const text = (this.$textarea.val() || "").trim();
		if (!text) {
			frappe.show_alert({ message: __("Type your revision first"), indicator: "orange" });
			return;
		}
		this._addUserMessage(text);
		this.$textarea.val("");
		const loadingState =
			phase === "plan" ? STATE.PLAN_REVISION_LOADING : STATE.SCHEMA_REVISION_LOADING;
		this._setState(loadingState);
		this._callRevise(text, phase);
	}

	// ── Message helpers ───────────────────────────────────────────────────

	_addUserMessage(text) {
		this.messages.push({ role: "user", text });
	}

	_addAssistantMessage(text, html) {
		this.messages.push({ role: "assistant", text: text || "", html: html || "" });
	}

	_addSystemMessage(text) {
		this.messages.push({ role: "system", text });
	}

	// ── API calls ─────────────────────────────────────────────────────────

	_callPass1(prompt) {
		frappe.call({
			method: `${API_BASE}.pass1_discover`,
			args: {
				prompt,
				doctype_name: this.frm.doc.name,
				istable: this.frm.doc.istable ? 1 : 0,
			},
			callback: (r) => {
				const { plan, conversation_history } = r?.message || {};
				if (!plan) {
					this._addAssistantMessage(__("Failed to generate a plan. Please try again."));
					this._setState(STATE.INITIAL);
					return;
				}
				this.currentPlan = plan;
				this.conversationHistory = conversation_history || [];
				this._addAssistantMessage(null, this._renderPlanHTML(plan));
				this._setState(STATE.PLAN_REVIEW);
			},
			error: () => {
				this._addAssistantMessage(__("An error occurred. Please try again."));
				this._setState(STATE.INITIAL);
			},
		});
	}

	_callPass2() {
		frappe.call({
			method: `${API_BASE}.pass2_generate`,
			args: {
				plan_json: JSON.stringify(this.currentPlan),
				conversation_history: JSON.stringify(this.conversationHistory),
			},
			callback: (r) => {
				const { schema, conversation_history } = r?.message || {};
				if (!schema) {
					this._addAssistantMessage(__("Failed to generate schema. Please try again."));
					this._setState(STATE.PLAN_REVIEW);
					return;
				}
				this.currentSchema = schema;
				this.conversationHistory = conversation_history || this.conversationHistory;
				this._addAssistantMessage(null, this._renderSchemaHTML(schema));
				this._setState(STATE.SCHEMA_REVIEW);
			},
			error: () => {
				this._addAssistantMessage(__("An error occurred. Please try again."));
				this._setState(STATE.PLAN_REVIEW);
			},
		});
	}

	_callRevise(userMessage, phase) {
		const currentData = phase === "plan" ? this.currentPlan : this.currentSchema;
		frappe.call({
			method: `${API_BASE}.chat_revise`,
			args: {
				user_message: userMessage,
				conversation_history: JSON.stringify(this.conversationHistory),
				current_phase: phase,
				current_data: JSON.stringify(currentData),
			},
			callback: (r) => {
				const data = r?.message || {};
				const updatedData = data[phase];
				this.conversationHistory = data.conversation_history || this.conversationHistory;

				if (!updatedData) {
					this._addAssistantMessage(__("Could not process revision. Please try again."));
					this._setState(phase === "plan" ? STATE.PLAN_REVIEW : STATE.SCHEMA_REVIEW);
					return;
				}

				if (phase === "plan") {
					this.currentPlan = updatedData;
					this._addAssistantMessage(null, this._renderPlanHTML(updatedData));
					this._setState(STATE.PLAN_REVIEW);
				} else {
					this.currentSchema = updatedData;
					this._addAssistantMessage(null, this._renderSchemaHTML(updatedData));
					this._setState(STATE.SCHEMA_REVIEW);
				}
			},
			error: () => {
				this._addAssistantMessage(__("An error occurred. Please try again."));
				this._setState(phase === "plan" ? STATE.PLAN_REVIEW : STATE.SCHEMA_REVIEW);
			},
		});
	}

	_callExecute() {
		frappe.call({
			method: `${API_BASE}.execute_plan`,
			args: { final_schema: JSON.stringify(this.currentSchema) },
			callback: (r) => {
				const { blueprint, auto_created } = r?.message || {};
				if (!blueprint || !Array.isArray(blueprint.fields)) {
					this._addAssistantMessage(__("Execution failed. The schema may be invalid."));
					this._setState(STATE.SCHEMA_REVIEW);
					return;
				}
				this._applyBlueprint(blueprint);
				this._addSystemMessage(this._buildSuccessText(auto_created));
				this._setState(STATE.DONE);
			},
			error: () => {
				this._addAssistantMessage(__("Execution failed. Please try again."));
				this._setState(STATE.SCHEMA_REVIEW);
			},
		});
	}

	// ── Plan rendering ────────────────────────────────────────────────────

	_renderPlanHTML(plan) {
		const esc = frappe.utils.escape_html;
		let html = `<div class="ai-plan-section">`;

		html += `<p>${esc(plan.summary || "")}</p>`;

		const modExists = plan.module_exists;
		const modBadge = modExists
			? `<span class="ai-plan-badge ai-plan-badge-exists">${__("exists")}</span>`
			: `<span class="ai-plan-badge ai-plan-badge-new">${__("will be created")}</span>`;
		html += `<h6>${__("Module")}: ${esc(plan.module || "Custom")} ${modBadge}</h6>`;

		const refs = plan.referenced_doctypes || [];
		if (refs.length) {
			html += `<h6>${__("Referenced DocTypes")}</h6><ul>`;
			for (const r of refs) {
				html += `<li><strong>${esc(r.name)}</strong>: ${esc(r.reason || "")}</li>`;
			}
			html += `</ul>`;
		}

		const children = plan.child_tables_needed || [];
		if (children.length) {
			html += `<h6>${__("Child Tables to Create")}</h6><ul>`;
			for (const c of children) {
				html += `<li><strong>${esc(c.name)}</strong>: ${esc(c.purpose || "")}</li>`;
			}
			html += `</ul>`;
		}

		const keyFields = plan.key_fields_planned || [];
		if (keyFields.length) {
			html += `<h6>${__("Key Fields Planned")}</h6><ul>`;
			for (const f of keyFields) {
				html += `<li>${esc(f)}</li>`;
			}
			html += `</ul>`;
		}

		html += `</div>`;
		return html;
	}

	// ── Schema rendering ──────────────────────────────────────────────────

	_renderSchemaHTML(schema) {
		const esc = frappe.utils.escape_html;
		let html = `<div class="ai-plan-section">`;

		html += `<p>${esc(schema.summary || "")}</p>`;
		html += `<h6>${__("Module")}: ${esc(schema.module || "Custom")}</h6>`;

		const main = schema.main_doctype || {};
		if (main.description) {
			html += `<p><em>${esc(main.description)}</em></p>`;
		}

		const metaParts = [];
		if (main.autoname) metaParts.push(`${__("Naming")}: ${esc(main.autoname)}`);
		if (main.is_submittable) metaParts.push(__("Submittable"));
		if (main.issingle) metaParts.push(__("Single"));
		if (main.quick_entry) metaParts.push(__("Quick Entry"));
		if (main.track_changes) metaParts.push(__("Track Changes"));
		if (metaParts.length) {
			html += `<p class="text-muted" style="font-size:var(--text-sm)">${metaParts.join(" · ")}</p>`;
		}

		html += this._renderFieldTable(main.fields || [], __("Main DocType Fields"));

		const children = schema.child_doctypes || [];
		for (const child of children) {
			html += `<div class="ai-schema-child-block">`;
			html += `<h6>${__("Child Table")}: ${esc(child.name || "Unnamed")}</h6>`;
			if (child.description) {
				html += `<p style="font-size:var(--text-sm)">${esc(child.description)}</p>`;
			}
			html += this._renderFieldTable(child.fields || []);
			html += `</div>`;
		}

		html += `</div>`;
		return html;
	}

	_renderFieldTable(fields, title) {
		if (!fields.length) return "";
		const esc = frappe.utils.escape_html;

		let html = "";
		if (title) html += `<h6>${esc(title)}</h6>`;
		html += `<table class="ai-schema-field-table">
			<thead><tr>
				<th>${__("Label")}</th>
				<th>${__("Fieldname")}</th>
				<th>${__("Type")}</th>
				<th>${__("Options")}</th>
				<th>${__("Reqd")}</th>
			</tr></thead><tbody>`;

		for (const f of fields) {
			const reqd = f.reqd ? "✓" : "";
			html += `<tr>
				<td>${esc(f.label || "")}</td>
				<td><code>${esc(f.fieldname || "")}</code></td>
				<td>${esc(f.fieldtype || "")}</td>
				<td>${esc(f.options || "")}</td>
				<td>${reqd}</td>
			</tr>`;
		}

		html += `</tbody></table>`;
		return html;
	}

	// ── Blueprint application ─────────────────────────────────────────────

	_applyBlueprint(blueprint) {
		const metadataKeys = [
			"description", "module", "autoname", "issingle", "istable",
			"is_submittable", "quick_entry", "track_changes", "allow_rename",
		];

		metadataKeys.forEach((key) => {
			if (Object.prototype.hasOwnProperty.call(blueprint, key)) {
				this.frm.set_value(key, blueprint[key]);
			}
		});

		if (this.replaceExistingFields) {
			this.frm.clear_table("fields");
		}

		(blueprint.fields || []).forEach((field) => {
			this.frm.add_child("fields", this._normalizeField(field));
		});

		this.frm.refresh_field("fields");
		this.frm.dirty();

		if (frappe.form_builder?.store && frappe.form_builder.doctype === this.frm.doc.name) {
			frappe.form_builder.store.fetch();
		}
	}

	_normalizeField(field) {
		const allowedKeys = [
			"label", "fieldtype", "fieldname", "options", "description", "default",
			"reqd", "hidden", "in_list_view", "in_standard_filter", "in_global_search",
			"read_only", "depends_on", "mandatory_depends_on", "read_only_depends_on",
			"fetch_from", "translatable", "length", "precision",
		];

		const clean = {};
		allowedKeys.forEach((key) => {
			if (Object.prototype.hasOwnProperty.call(field, key)) {
				clean[key] = field[key];
			}
		});

		if (!clean.fieldtype) clean.fieldtype = "Data";

		if (!clean.fieldname && !["Section Break", "Column Break", "Tab Break"].includes(clean.fieldtype)) {
			clean.fieldname = frappe.scrub(clean.label || clean.fieldtype);
		}

		if (!clean.label) {
			clean.label = clean.fieldname ? frappe.model.unscrub(clean.fieldname) : clean.fieldtype;
		}

		return clean;
	}

	_buildSuccessText(autoCreated) {
		const parts = [__("Blueprint applied to form. Review the fields and click Save.")];
		if (autoCreated?.modules?.length) {
			parts.push(__("Modules created: ") + autoCreated.modules.join(", "));
		}
		if (autoCreated?.doctypes?.length) {
			parts.push(__("Child DocTypes created: ") + autoCreated.doctypes.join(", "));
		}
		return parts.join("\n");
	}
}
