frappe.pages["ai-doctype-studio"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("AI DocType Studio"),
		single_column: true,
	});
	page.main.addClass("p-0");
	wrapper.studio = new AIDocTypeStudio(page);
};

frappe.pages["ai-doctype-studio"].on_page_show = function (wrapper) {
	if (wrapper.studio) wrapper.studio.onShow();
};

const API = "sajeelo_customizations.api.studio_api";

const STATE = Object.freeze({
	NO_SESSION: "no_session",
	INITIAL: "initial",
	PASS1_LOADING: "pass1_loading",
	CLARIFYING: "clarifying",
	CLARIFICATION_LOADING: "clarification_loading",
	PLAN_REVIEW: "plan_review",
	PLAN_REVISION_LOADING: "plan_revision_loading",
	VARIANT_REVIEW: "variant_review",
	PASS2_LOADING: "pass2_loading",
	SCHEMA_REVIEW: "schema_review",
	SCHEMA_REVISION_LOADING: "schema_revision_loading",
	PARTIAL_LOADING: "partial_loading",
	EXECUTING: "executing",
	DONE: "done",
});

class AIDocTypeStudio {
	constructor(page) {
		this.page = page;
		this.state = STATE.NO_SESSION;
		this.sessions = [];
		this.session = null;
		this.plan = null;
		this.schema = null;
		this.messages = [];
		this.versions = [];
		this.partialTarget = null;
		this.clarificationQuestions = [];
		this.variants = [];
		this.generateVariants = false;
		this.includeWorkflow = false;
		this._buildLayout();
		this._loadSessions();
		this._render();
	}

	onShow() {
		const route = frappe.get_route();
		if (route.length > 1 && route[1]) {
			const name = route[1];
			if (!this.session || this.session.name !== name) {
				this._loadSession(name);
			}
		}
	}

	// ── Layout ──────────────────────────────────────────────────────────

	_buildLayout() {
		this.page.main.empty();
		this.$root = $(`<div class="studio-layout"></div>`);

		this.$sidebar = $(`<div class="studio-sidebar"></div>`);
		this._buildSidebar();

		this.$chat = $(`<div class="studio-chat"></div>`);
		this._buildChat();

		this.$inspector = $(`<div class="studio-inspector"></div>`);

		this.$root.append(this.$sidebar, this.$chat, this.$inspector);
		this.page.main.append(this.$root);
	}

	_buildSidebar() {
		const $header = $(`<div class="studio-sidebar-header"></div>`);
		const $btn = $(`<button class="btn btn-primary btn-sm">${__("New Session")}</button>`);
		$btn.on("click", () => this._startNewSession());
		$header.append($btn);

		const $search = $(`<div class="studio-sidebar-search">
			<input type="text" placeholder="${__("Search sessions...")}">
		</div>`);
		this.$searchInput = $search.find("input");
		this.$searchInput.on("input", () => this._filterSessions());

		this.$sessionList = $(`<div class="studio-session-list"></div>`);

		this.$sidebar.append($header, $search, this.$sessionList);
	}

	_buildChat() {
		this.$thread = $(`<div class="studio-chat-thread"></div>`);

		this.$inputArea = $(`<div class="studio-input-area"></div>`);

		this.$toggleRow = $(`<div class="studio-toggle-row"></div>`);

		this.$refToggle = $(`<button class="btn btn-xs btn-default">${__("@ Reference")}</button>`);
		this.$refToggle.on("click", () => this._toggleRefBar());

		this.$variantsToggle = $(`<label class="studio-variants-toggle">
			<input type="checkbox" class="studio-variants-checkbox">
			<span class="studio-variants-slider"></span>
			<span class="studio-variants-label">${__("Generate Variants")}</span>
		</label>`);
		this.$variantsCheckbox = this.$variantsToggle.find("input");
		this.$variantsCheckbox.on("change", () => {
			this.generateVariants = this.$variantsCheckbox.prop("checked");
		});

		this.$workflowToggle = $(`<label class="studio-variants-toggle">
			<input type="checkbox" class="studio-variants-checkbox">
			<span class="studio-variants-slider"></span>
			<span class="studio-variants-label">${__("Include Workflow")}</span>
		</label>`);
		this.$workflowCheckbox = this.$workflowToggle.find("input");
		this.$workflowCheckbox.on("change", () => {
			this.includeWorkflow = this.$workflowCheckbox.prop("checked");
		});

		this.$toggleRow.append(this.$refToggle, this.$workflowToggle, this.$variantsToggle);

		this.$refBar = $(`<div class="studio-ref-bar" style="display:none"></div>`);
		this._buildRefBar();

		this.$textarea = $(`<textarea placeholder="${__("Describe the DocType you want to create...")}"></textarea>`);
		this.$textarea.on("keydown", (e) => {
			if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
				e.preventDefault();
				this._onSend();
			}
		});

		this.$actions = $(`<div class="studio-actions"></div>`);

		this.$inputArea.append(this.$toggleRow, this.$refBar, this.$textarea, this.$actions);
		this.$chat.append(this.$thread, this.$inputArea);
	}

	_buildRefBar() {
		this.$refDtWrap = $(`<div style="min-width:200px"></div>`);
		this.$refFieldWrap = $(`<div style="min-width:200px"></div>`);
		const $insertBtn = $(`<button class="btn btn-xs btn-primary-light">${__("Insert")}</button>`);
		$insertBtn.on("click", () => this._insertRef());
		this.$refBar.append(this.$refDtWrap, this.$refFieldWrap, $insertBtn);

		setTimeout(() => {
			this.refDtCtrl = frappe.ui.form.make_control({
				df: { fieldtype: "Link", options: "DocType", fieldname: "ref_dt", placeholder: __("Pick DocType"), label: __("DocType") },
				parent: this.$refDtWrap, render_input: true,
			});
			this.refDtCtrl.$input.on("change", () => this._loadRefFields(this.refDtCtrl.get_value()));
			this.refDtCtrl.$wrapper.find(".form-group").css("margin-bottom", "0");

			this.refFieldCtrl = frappe.ui.form.make_control({
				df: { fieldtype: "Select", fieldname: "ref_field", placeholder: __("Field (optional)"), label: __("Field"), options: [] },
				parent: this.$refFieldWrap, render_input: true,
			});
			this.refFieldCtrl.$wrapper.find(".form-group").css("margin-bottom", "0");
		}, 0);
	}

	_toggleRefBar() {
		this._refVisible = !this._refVisible;
		this.$refBar.toggle(this._refVisible);
		this.$refToggle.toggleClass("btn-primary-light", this._refVisible);
	}

	_loadRefFields(dt) {
		if (!dt) { this.refFieldCtrl.df.options = ""; this.refFieldCtrl.refresh(); return; }
		frappe.call({
			method: "sajeelo_customizations.api.doctype_ai.get_reference_fields",
			args: { doctype_name: dt },
			callback: (r) => {
				const fields = r?.message || [];
				this.refFieldCtrl.df.options = [""].concat(fields.map(f => f.fieldname)).join("\n");
				this.refFieldCtrl.refresh();
			},
		});
	}

	_insertRef() {
		const dt = this.refDtCtrl?.get_value();
		if (!dt) { frappe.show_alert({ message: __("Select a DocType first"), indicator: "orange" }); return; }
		const field = this.refFieldCtrl?.get_value();
		const tag = field ? `@[${dt}.${field}]` : `@[${dt}]`;
		const ta = this.$textarea[0];
		const start = ta.selectionStart, end = ta.selectionEnd;
		ta.value = ta.value.substring(0, start) + tag + ta.value.substring(end);
		ta.selectionStart = ta.selectionEnd = start + tag.length;
		ta.focus();
	}

	// ── Sessions list ───────────────────────────────────────────────────

	_loadSessions() {
		frappe.call({
			method: `${API}.get_sessions`,
			callback: (r) => {
				this.sessions = r?.message || [];
				this._renderSessionList();
			},
		});
	}

	_renderSessionList() {
		this.$sessionList.empty();
		const q = (this.$searchInput?.val() || "").toLowerCase();
		const filtered = q ? this.sessions.filter(s => (s.session_title || "").toLowerCase().includes(q)) : this.sessions;

		if (!filtered.length) {
			this.$sessionList.html(`<div class="studio-empty-state">
				<div class="icon">${frappe.utils.icon("chat", "xl")}</div>
				<div>${__("No sessions yet")}</div>
				<div class="text-muted">${__("Click New Session to get started")}</div>
			</div>`);
			return;
		}

		for (const s of filtered) {
			const active = this.session && this.session.name === s.name ? "active" : "";
			const $item = $(`<div class="studio-session-item ${active}" data-name="${s.name}">
				<div class="studio-session-title">${frappe.utils.escape_html(s.session_title || "Untitled")}</div>
				<div class="studio-session-meta">
					<span class="studio-indicator studio-indicator-${this._statusColor(s.status)}">${frappe.utils.escape_html(s.status || "Draft")}</span>
					<span>${frappe.datetime.prettyDate(s.modified)}</span>
				</div>
			</div>`);
			$item.on("click", () => this._loadSession(s.name));
			this.$sessionList.append($item);
		}
	}

	_filterSessions() {
		this._renderSessionList();
	}

	_statusColor(status) {
		const map = { Draft: "gray", Clarifying: "blue", Planning: "blue", Planned: "blue", Generating: "blue", Generated: "orange", Applying: "orange", Applied: "green", Failed: "red" };
		return map[status] || "gray";
	}

	_phaseLabel(phase) {
		const map = { initial: __("Initial"), clarifying: __("Clarifying"), plan: __("Plan Review"), schema: __("Schema Review"), done: __("Done") };
		return map[phase] || phase;
	}

	// ── Load / create session ───────────────────────────────────────────

	_startNewSession() {
		this.session = null;
		this.plan = null;
		this.schema = null;
		this.messages = [];
		this.versions = [];
		this.clarificationQuestions = [];
		this.variants = [];
		this.includeWorkflow = false;
		this.$workflowCheckbox.prop("checked", false);
		this._setState(STATE.INITIAL);
		frappe.set_route("ai-doctype-studio");
		this._renderSessionList();
	}

	_loadSession(name) {
		frappe.call({
			method: `${API}.get_session`,
			args: { session_name: name },
			callback: (r) => {
				const data = r?.message;
				if (!data) { frappe.show_alert({ message: __("Session not found"), indicator: "red" }); return; }
				this.session = data;
				this.plan = data.plan;
				this.schema = data.schema;
				this.messages = (data.messages || []).map(m => ({
					role: m.role,
					text: m.message_text || "",
					html: m.message_html || "",
				}));
				this.versions = data.versions || [];

				this.includeWorkflow = !!data.include_workflow;
				this.$workflowCheckbox.prop("checked", this.includeWorkflow);

				if (data.clarification) {
					this.clarificationQuestions = data.clarification.questions || [];
				}

				const planData = data.plan || {};
				if (planData.variants) {
					this.variants = planData.variants;
				}

				const phase = data.current_phase;
				if (phase === "done") this._setState(STATE.DONE);
				else if (phase === "schema") this._setState(STATE.SCHEMA_REVIEW);
				else if (phase === "plan") {
					if (this.variants.length) {
						this._setState(STATE.VARIANT_REVIEW);
					} else {
						this._setState(STATE.PLAN_REVIEW);
					}
				}
				else if (phase === "clarifying") this._setState(STATE.CLARIFYING);
				else this._setState(STATE.INITIAL);

				frappe.set_route("ai-doctype-studio", name);
				this._renderSessionList();
			},
		});
	}

	_updateSessionFromResponse(resp) {
		if (resp.session) {
			this.session = Object.assign(this.session || {}, resp.session);
		}
		if (resp.plan) this.plan = resp.plan;
		if (resp.schema) this.schema = resp.schema;
		this._renderSessionList();
		this._refreshVersions();
	}

	_refreshVersions() {
		if (!this.session?.name) return;
		frappe.call({
			method: `${API}.get_versions`,
			args: { session_name: this.session.name },
			callback: (r) => { this.versions = r?.message || []; this._renderInspector(); },
		});
	}

	// ── State machine ───────────────────────────────────────────────────

	_setState(s) {
		this.state = s;
		this._render();
	}

	_render() {
		this._renderThread();
		this._renderActions();
		this._renderTextarea();
		this._renderInspector();
	}

	_renderTextarea() {
		const loading = [STATE.PASS1_LOADING, STATE.CLARIFICATION_LOADING, STATE.PLAN_REVISION_LOADING, STATE.PASS2_LOADING, STATE.SCHEMA_REVISION_LOADING, STATE.PARTIAL_LOADING, STATE.EXECUTING].includes(this.state);
		const hiddenStates = [STATE.CLARIFYING, STATE.VARIANT_REVIEW];
		this.$textarea.prop("disabled", loading || this.state === STATE.DONE || this.state === STATE.NO_SESSION || hiddenStates.includes(this.state));

		if (hiddenStates.includes(this.state)) {
			this.$textarea.hide();
		} else {
			this.$textarea.show();
		}

		this.$toggleRow.toggle(this.state !== STATE.NO_SESSION);
		this.$variantsToggle.toggle(this.state === STATE.CLARIFYING);
		this.$workflowToggle.toggle([STATE.INITIAL, STATE.CLARIFYING].includes(this.state));

		const placeholders = {
			[STATE.NO_SESSION]: __("Select or create a session to begin..."),
			[STATE.INITIAL]: __("Describe the DocType you want to create..."),
			[STATE.PLAN_REVIEW]: __("Type a revision or click Confirm Plan to proceed... (Ctrl+Enter)"),
			[STATE.SCHEMA_REVIEW]: __("Type a revision or click Create DocType... (Ctrl+Enter)"),
			[STATE.DONE]: __("Done! DocType blueprint has been applied."),
		};
		this.$textarea.attr("placeholder", placeholders[this.state] || __("Processing..."));
	}

	// ── Thread rendering ────────────────────────────────────────────────

	_renderThread() {
		this.$thread.empty();

		if (this.state === STATE.NO_SESSION) {
			this.$thread.html(`<div class="studio-chat-welcome">
				<h3>${__("AI DocType Studio")}</h3>
				<p>${__("Select a session from the sidebar or create a new one to start designing DocTypes with AI.")}</p>
			</div>`);
			return;
		}

		if (this.state === STATE.INITIAL && !this.messages.length) {
			this.$thread.html(`<div class="studio-chat-welcome">
				<h3>${__("New Session")}</h3>
				<p>${__("Describe the DocType you want to create. The AI will analyze your requirements and produce a complete structure.")}</p>
			</div>`);
			return;
		}

		for (const msg of this.messages) {
			this.$thread.append(this._renderMsg(msg));
		}

		if (this.state === STATE.CLARIFYING && this.clarificationQuestions.length) {
			this.$thread.append(this._renderClarificationForm());
		}

		if (this.state === STATE.VARIANT_REVIEW && this.variants.length) {
			this.$thread.append(this._renderVariantCards());
		}

		if (this.plan && this.state === STATE.PLAN_REVIEW) {
			const last = this.$thread.children().last();
			if (last.length && !last.find(".studio-plan-section").length) {
				this.$thread.append(this._renderMsg({ role: "assistant", html: this._planHTML(this.plan) }));
			}
		}

		if (this.schema && (this.state === STATE.SCHEMA_REVIEW || this.state === STATE.DONE)) {
			const last = this.$thread.children().last();
			if (last.length && !last.find(".studio-field-table").length) {
				this.$thread.append(this._renderMsg({ role: "assistant", html: this._schemaHTML(this.schema) }));
			}
		}

		const loadingLabels = {
			[STATE.PASS1_LOADING]: __("Analyzing requirements and generating clarifying questions"),
			[STATE.CLARIFICATION_LOADING]: __("Generating plan from your answers"),
			[STATE.PLAN_REVISION_LOADING]: __("Revising the plan"),
			[STATE.PASS2_LOADING]: __("Generating complete schema"),
			[STATE.SCHEMA_REVISION_LOADING]: __("Revising the schema"),
			[STATE.PARTIAL_LOADING]: __("Regenerating section"),
			[STATE.EXECUTING]: __("Creating dependencies and applying blueprint"),
		};
		if (loadingLabels[this.state]) {
			this.$thread.append($(`<div class="studio-msg studio-msg-assistant">
				<div class="studio-msg-role">${__("Sajju")}</div>
				<span>${frappe.utils.escape_html(loadingLabels[this.state])}</span><span class="studio-loading-dots"></span>
			</div>`));
		}

		this.$thread.scrollTop(this.$thread[0].scrollHeight);
	}

	_renderMsg(msg) {
		const cls = `studio-msg studio-msg-${msg.role}`;
		if (msg.role === "system") {
			return $(`<div class="${cls}">${frappe.utils.escape_html(msg.text)}</div>`);
		}
		const label = msg.role === "user" ? __("You") : __("Sajju");
		const $el = $(`<div class="${cls}"><div class="studio-msg-role">${label}</div><div class="studio-msg-body"></div></div>`);
		if (msg.html) {
			$el.find(".studio-msg-body").html(msg.html);
		} else {
			$el.find(".studio-msg-body").text(msg.text || "");
		}
		return $el;
	}

	// ── Clarification form ──────────────────────────────────────────────

	_renderClarificationForm() {
		const esc = frappe.utils.escape_html;
		const $form = $(`<div class="studio-clarification-form">
			<div class="studio-clarification-header">${__("Please answer these questions to help generate a better plan:")}</div>
		</div>`);

		for (const q of this.clarificationQuestions) {
			const hint = q.hint ? `<div class="studio-clarification-hint">${esc(q.hint)}</div>` : "";
			const $qBlock = $(`<div class="studio-clarification-question" data-qid="${esc(q.id)}">
				<label class="studio-clarification-label">${esc(q.question)}</label>
				${hint}
				<textarea class="studio-clarification-answer" rows="2" placeholder="${__("Your answer...")}"></textarea>
			</div>`);
			$form.append($qBlock);
		}

		const $submitRow = $(`<div class="studio-clarification-actions"></div>`);
		const $submitBtn = $(`<button class="btn btn-primary btn-sm">${__("Submit Answers")}</button>`);
		$submitBtn.on("click", () => this._onSubmitClarification());
		$submitRow.append($submitBtn);
		$form.append($submitRow);

		return $form;
	}

	// ── Variant cards ───────────────────────────────────────────────────

	_renderVariantCards() {
		const esc = frappe.utils.escape_html;
		const $container = $(`<div class="studio-variant-container">
			<div class="studio-variant-header">${__("Choose a plan variant:")}</div>
			<div class="studio-variant-cards"></div>
		</div>`);

		const $cards = $container.find(".studio-variant-cards");
		const levelConfig = {
			basic: { label: __("Basic"), color: "green" },
			intermediate: { label: __("Intermediate"), color: "blue" },
			advanced: { label: __("Advanced"), color: "orange" },
		};

		for (let i = 0; i < this.variants.length; i++) {
			const v = this.variants[i];
			const level = v.level || "unknown";
			const plan = v.plan || v;
			const config = levelConfig[level] || { label: level, color: "gray" };

			const refs = (plan.referenced_doctypes || []).length;
			const children = (plan.child_tables_needed || []).length;
			const fields = (plan.key_fields_planned || []).length;

			const $card = $(`<div class="studio-variant-card" data-index="${i}">
				<div class="studio-variant-badge studio-variant-badge-${esc(level)}">${config.label}</div>
				<div class="studio-variant-summary">${esc(plan.summary || "")}</div>
				<div class="studio-variant-stats">
					<span>${fields} ${__("fields")}</span>
					<span>${children} ${__("child tables")}</span>
					<span>${refs} ${__("references")}</span>
				</div>
				<button class="btn btn-sm btn-default studio-variant-select">${__("Select")}</button>
			</div>`);

			$card.find(".studio-variant-select").on("click", () => this._onSelectVariant(i));
			$cards.append($card);
		}

		return $container;
	}

	// ── Action buttons ──────────────────────────────────────────────────

	_renderActions() {
		this.$actions.empty();
		if (this.state === STATE.INITIAL) {
			this._addBtn(__("Generate Plan"), "btn-primary", () => this._onSubmitPrompt());
		} else if (this.state === STATE.PLAN_REVIEW) {
			this._addBtn(__("Send Revision"), "btn-default", () => this._onSend());
			this._addBtn(__("Confirm Plan"), "btn-primary", () => this._onConfirmPlan());
		} else if (this.state === STATE.SCHEMA_REVIEW) {
			this._addBtn(__("Send Revision"), "btn-default", () => this._onSend());
			this._addBtn(__("Create DocType"), "btn-primary", () => this._onExecute());
		}
	}

	_addBtn(label, cls, handler) {
		const $b = $(`<button class="btn ${cls} btn-sm">${label}</button>`);
		$b.on("click", handler);
		this.$actions.append($b);
	}

	// ── User actions ────────────────────────────────────────────────────

	_onSend() {
		if (this.state === STATE.INITIAL) this._onSubmitPrompt();
		else if (this.state === STATE.PLAN_REVIEW) this._onRevise();
		else if (this.state === STATE.SCHEMA_REVIEW) this._onRevise();
	}

	_onSubmitPrompt() {
		const prompt = (this.$textarea.val() || "").trim();
		if (!prompt) { frappe.show_alert({ message: __("Please describe your use case"), indicator: "orange" }); return; }
		this.messages.push({ role: "user", text: prompt });
		this.$textarea.val("");
		this._setState(STATE.PASS1_LOADING);

		frappe.call({
			method: `${API}.create_session`,
			args: { prompt, include_workflow: this.includeWorkflow ? 1 : 0 },
			callback: (r) => {
				const data = r?.message;
				if (!data?.questions || !data.questions.length) {
					this.messages.push({ role: "assistant", text: __("Failed to generate questions. Please try again.") });
					this._setState(STATE.INITIAL);
					return;
				}
				this._updateSessionFromResponse(data);
				this.clarificationQuestions = data.questions;

				let qText = __("Before I generate the plan, I have a few questions:");
				data.questions.forEach((q, i) => {
					qText += `\n${i + 1}. ${q.question}`;
				});
				this.messages.push({ role: "assistant", text: qText });

				this._setState(STATE.CLARIFYING);
				frappe.set_route("ai-doctype-studio", data.session_name);
				this._loadSessions();
			},
			error: () => {
				this.messages.push({ role: "assistant", text: __("An error occurred. Please try again.") });
				this._setState(STATE.INITIAL);
			},
		});
	}

	_onSubmitClarification() {
		const $questions = this.$thread.find(".studio-clarification-question");
		const answers = [];
		let hasEmpty = false;

		$questions.each(function () {
			const qid = $(this).data("qid");
			const answer = $(this).find(".studio-clarification-answer").val()?.trim() || "";
			if (!answer) hasEmpty = true;
			answers.push({ id: qid, answer });
		});

		if (hasEmpty) {
			frappe.show_alert({ message: __("Please answer all questions"), indicator: "orange" });
			return;
		}

		let answersDisplay = "";
		for (const ans of answers) {
			const q = this.clarificationQuestions.find(q => q.id === ans.id);
			if (q) answersDisplay += `${q.question}\n${ans.answer}\n\n`;
		}
		this.messages.push({ role: "user", text: answersDisplay.trim() });

		this._setState(STATE.CLARIFICATION_LOADING);

		frappe.call({
			method: `${API}.submit_clarification`,
			args: {
				session_name: this.session.name,
				answers: JSON.stringify(answers),
				generate_variants: this.generateVariants ? 1 : 0,
			},
			callback: (r) => {
				const data = r?.message || {};
				this._updateSessionFromResponse(data);

				if (data.variants && data.variants.length) {
					this.variants = data.variants;
					const summary = __("I've generated 3 plan variants for you to choose from: Basic, Intermediate, and Advanced.");
					this.messages.push({ role: "assistant", text: summary });
					this._setState(STATE.VARIANT_REVIEW);
				} else if (data.plan) {
					this.messages.push({ role: "assistant", text: data.plan.summary || "", html: this._planHTML(data.plan) });
					this._setState(STATE.PLAN_REVIEW);
				} else {
					this.messages.push({ role: "assistant", text: __("Failed to generate plan. Please try again.") });
					this._setState(STATE.CLARIFYING);
				}
			},
			error: () => {
				this.messages.push({ role: "assistant", text: __("An error occurred. Please try again.") });
				this._setState(STATE.CLARIFYING);
			},
		});
	}

	_onSelectVariant(index) {
		const variant = this.variants[index];
		const level = variant?.level || "unknown";
		this.messages.push({ role: "system", text: __("Selected the {0} variant.", [level]) });
		this._setState(STATE.CLARIFICATION_LOADING);

		frappe.call({
			method: `${API}.select_variant`,
			args: { session_name: this.session.name, variant_index: index },
			callback: (r) => {
				const data = r?.message || {};
				this._updateSessionFromResponse(data);
				this.variants = [];

				if (data.plan) {
					this.messages.push({ role: "assistant", text: data.plan.summary || "", html: this._planHTML(data.plan) });
					this._setState(STATE.PLAN_REVIEW);
				} else {
					this.messages.push({ role: "assistant", text: __("Failed to select variant. Please try again.") });
					this._setState(STATE.VARIANT_REVIEW);
				}
			},
			error: () => {
				this.messages.push({ role: "assistant", text: __("An error occurred. Please try again.") });
				this._setState(STATE.VARIANT_REVIEW);
			},
		});
	}

	_onRevise() {
		const text = (this.$textarea.val() || "").trim();
		if (!text) { frappe.show_alert({ message: __("Type your revision first"), indicator: "orange" }); return; }
		this.messages.push({ role: "user", text });
		this.$textarea.val("");
		const loading = this.state === STATE.PLAN_REVIEW ? STATE.PLAN_REVISION_LOADING : STATE.SCHEMA_REVISION_LOADING;
		this._setState(loading);

		frappe.call({
			method: `${API}.revise`,
			args: { session_name: this.session.name, user_message: text },
			callback: (r) => {
				const data = r?.message || {};
				this._updateSessionFromResponse(data);
				if (data.plan) {
					this.messages.push({ role: "assistant", text: data.plan.summary || "", html: this._planHTML(data.plan) });
					this._setState(STATE.PLAN_REVIEW);
				} else if (data.schema) {
					this.messages.push({ role: "assistant", text: data.schema.summary || "", html: this._schemaHTML(data.schema) });
					this._setState(STATE.SCHEMA_REVIEW);
				} else {
					this.messages.push({ role: "assistant", text: __("Revision failed. Please try again.") });
					this._setState(loading === STATE.PLAN_REVISION_LOADING ? STATE.PLAN_REVIEW : STATE.SCHEMA_REVIEW);
				}
			},
			error: () => {
				this.messages.push({ role: "assistant", text: __("An error occurred. Please try again.") });
				this._setState(loading === STATE.PLAN_REVISION_LOADING ? STATE.PLAN_REVIEW : STATE.SCHEMA_REVIEW);
			},
		});
	}

	_onConfirmPlan() {
		this.messages.push({ role: "system", text: __("Plan confirmed — generating schema...") });
		this._setState(STATE.PASS2_LOADING);

		frappe.call({
			method: `${API}.confirm_plan`,
			args: { session_name: this.session.name },
			callback: (r) => {
				const data = r?.message || {};
				if (!data.schema) {
					this.messages.push({ role: "assistant", text: __("Failed to generate schema. Please try again.") });
					this._setState(STATE.PLAN_REVIEW);
					return;
				}
				this._updateSessionFromResponse(data);
				this.messages.push({ role: "assistant", text: data.schema.summary || "", html: this._schemaHTML(data.schema) });
				this._setState(STATE.SCHEMA_REVIEW);
			},
			error: () => {
				this.messages.push({ role: "assistant", text: __("An error occurred. Please try again.") });
				this._setState(STATE.PLAN_REVIEW);
			},
		});
	}

	_onExecute() {
		this.messages.push({ role: "system", text: __("Schema confirmed — creating dependencies and DocType...") });
		this._setState(STATE.EXECUTING);

		frappe.call({
			method: `${API}.execute`,
			args: { session_name: this.session.name },
			callback: (r) => {
				const data = r?.message || {};
				this._updateSessionFromResponse(data);

			if (data.success === false) {
				const errs = (data.errors || []).map(e => e.message).join("\n");
				this.messages.push({ role: "assistant", text: __("Execution failed:") + "\n" + errs });
				this._setState(STATE.SCHEMA_REVIEW);
				return;
			}

				const dtName = data.doctype_name || this.session?.target_doctype_name || "";
				if (dtName && this.session) this.session.target_doctype_name = dtName;

				if (dtName) {
					const slug = frappe.router.slug(dtName);
					frappe.router.routes[slug] = { doctype: dtName };
					if (frappe.boot.user && Array.isArray(frappe.boot.user.can_read)) {
						if (!frappe.boot.user.can_read.includes(dtName)) {
							frappe.boot.user.can_read.push(dtName);
						}
					}
				}

				let successText = dtName
					? __("DocType '{0}' created successfully!", [dtName])
					: __("DocType created successfully!");
				const ac = data.auto_created || {};
				if (ac.modules?.length) successText += "\n" + __("Modules created: ") + ac.modules.join(", ");
				if (ac.doctypes?.length) successText += "\n" + __("DocTypes created: ") + ac.doctypes.join(", ");
				if (ac.workflows?.length) successText += "\n" + __("Workflows created: ") + ac.workflows.join(", ");
				this.messages.push({ role: "system", text: successText });
				this._setState(STATE.DONE);
			},
			error: () => {
				this.messages.push({ role: "assistant", text: __("Execution failed. Please try again.") });
				this._setState(STATE.SCHEMA_REVIEW);
			},
		});
	}

	// ── Partial regeneration ────────────────────────────────────────────

	_onPartialRegen(target) {
		const $section = this.$thread.find(`[data-regen-target="${target}"]`);
		const $existing = $section.find(".studio-regen-input");
		if ($existing.length) { $existing.remove(); return; }

		const $bar = $(`<div class="studio-regen-input">
			<input type="text" placeholder="${__("What should change?")}">
			<button class="btn btn-primary btn-xs">${__("Go")}</button>
		</div>`);
		const $input = $bar.find("input");
		const $go = $bar.find("button");

		const submit = () => {
			const instruction = ($input.val() || "").trim();
			if (!instruction) return;
			$bar.remove();
			this._callPartialRevise(target, instruction);
		};

		$input.on("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } });
		$go.on("click", submit);

		$section.find(".studio-section-header").after($bar);
		$input.focus();
	}

	_callPartialRevise(target, instruction) {
		this.messages.push({ role: "user", text: `Regenerate ${target}: ${instruction}` });
		this.partialTarget = target;
		this._setState(STATE.PARTIAL_LOADING);

		frappe.call({
			method: `${API}.partial_revise`,
			args: { session_name: this.session.name, target, instruction },
			callback: (r) => {
				const data = r?.message || {};
				this.partialTarget = null;
				if (!data.schema) {
					this.messages.push({ role: "assistant", text: __("Partial revision failed. Please try again.") });
					this._setState(STATE.SCHEMA_REVIEW);
					return;
				}
				this._updateSessionFromResponse(data);
				this.messages.push({ role: "assistant", text: data.schema.summary || __("Section updated."), html: this._schemaHTML(data.schema) });
				this._setState(STATE.SCHEMA_REVIEW);
			},
			error: () => {
				this.partialTarget = null;
				this.messages.push({ role: "assistant", text: __("Partial revision failed. Please try again.") });
				this._setState(STATE.SCHEMA_REVIEW);
			},
		});
	}

	// ── Version restore ─────────────────────────────────────────────────

	_onRestoreVersion(versionName) {
		frappe.call({
			method: `${API}.restore_version`,
			args: { session_name: this.session.name, version_name: versionName },
			callback: (r) => {
				const data = r?.message || {};
				this._updateSessionFromResponse(data);
				this.messages.push({ role: "system", text: __("Version restored.") });
				if (data.phase === "plan") {
					if (data.plan) this.messages.push({ role: "assistant", html: this._planHTML(data.plan) });
					this._setState(STATE.PLAN_REVIEW);
				} else {
					if (data.schema) this.messages.push({ role: "assistant", html: this._schemaHTML(data.schema) });
					this._setState(STATE.SCHEMA_REVIEW);
				}
			},
		});
	}

	_onDeleteSession() {
		if (!this.session?.name) return;
		frappe.confirm(__("Delete this session and all related data?"), () => {
			frappe.call({
				method: `${API}.delete_session`,
				args: { session_name: this.session.name },
				callback: () => {
					frappe.show_alert({ message: __("Session deleted"), indicator: "green" });
					this.session = null;
					this._setState(STATE.NO_SESSION);
					frappe.set_route("ai-doctype-studio");
					this._loadSessions();
				},
			});
		});
	}

	// ── Plan HTML ───────────────────────────────────────────────────────

	_planHTML(plan) {
		const esc = frappe.utils.escape_html;
		let h = `<div class="studio-plan-section">`;
		if (plan.doctype_name) {
			h += `<h6>${__("DocType Name")}: ${esc(plan.doctype_name)}</h6>`;
		}
		h += `<p>${esc(plan.summary || "")}</p>`;

		const modBadge = plan.module_exists
			? `<span class="studio-badge studio-badge-exists">${__("exists")}</span>`
			: `<span class="studio-badge studio-badge-new">${__("will be created")}</span>`;
		h += `<h6>${__("Module")}: ${esc(plan.module || "Custom")} ${modBadge}</h6>`;

		const refs = plan.referenced_doctypes || [];
		if (refs.length) {
			h += `<h6>${__("Referenced DocTypes")}</h6><ul>`;
			for (const r of refs) h += `<li><strong>${esc(r.name)}</strong>: ${esc(r.reason || "")}</li>`;
			h += `</ul>`;
		}

		const children = plan.child_tables_needed || [];
		if (children.length) {
			h += `<h6>${__("Child Tables to Create")}</h6><ul>`;
			for (const c of children) h += `<li><strong>${esc(c.name)}</strong>: ${esc(c.purpose || "")}</li>`;
			h += `</ul>`;
		}

		const keyFields = plan.key_fields_planned || [];
		if (keyFields.length) {
			h += `<h6>${__("Key Fields Planned")}</h6><ul>`;
			for (const f of keyFields) h += `<li>${esc(f)}</li>`;
			h += `</ul>`;
		}

		h += `</div>`;
		return h;
	}

	// ── Schema HTML ─────────────────────────────────────────────────────

	_schemaHTML(schema) {
		const esc = frappe.utils.escape_html;
		const canRegen = this.state === STATE.SCHEMA_REVIEW;
		let h = `<div class="studio-plan-section">`;
		h += `<p>${esc(schema.summary || "")}</p>`;
		h += `<h6>${__("Module")}: ${esc(schema.module || "Custom")}</h6>`;

		const main = schema.main_doctype || {};
		if (main.name) h += `<h6>${__("DocType Name")}: ${esc(main.name)}</h6>`;
		if (main.description) h += `<p><em>${esc(main.description)}</em></p>`;

		const meta = [];
		if (main.autoname) meta.push(`${__("Naming")}: ${esc(main.autoname)}`);
		if (main.is_submittable) meta.push(__("Submittable"));
		if (main.issingle) meta.push(__("Single"));
		if (main.quick_entry) meta.push(__("Quick Entry"));
		if (main.track_changes) meta.push(__("Track Changes"));
		if (main.is_tree) meta.push(__("Tree"));
		if (main.is_calendar_and_gantt) meta.push(__("Calendar and Gantt"));
		if (main.track_seen) meta.push(__("Track Seen"));
		if (main.track_views) meta.push(__("Track Views"));
		if (meta.length) h += `<p class="text-muted" style="font-size:var(--text-sm)">${meta.join(" · ")}</p>`;

		const settingsInfo = [];
		if (main.title_field) settingsInfo.push(`${__("Title Field")}: <code>${esc(main.title_field)}</code>`);
		if (main.search_fields) settingsInfo.push(`${__("Search Fields")}: <code>${esc(main.search_fields)}</code>`);
		if (main.sort_field) settingsInfo.push(`${__("Sort")}: <code>${esc(main.sort_field)}</code> ${esc(main.sort_order || "DESC")}`);
		if (main.image_field) settingsInfo.push(`${__("Image Field")}: <code>${esc(main.image_field)}</code>`);
		if (settingsInfo.length) h += `<p class="text-muted" style="font-size:var(--text-xs)">${settingsInfo.join(" · ")}</p>`;

		h += this._fieldTableHTML(main.fields || [], __("Main DocType Fields"), canRegen ? "main" : null);

		for (const child of (schema.child_doctypes || [])) {
			const childTarget = canRegen ? `child:${child.name || ""}` : null;
			h += `<div class="studio-child-block" data-regen-target="${esc(childTarget || "")}">`;
			h += this._sectionHeaderHTML(__("Child Table") + ": " + esc(child.name || "Unnamed"), childTarget);
			if (child.description) h += `<p style="font-size:var(--text-sm)">${esc(child.description)}</p>`;
			h += this._fieldTableInner(child.fields || []);
			h += `</div>`;
		}

		const wf = schema.workflow;
		if (this.includeWorkflow || (this.session && this.session.include_workflow)) {
			if (wf && wf.required === true) {
				const wfTarget = canRegen ? "workflow" : null;
				h += `<div class="studio-child-block" data-regen-target="${esc(wfTarget || "")}">`;
				h += this._sectionHeaderHTML(__("Workflow") + ": " + esc(wf.workflow_name || ""), wfTarget);

				h += `<table class="studio-field-table">
					<thead><tr><th>${__("State")}</th><th>${__("Doc Status")}</th><th>${__("Style")}</th><th>${__("Allow Edit")}</th></tr></thead><tbody>`;
				for (const s of (wf.states || [])) {
					h += `<tr><td>${esc(s.state || "")}</td><td>${s.doc_status ?? ""}</td>
						<td>${esc(s.style || "")}</td><td>${esc(s.allow_edit || "")}</td></tr>`;
				}
				h += `</tbody></table>`;

				h += `<table class="studio-field-table" style="margin-top:8px">
					<thead><tr><th>${__("From State")}</th><th>${__("Action")}</th><th>${__("To State")}</th><th>${__("Allowed Role")}</th></tr></thead><tbody>`;
				for (const t of (wf.transitions || [])) {
					h += `<tr><td>${esc(t.state || "")}</td><td>${esc(t.action || "")}</td>
						<td>${esc(t.next_state || "")}</td><td>${esc(t.allowed || "")}</td></tr>`;
				}
				h += `</tbody></table>`;
				h += `</div>`;
			} else if (wf && wf.required === false) {
				h += `<div class="studio-child-block"><p class="text-muted" style="font-size:var(--text-sm)"><em>${__("AI determined no workflow is needed for this DocType")}</em></p></div>`;
			}
		}

		h += `</div>`;
		return h;
	}

	_sectionHeaderHTML(title, regenTarget) {
		let h = `<div class="studio-section-header"><h6>${title}</h6>`;
		if (regenTarget) {
			h += `<button class="studio-regen-btn" onclick="cur_studio._onPartialRegen('${frappe.utils.escape_html(regenTarget)}')">${__("Regenerate")}</button>`;
		}
		h += `</div>`;
		return h;
	}

	_fieldTableHTML(fields, title, regenTarget) {
		if (!fields.length) return "";
		let h = `<div data-regen-target="${frappe.utils.escape_html(regenTarget || "")}">`;
		h += this._sectionHeaderHTML(title, regenTarget);
		h += this._fieldTableInner(fields);
		h += `</div>`;
		return h;
	}

	_fieldTableInner(fields) {
		if (!fields.length) return "";
		const esc = frappe.utils.escape_html;
		let h = `<table class="studio-field-table">
			<thead><tr><th>${__("Label")}</th><th>${__("Fieldname")}</th><th>${__("Type")}</th><th>${__("Options")}</th><th>${__("Reqd")}</th></tr></thead><tbody>`;
		for (const f of fields) {
			h += `<tr><td>${esc(f.label || "")}</td><td><code>${esc(f.fieldname || "")}</code></td>
				<td>${esc(f.fieldtype || "")}</td><td>${esc(f.options || "")}</td><td>${f.reqd ? "&#10003;" : ""}</td></tr>`;
		}
		h += `</tbody></table>`;
		return h;
	}

	// ── Inspector panel ─────────────────────────────────────────────────

	_renderInspector() {
		this.$inspector.empty();

		if (!this.session || this.state === STATE.NO_SESSION) {
			this.$inspector.html(`<div class="studio-inspector-empty">${__("Select a session to see details")}</div>`);
			return;
		}

		const s = this.session;
		const esc = frappe.utils.escape_html;

		let statusHTML = `<div class="studio-insp-section"><h6>${__("Session")}</h6><div class="studio-status-card">`;
		statusHTML += `<div class="studio-status-row"><span class="studio-status-label">${__("Status")}</span>
			<span class="studio-indicator studio-indicator-${this._statusColor(s.status)}">${esc(s.status || "Draft")}</span></div>`;
		statusHTML += `<div class="studio-status-row"><span class="studio-status-label">${__("Phase")}</span>
			<span class="studio-status-value">${esc(this._phaseLabel(s.current_phase))}</span></div>`;
		if (s.target_doctype_name) {
			statusHTML += `<div class="studio-status-row"><span class="studio-status-label">${__("DocType")}</span>
				<span class="studio-status-value">${esc(s.target_doctype_name)}</span></div>`;
		}
		if (s.include_workflow) {
			const wfStatus = this.schema?.workflow?.required === true
				? `<span class="studio-badge studio-badge-exists">${__("Generated")}</span>`
				: `<span class="studio-badge studio-badge-new">${__("Enabled")}</span>`;
			statusHTML += `<div class="studio-status-row"><span class="studio-status-label">${__("Workflow")}</span>${wfStatus}</div>`;
		}
		if (s.started_on) {
			statusHTML += `<div class="studio-status-row"><span class="studio-status-label">${__("Started")}</span>
				<span class="studio-status-value">${frappe.datetime.prettyDate(s.started_on)}</span></div>`;
		}
		statusHTML += `</div></div>`;
		this.$inspector.append(statusHTML);

		if (this.plan || this.schema) {
			let depHTML = `<div class="studio-insp-section"><h6>${__("Dependencies")}</h6><ul class="studio-dep-list">`;
			const moduleName = (this.schema || this.plan || {}).module || "Custom";
			depHTML += `<li>${__("Module")}: <strong>${esc(moduleName)}</strong></li>`;
			const children = (this.plan?.child_tables_needed || this.schema?.child_doctypes || []);
			for (const c of children) {
				depHTML += `<li>${__("Child Table")}: <strong>${esc(c.name || c.purpose || "")}</strong></li>`;
			}
			depHTML += `</ul></div>`;
			this.$inspector.append(depHTML);
		}

		if (s.latest_error) {
			let warnHTML = `<div class="studio-insp-section"><h6>${__("Warnings")}</h6><ul class="studio-warning-list">`;
			try {
				const errs = JSON.parse(s.latest_error);
				if (Array.isArray(errs)) {
					for (const e of errs) warnHTML += `<li>${esc(e.message || e)}</li>`;
				} else {
					warnHTML += `<li>${esc(s.latest_error.substring(0, 300))}</li>`;
				}
			} catch {
				warnHTML += `<li>${esc(s.latest_error.substring(0, 300))}</li>`;
			}
			warnHTML += `</ul></div>`;
			this.$inspector.append(warnHTML);
		}

		if (this.versions.length) {
			let verHTML = `<div class="studio-insp-section"><h6>${__("Versions")}</h6><ul class="studio-version-list">`;
			for (const v of this.versions) {
				const statusBadge = v.status === "Applied"
					? `<span class="studio-badge studio-badge-exists">${__("Applied")}</span>`
					: v.status === "Superseded"
						? `<span class="studio-badge" style="opacity:0.5">${__("Superseded")}</span>`
						: `<span class="studio-badge studio-badge-new">${__("Draft")}</span>`;
				const restoreBtn = (v.status !== "Applied" && this.state !== STATE.DONE)
					? `<button class="btn btn-default btn-xs" data-version="${v.name}">${__("Restore")}</button>`
					: "";
				verHTML += `<li class="studio-version-item">
					<div class="studio-version-info">
						<span class="studio-version-label">#${v.version_no} (${esc(v.phase)})</span>
						<span class="studio-version-meta">${statusBadge}</span>
					</div>${restoreBtn}</li>`;
			}
			verHTML += `</ul></div>`;
			const $ver = $(verHTML);
			$ver.find("[data-version]").on("click", function () {
				cur_studio._onRestoreVersion($(this).data("version"));
			});
			this.$inspector.append($ver);
		}

		let actHTML = `<div class="studio-insp-section">`;
		if (this.state !== STATE.DONE) {
			actHTML += `<button class="btn btn-danger btn-xs btn-block" id="studio-delete-session">${__("Delete Session")}</button>`;
		} else {
			if (this.session.target_doctype_name) {
				actHTML += `<a class="btn btn-primary btn-sm btn-block" href="/app/doctype/${encodeURIComponent(this.session.target_doctype_name)}">${__("Open DocType")}</a>`;
			}
			actHTML += `<button class="btn btn-danger btn-xs btn-block mt-2" id="studio-delete-session">${__("Delete Session")}</button>`;
		}
		actHTML += `</div>`;
		const $act = $(actHTML);
		$act.find("#studio-delete-session").on("click", () => this._onDeleteSession());
		this.$inspector.append($act);
	}
}

var cur_studio;
frappe.pages["ai-doctype-studio"].on_page_load = (function (original) {
	return function (wrapper) {
		original(wrapper);
		cur_studio = wrapper.studio;
	};
})(frappe.pages["ai-doctype-studio"].on_page_load);
