(function () {
    $(document).ready(function () {
        if ($('#floating-chat-icon').length) return;

        var TICK_SENT = '<span class="sc-tick sc-tick-sent">&#10003;</span>';
        var TICK_SEEN = '<span class="sc-tick sc-tick-seen">&#10003;&#10003;</span>';
        var API = 'sajeelo_customizations.api.chat_api';
        var current_user = frappe.session.user;

        var SENDER_COLORS = [
            '#e17055','#00b894','#0984e3','#6c5ce7',
            '#fdcb6e','#e84393','#00cec9','#d63031',
            '#a29bfe','#55efc4'
        ];

        var selected_chat = null;
        var selected_chat_type = null;
        var selected_chat_title = null;
        var poll_interval = null;
        var list_poll_interval = null;
        var known_ids = new Set();
        var current_watermarks = [];
        var current_my_role = 'Member';
        var is_loading_more = false;
        var has_more_messages = false;
        var oldest_sent_at = null;

        // ── FAB ──
        var $fab = $([
            '<div id="floating-chat-icon">',
            '  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">',
            '    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
            '  </svg>',
            '  <span class="fab-badge"></span>',
            '</div>'
        ].join(''));
        $('body').append($fab);

        // ── Widget ──
        var $widget = $([
            '<div class="sajeelo-chat-widget">',

            '  <div class="sc-list-screen active">',
            '    <div class="sc-header">',
            '      <span class="sc-h-title">Chats</span>',
            '      <div class="sc-h-actions">',
            '        <button class="sc-h-btn sc-new-chat-btn">+ New</button>',
            '        <button class="sc-close">&#10005;</button>',
            '      </div>',
            '    </div>',
            '    <div class="sc-search-wrap"><input type="text" class="sc-search" placeholder="Search chats..."></div>',
            '    <div class="sc-chat-list"></div>',
            '  </div>',

            '  <div class="sc-conv-screen">',
            '    <div class="sc-header">',
            '      <span class="sc-h-back">&#8592;</span>',
            '      <div class="sc-avatar sm sc-conv-avatar"></div>',
            '      <div class="sc-header-text" style="flex:1;min-width:0;cursor:pointer;">',
            '        <div class="sc-h-title sc-conv-title"></div>',
            '        <div class="sc-h-subtitle sc-conv-subtitle"></div>',
            '      </div>',
            '      <button class="sc-close">&#10005;</button>',
            '    </div>',
            '    <div class="sc-messages"></div>',
            '    <div class="sc-input-bar">',
            '      <input type="text" class="sc-msg-input" placeholder="Type a message...">',
            '      <button class="sc-send-btn">',
            '        <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>',
            '      </button>',
            '    </div>',
            '  </div>',

            '  <div class="sc-info-screen">',
            '    <div class="sc-header">',
            '      <span class="sc-h-back sc-info-back">&#8592;</span>',
            '      <span class="sc-h-title">Group Info</span>',
            '      <button class="sc-close">&#10005;</button>',
            '    </div>',
            '    <div class="sc-info-body"></div>',
            '  </div>',

            '</div>'
        ].join(''));
        $('body').append($widget);

        var $listScreen = $widget.find('.sc-list-screen');
        var $convScreen = $widget.find('.sc-conv-screen');
        var $infoScreen = $widget.find('.sc-info-screen');
        var $chatList = $widget.find('.sc-chat-list');
        var $messages = $widget.find('.sc-messages');
        var $msgInput = $widget.find('.sc-msg-input');
        var $fabBadge = $fab.find('.fab-badge');
        var $infoBody = $widget.find('.sc-info-body');

        // ── Screen management ──
        function showScreen(screen) {
            $listScreen.removeClass('active');
            $convScreen.removeClass('active');
            $infoScreen.removeClass('active');

            if (screen === 'list') {
                $listScreen.addClass('active');
                selected_chat = null;
                selected_chat_type = null;
                stopPolling();
                loadChatList();
                startListPolling();
            } else if (screen === 'conversation') {
                $convScreen.addClass('active');
                stopListPolling();
            } else if (screen === 'info') {
                $infoScreen.addClass('active');
            }
        }

        function closeWidget() {
            $widget.removeClass('open');
            stopPolling();
            stopListPolling();
        }

        $fab.on('click', function () {
            if ($widget.hasClass('open')) {
                closeWidget();
            } else {
                $widget.addClass('open');
                showScreen('list');
            }
        });
        $widget.on('click', '.sc-close', closeWidget);
        $widget.on('click', '.sc-h-back:not(.sc-info-back)', function () { showScreen('list'); });
        $widget.on('click', '.sc-info-back', function () { showScreen('conversation'); });
        $widget.on('click', '.sc-header-text', function () {
            if (selected_chat && selected_chat_type === 'Group') {
                loadGroupInfo(selected_chat);
            }
        });

        // ── List polling ──
        function startListPolling() {
            stopListPolling();
            list_poll_interval = setInterval(function () {
                if (!$widget.hasClass('open')) return;
                if ($listScreen.hasClass('active')) loadChatList();
            }, 15000);
        }
        function stopListPolling() {
            if (list_poll_interval) { clearInterval(list_poll_interval); list_poll_interval = null; }
        }

        // ── Conversation polling (fallback) ──
        function startPolling() {
            stopPolling();
            if (!selected_chat) return;
            poll_interval = setInterval(function () {
                if (!selected_chat) return;
                loadMessages(selected_chat, true);
                markSeen(selected_chat);
            }, 15000);
        }
        function stopPolling() {
            if (poll_interval) { clearInterval(poll_interval); poll_interval = null; }
        }

        // ── Realtime subscriptions ──
        frappe.realtime.on('sajeelo_chat_new_message', function (data) {
            if (data.chat_name === selected_chat) {
                appendSingleMessage(data);
                markSeen(selected_chat);
            }
            debouncedBadgeRefresh();
            if ($listScreen.hasClass('active')) loadChatList();
        });

        frappe.realtime.on('sajeelo_chat_seen', function (data) {
            if (data.chat_name === selected_chat) {
                updateWatermark(data.user, data.read_at);
                rerenderTicks();
            }
        });

        frappe.realtime.on('sajeelo_chat_participant_change', function (data) {
            if (data.chat_name === selected_chat) {
                loadMessages(selected_chat);
                if (data.action === 'info_updated' && data.chat_title) {
                    selected_chat_title = data.chat_title;
                    $convScreen.find('.sc-conv-title').text(data.chat_title);
                }
            }
            if ($listScreen.hasClass('active')) loadChatList();
        });

        frappe.realtime.on('sajeelo_chat_removed', function (data) {
            if (data.chat_name === selected_chat) {
                frappe.toast({ message: 'You were removed from this chat', indicator: 'orange' });
                showScreen('list');
            }
            if ($listScreen.hasClass('active')) loadChatList();
        });

        // ── Badge ──
        var _badgeTimer = null;
        function debouncedBadgeRefresh() {
            if (_badgeTimer) clearTimeout(_badgeTimer);
            _badgeTimer = setTimeout(refreshBadge, 500);
        }
        function refreshBadge() {
            frappe.call({
                method: API + '.get_user_chats',
                callback: function (r) {
                    if (!r.message) return;
                    var total = r.message.total_unread || 0;
                    if (total > 0) {
                        $fabBadge.text(total > 99 ? '99+' : total).addClass('visible');
                    } else {
                        $fabBadge.removeClass('visible');
                    }
                }
            });
        }
        refreshBadge();

        // ── Chat list ──
        function loadChatList(select_name) {
            frappe.call({
                method: API + '.get_user_chats',
                callback: function (r) {
                    if (!r.message) return;
                    var data = r.message;
                    var chats = data.chats || [];
                    var total_unread = data.total_unread || 0;

                    if (total_unread > 0) {
                        $fabBadge.text(total_unread > 99 ? '99+' : total_unread).addClass('visible');
                    } else {
                        $fabBadge.removeClass('visible');
                    }

                    renderChatList(chats);
                    if (select_name) {
                        var chat = chats.find(function (c) { return c.name === select_name; });
                        if (chat) openChat(select_name, chat);
                    }
                }
            });
        }

        function renderChatList(chats) {
            var query = $widget.find('.sc-search').val().toLowerCase().trim();
            $chatList.empty();

            var filtered = query
                ? chats.filter(function (c) { return (c.chat_title || '').toLowerCase().includes(query); })
                : chats;

            if (!filtered.length) {
                $chatList.html('<div class="sc-list-empty">No chats found</div>');
                window._scChatListData = chats;
                return;
            }

            filtered.forEach(function (chat) {
                var initials = getInitials(chat.chat_title);
                var time = relativeTime(chat.last_message_at);
                var preview = frappe.utils.escape_html(chat.last_message_preview || '');
                var unread = chat.unread_count || 0;
                var typeIcon = chat.chat_type === 'Group' ? '<span class="sc-group-icon">&#128101;</span> ' : '';

                $chatList.append([
                    '<div class="sc-chat-item" data-chat="' + chat.name + '" data-type="' + chat.chat_type + '">',
                    '  <div class="sc-avatar">' + initials + '</div>',
                    '  <div class="sc-item-body">',
                    '    <div class="sc-item-title">' + typeIcon + frappe.utils.escape_html(chat.chat_title || chat.name) + '</div>',
                    '    <div class="sc-item-preview">' + (preview || 'No messages yet') + '</div>',
                    '  </div>',
                    '  <div class="sc-item-meta">',
                    '    <span class="sc-item-time ' + (unread ? 'has-unread' : '') + '">' + time + '</span>',
                    '    <span class="sc-unread ' + (unread ? 'visible' : '') + '">' + unread + '</span>',
                    '  </div>',
                    '</div>'
                ].join(''));
            });

            window._scChatListData = chats;
        }

        $widget.on('input', '.sc-search', function () {
            if (window._scChatListData) renderChatList(window._scChatListData);
        });

        $widget.on('click', '.sc-chat-item', function () {
            var name = $(this).data('chat');
            var chat = (window._scChatListData || []).find(function (c) { return c.name === name; });
            openChat(name, chat);
        });

        // ── Open a conversation ──
        function openChat(chat_name, chat_meta) {
            selected_chat = chat_name;
            selected_chat_type = (chat_meta && chat_meta.chat_type) || 'Direct';
            selected_chat_title = (chat_meta && chat_meta.chat_title) || chat_name;
            known_ids = new Set();
            current_watermarks = [];
            current_my_role = 'Member';
            has_more_messages = false;
            oldest_sent_at = null;
            $messages.empty();

            $convScreen.find('.sc-conv-title').text(selected_chat_title);
            $convScreen.find('.sc-conv-avatar').text(getInitials(selected_chat_title));

            if (selected_chat_type === 'Group') {
                var mc = (chat_meta && chat_meta.member_count) || '';
                $convScreen.find('.sc-conv-subtitle').text(mc ? mc + ' members' : '').show();
                $convScreen.find('.sc-header-text').css('cursor', 'pointer');
            } else {
                $convScreen.find('.sc-conv-subtitle').text('').hide();
                $convScreen.find('.sc-header-text').css('cursor', 'default');
            }

            showScreen('conversation');
            loadMessages(chat_name);
            markSeen(chat_name);
            startPolling();
            setTimeout(function () { $msgInput.focus(); }, 100);
        }

        // ── Load messages ──
        function loadMessages(chat_name, silent) {
            frappe.call({
                method: API + '.get_chat_messages',
                args: { chat_name: chat_name },
                callback: function (r) {
                    if (!r.message || chat_name !== selected_chat) return;
                    var data = r.message;
                    var msgs = data.messages || [];
                    current_watermarks = data.watermarks || [];
                    has_more_messages = data.has_more;

                    if (msgs.length) {
                        oldest_sent_at = msgs[0].sent_at;
                    }

                    var new_ids = new Set(msgs.map(function (m) { return m.name; }));
                    if (silent && setsEqual(new_ids, known_ids)) {
                        rerenderTicks();
                        return;
                    }
                    known_ids = new_ids;
                    renderMessages(msgs);
                }
            });
        }

        // ── Load older messages on scroll ──
        $messages.on('scroll', function () {
            if (is_loading_more || !has_more_messages || !selected_chat) return;
            if ($messages.scrollTop() < 40) {
                loadOlderMessages();
            }
        });

        function loadOlderMessages() {
            if (!oldest_sent_at) return;
            is_loading_more = true;

            var prevHeight = $messages[0].scrollHeight;

            frappe.call({
                method: API + '.get_chat_messages',
                args: { chat_name: selected_chat, before: oldest_sent_at },
                callback: function (r) {
                    is_loading_more = false;
                    if (!r.message || selected_chat !== selected_chat) return;
                    var data = r.message;
                    var msgs = data.messages || [];
                    has_more_messages = data.has_more;

                    if (!msgs.length) return;
                    oldest_sent_at = msgs[0].sent_at;

                    var html = '';
                    var last_date = null;
                    msgs.forEach(function (m) {
                        known_ids.add(m.name);
                        var dateLabel = formatDateLabel(m.sent_at);
                        if (dateLabel !== last_date) {
                            html += '<div class="sc-date-sep"><span>' + dateLabel + '</span></div>';
                            last_date = dateLabel;
                        }
                        html += buildMessageHtml(m);
                    });

                    $messages.prepend(html);
                    var newHeight = $messages[0].scrollHeight;
                    $messages.scrollTop(newHeight - prevHeight);
                }
            });
        }

        // ── Render full message list ──
        function renderMessages(msgs) {
            $messages.empty();
            var last_date = null;

            msgs.forEach(function (m) {
                var msg_date = formatDateLabel(m.sent_at);
                if (msg_date !== last_date) {
                    $messages.append('<div class="sc-date-sep"><span>' + msg_date + '</span></div>');
                    last_date = msg_date;
                }
                $messages.append(buildMessageHtml(m));
            });

            $messages.scrollTop($messages[0].scrollHeight);
        }

        function buildMessageHtml(m) {
            if (m.message_type === 'System') {
                return '<div class="sc-system-msg">' + frappe.utils.escape_html(m.content || '') + '</div>';
            }

            var is_me = m.sender === current_user;
            var side = is_me ? 'outgoing' : 'incoming';
            var time = formatTime(m.sent_at);
            var content = frappe.utils.escape_html(m.content || '');
            var tick = is_me ? computeTick(m.sent_at) : '';

            var sender_label = '';
            if (!is_me && selected_chat_type === 'Group') {
                var color = senderColor(m.sender);
                sender_label = '<div class="sc-b-sender" style="color:' + color + '">' +
                    frappe.utils.escape_html(m.sender_name || m.sender) + '</div>';
            }

            return [
                '<div class="sc-bubble ' + side + '" data-id="' + m.name + '" data-sent="' + m.sent_at + '">',
                sender_label,
                '<span class="sc-b-text">' + content + '</span>',
                '<span class="sc-b-meta">',
                '  <span class="sc-b-time">' + time + '</span>',
                tick,
                '</span>',
                '</div>'
            ].join('');
        }

        function computeTick(sent_at) {
            if (!current_watermarks.length) return TICK_SENT;
            var others = current_watermarks.filter(function (w) {
                return w.participant_user !== current_user;
            });
            if (!others.length) return TICK_SEEN;
            var allSeen = others.every(function (w) {
                return w.last_read_at && w.last_read_at >= sent_at;
            });
            return allSeen ? TICK_SEEN : TICK_SENT;
        }

        function rerenderTicks() {
            $messages.find('.sc-bubble.outgoing').each(function () {
                var $b = $(this);
                var sent = $b.data('sent');
                if (!sent) return;
                var newTick = computeTick(sent);
                var $tickSpan = $b.find('.sc-tick');
                if ($tickSpan.length) {
                    var isSeen = $tickSpan.hasClass('sc-tick-seen');
                    var shouldBeSeen = newTick.indexOf('sc-tick-seen') !== -1;
                    if (isSeen !== shouldBeSeen) $tickSpan.parent().find('.sc-tick').replaceWith(newTick);
                }
            });
        }

        function updateWatermark(user, read_at) {
            var found = false;
            for (var i = 0; i < current_watermarks.length; i++) {
                if (current_watermarks[i].participant_user === user) {
                    current_watermarks[i].last_read_at = read_at;
                    found = true;
                    break;
                }
            }
            if (!found) {
                current_watermarks.push({ participant_user: user, last_read_at: read_at });
            }
        }

        function appendSingleMessage(data) {
            if (known_ids.has(data.name)) return;
            known_ids.add(data.name);

            var msg_date = formatDateLabel(data.sent_at);
            var $lastSep = $messages.find('.sc-date-sep:last');
            var lastDate = $lastSep.length ? $lastSep.text().trim() : null;
            if (msg_date !== lastDate) {
                $messages.append('<div class="sc-date-sep"><span>' + msg_date + '</span></div>');
            }
            $messages.append(buildMessageHtml(data));
            $messages.scrollTop($messages[0].scrollHeight);
        }

        // ── Send message ──
        $widget.on('click', '.sc-send-btn', sendMessage);
        $msgInput.on('keypress', function (e) {
            if (e.which === 13) { sendMessage(); e.preventDefault(); }
        });

        function sendMessage() {
            var msg = $msgInput.val().trim();
            if (!selected_chat || !msg) return;

            var time = formatTime(new Date().toISOString());
            var content = frappe.utils.escape_html(msg);
            var temp_id = 'tmp_' + Date.now();
            var now_str = new Date().toISOString().replace('T', ' ').substring(0, 19);

            $messages.append([
                '<div class="sc-bubble outgoing" data-id="' + temp_id + '" data-sent="' + now_str + '">',
                '<span class="sc-b-text">' + content + '</span>',
                '<span class="sc-b-meta">',
                '  <span class="sc-b-time">' + time + '</span>',
                TICK_SENT,
                '</span>',
                '</div>'
            ].join(''));
            $messages.scrollTop($messages[0].scrollHeight);
            $msgInput.val('');

            frappe.call({
                method: API + '.send_chat_message',
                args: { chat_name: selected_chat, content: msg },
                callback: function (r) {
                    if (r.message && r.message.name) {
                        var $tmp = $messages.find('[data-id="' + temp_id + '"]');
                        if ($tmp.length) {
                            $tmp.attr('data-id', r.message.name);
                            $tmp.attr('data-sent', r.message.sent_at);
                            known_ids.add(r.message.name);
                        }
                    }
                }
            });
        }

        function markSeen(chat_name) {
            frappe.call({ method: API + '.mark_messages_as_seen', args: { chat_name: chat_name } });
        }

        // ── New chat dialog ──
        $widget.on('click', '.sc-new-chat-btn', function () {
            var d = new frappe.ui.Dialog({
                title: 'New Chat',
                fields: [
                    {
                        fieldname: 'chat_type', label: 'Chat Type', fieldtype: 'Select',
                        options: 'Direct\nGroup', default: 'Direct', reqd: 1,
                        change: function () {
                            var val = d.get_value('chat_type');
                            d.fields_dict.participant.df.hidden = val !== 'Direct';
                            d.fields_dict.participant.refresh();
                            d.fields_dict.chat_title.df.hidden = val !== 'Group';
                            d.fields_dict.chat_title.df.reqd = val === 'Group' ? 1 : 0;
                            d.fields_dict.chat_title.refresh();
                            d.fields_dict.group_members_section.df.hidden = val !== 'Group';
                            d.fields_dict.group_members_section.refresh();
                        }
                    },
                    {
                        fieldname: 'participant', label: 'Participant', fieldtype: 'Link',
                        options: 'User', reqd: 1
                    },
                    {
                        fieldname: 'chat_title', label: 'Group Name', fieldtype: 'Data',
                        hidden: 1
                    },
                    {
                        fieldname: 'group_members_section', fieldtype: 'Section Break',
                        label: 'Members', hidden: 1
                    },
                    {
                        fieldname: 'members', label: 'Members', fieldtype: 'Table',
                        fields: [
                            { fieldname: 'user', label: 'User', fieldtype: 'Link', options: 'User', in_list_view: 1, reqd: 1 }
                        ],
                        cannot_delete_rows: false
                    }
                ],
                primary_action_label: 'Create',
                primary_action: function () {
                    var vals = d.get_values();
                    if (!vals) return;

                    var participants = [];
                    if (vals.chat_type === 'Direct') {
                        if (!vals.participant) { frappe.msgprint('Select a participant'); return; }
                        participants = [vals.participant];
                    } else {
                        if (!vals.chat_title) { frappe.msgprint('Enter a group name'); return; }
                        (vals.members || []).forEach(function (row) {
                            if (row.user) participants.push(row.user);
                        });
                        if (!participants.length) { frappe.msgprint('Add at least one member'); return; }
                    }

                    frappe.call({
                        method: API + '.create_chat',
                        args: {
                            chat_title: vals.chat_type === 'Group' ? vals.chat_title : null,
                            chat_type: vals.chat_type,
                            participants: JSON.stringify(participants)
                        },
                        callback: function (r) {
                            if (r.message) {
                                d.hide();
                                if (r.message.existing) {
                                    frappe.toast({ message: 'Opening existing chat', indicator: 'blue' });
                                } else {
                                    frappe.toast({ message: 'Chat created', indicator: 'green' });
                                }
                                loadChatList(r.message.name);
                            }
                        }
                    });
                }
            });
            d.show();
        });

        // ── Group info screen ──
        function loadGroupInfo(chat_name) {
            frappe.call({
                method: API + '.get_chat_info',
                args: { chat_name: chat_name },
                callback: function (r) {
                    if (!r.message) return;
                    var info = r.message;
                    current_my_role = info.my_role || 'Member';
                    renderGroupInfo(info);
                    showScreen('info');
                }
            });
        }

        function renderGroupInfo(info) {
            var isAdmin = info.my_role === 'Admin';
            var html = '';

            html += '<div class="sc-info-header-section">';
            html += '  <div class="sc-avatar lg">' + getInitials(info.chat_title) + '</div>';
            html += '  <div class="sc-info-title">' + frappe.utils.escape_html(info.chat_title || '') + '</div>';
            if (info.chat_description) {
                html += '  <div class="sc-info-desc">' + frappe.utils.escape_html(info.chat_description) + '</div>';
            }
            html += '  <div class="sc-info-count">' + info.member_count + ' members</div>';
            html += '</div>';

            if (isAdmin) {
                html += '<div class="sc-info-actions">';
                html += '  <button class="sc-info-btn sc-edit-group-btn">Edit Group</button>';
                html += '  <button class="sc-info-btn sc-add-member-btn">Add Member</button>';
                html += '</div>';
            }

            html += '<div class="sc-info-actions">';
            html += '  <button class="sc-info-btn sc-mute-btn">' + (isMuted() ? 'Unmute' : 'Mute') + '</button>';
            html += '  <button class="sc-info-btn sc-leave-btn danger">Leave Group</button>';
            html += '</div>';

            html += '<div class="sc-participants-label">Participants</div>';
            html += '<div class="sc-participants-list">';

            (info.participants || []).forEach(function (p) {
                var isSelf = p.participant_user === current_user;
                html += '<div class="sc-participant-item" data-user="' + p.participant_user + '">';
                html += '  <div class="sc-avatar sm">' + getInitials(p.full_name) + '</div>';
                html += '  <div class="sc-participant-body">';
                html += '    <div class="sc-participant-name">' + frappe.utils.escape_html(p.full_name) + (isSelf ? ' (You)' : '') + '</div>';
                html += '    <span class="sc-role-badge ' + p.participant_role.toLowerCase() + '">' + p.participant_role + '</span>';
                html += '  </div>';

                if (isAdmin && !isSelf) {
                    html += '  <div class="sc-participant-actions">';
                    if (p.participant_role === 'Member') {
                        html += '<button class="sc-p-action-btn sc-promote-btn" data-user="' + p.participant_user + '" title="Make Admin">&#9733;</button>';
                    }
                    html += '<button class="sc-p-action-btn sc-remove-btn" data-user="' + p.participant_user + '" title="Remove">&#10005;</button>';
                    html += '  </div>';
                }

                html += '</div>';
            });

            html += '</div>';

            $infoBody.html(html);
        }

        function isMuted() {
            for (var i = 0; i < current_watermarks.length; i++) {
                if (current_watermarks[i].participant_user === current_user) {
                    return current_watermarks[i].is_muted;
                }
            }
            return false;
        }

        // ── Group info actions ──
        $infoBody.on('click', '.sc-edit-group-btn', function () {
            var currentTitle = selected_chat_title || '';
            frappe.prompt([
                { fieldname: 'chat_title', label: 'Group Name', fieldtype: 'Data', default: currentTitle, reqd: 1 },
                { fieldname: 'chat_description', label: 'Description', fieldtype: 'Small Text' }
            ], function (vals) {
                frappe.call({
                    method: API + '.update_chat_info',
                    args: { chat_name: selected_chat, chat_title: vals.chat_title, chat_description: vals.chat_description || '' },
                    callback: function (r) {
                        if (r.message) {
                            selected_chat_title = r.message.chat_title;
                            $convScreen.find('.sc-conv-title').text(r.message.chat_title);
                            loadGroupInfo(selected_chat);
                            frappe.toast({ message: 'Group updated', indicator: 'green' });
                        }
                    }
                });
            }, 'Edit Group', 'Save');
        });

        $infoBody.on('click', '.sc-add-member-btn', function () {
            frappe.prompt([
                { fieldname: 'user_email', label: 'User', fieldtype: 'Link', options: 'User', reqd: 1 }
            ], function (vals) {
                frappe.call({
                    method: API + '.add_participant',
                    args: { chat_name: selected_chat, user_email: vals.user_email },
                    callback: function (r) {
                        if (r.message) {
                            loadGroupInfo(selected_chat);
                            frappe.toast({ message: 'Member added', indicator: 'green' });
                        }
                    }
                });
            }, 'Add Member', 'Add');
        });

        $infoBody.on('click', '.sc-leave-btn', function () {
            frappe.confirm('Are you sure you want to leave this group?', function () {
                frappe.call({
                    method: API + '.leave_chat',
                    args: { chat_name: selected_chat },
                    callback: function (r) {
                        if (r.message) {
                            frappe.toast({ message: 'You left the group', indicator: 'orange' });
                            showScreen('list');
                        }
                    }
                });
            });
        });

        $infoBody.on('click', '.sc-mute-btn', function () {
            frappe.call({
                method: API + '.toggle_mute',
                args: { chat_name: selected_chat },
                callback: function (r) {
                    if (r.message) {
                        var muted = r.message.is_muted;
                        frappe.toast({ message: muted ? 'Chat muted' : 'Chat unmuted', indicator: 'blue' });
                        loadGroupInfo(selected_chat);
                    }
                }
            });
        });

        $infoBody.on('click', '.sc-remove-btn', function () {
            var userEmail = $(this).data('user');
            frappe.confirm('Remove this member?', function () {
                frappe.call({
                    method: API + '.remove_participant',
                    args: { chat_name: selected_chat, user_email: userEmail },
                    callback: function (r) {
                        if (r.message) {
                            loadGroupInfo(selected_chat);
                            frappe.toast({ message: 'Member removed', indicator: 'orange' });
                        }
                    }
                });
            });
        });

        $infoBody.on('click', '.sc-promote-btn', function () {
            var userEmail = $(this).data('user');
            frappe.confirm('Make this member an admin?', function () {
                frappe.call({
                    method: API + '.promote_participant',
                    args: { chat_name: selected_chat, user_email: userEmail },
                    callback: function (r) {
                        if (r.message) {
                            loadGroupInfo(selected_chat);
                            frappe.toast({ message: 'Member promoted to admin', indicator: 'green' });
                        }
                    }
                });
            });
        });

        // ── Utility functions ──
        function senderColor(email) {
            var hash = 0;
            for (var i = 0; i < email.length; i++) {
                hash = ((hash << 5) - hash) + email.charCodeAt(i);
                hash |= 0;
            }
            return SENDER_COLORS[Math.abs(hash) % SENDER_COLORS.length];
        }

        function getInitials(str) {
            if (!str) return '?';
            var parts = str.trim().split(/\s+/);
            if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
            return str.substring(0, 2).toUpperCase();
        }

        function formatTime(dt_str) {
            if (!dt_str) return '';
            try {
                var d = new Date(dt_str.replace(' ', 'T'));
                if (isNaN(d.getTime())) return '';
                return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            } catch (e) { return ''; }
        }

        function formatDateLabel(dt_str) {
            if (!dt_str) return '';
            try {
                var d = new Date(dt_str.replace(' ', 'T'));
                if (isNaN(d.getTime())) return '';
                var today = new Date(); today.setHours(0, 0, 0, 0);
                var msg_day = new Date(d); msg_day.setHours(0, 0, 0, 0);
                var diff = (today - msg_day) / 86400000;
                if (diff < 1) return 'Today';
                if (diff < 2) return 'Yesterday';
                return d.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
            } catch (e) { return ''; }
        }

        function relativeTime(dt_str) {
            if (!dt_str) return '';
            try {
                var d = new Date(dt_str.replace(' ', 'T'));
                if (isNaN(d.getTime())) return '';
                var today = new Date(); today.setHours(0, 0, 0, 0);
                var msg_day = new Date(d); msg_day.setHours(0, 0, 0, 0);
                var diff_days = (today - msg_day) / 86400000;
                if (diff_days < 1) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
                if (diff_days < 2) return 'Yesterday';
                if (diff_days < 7) return d.toLocaleDateString([], { weekday: 'short' });
                return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
            } catch (e) { return ''; }
        }

        function setsEqual(a, b) {
            if (a.size !== b.size) return false;
            for (var v of a) { if (!b.has(v)) return false; }
            return true;
        }
    });
})();
