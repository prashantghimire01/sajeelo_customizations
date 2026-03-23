(function () {
    $(document).ready(function () {
        if ($('#floating-chat-icon').length) return;

        // Inject styles directly so the widget is self-contained
        if (!$('#sajeelo-chat-styles').length) {
            $('head').append(`<style id="sajeelo-chat-styles">
#floating-chat-icon {
    position: fixed !important;
    bottom: 30px !important;
    right: 30px !important;
    width: 56px;
    height: 56px;
    background: linear-gradient(to right, #63b3d9, #98d17c);
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    font-size: 24px;
    cursor: pointer;
    box-shadow: 0 4px 14px rgba(0,0,0,.3);
    z-index: 10000;
    transition: transform .2s ease, background .2s ease;
    user-select: none;
}
#floating-chat-icon:hover { transform: scale(1.08); background: linear-gradient(to right, #63b3d9, #98d17c); }
#floating-chat-icon .fab-badge {
    position: absolute; top: -2px; right: -2px;
    min-width: 20px; height: 20px; padding: 0 5px;
    background: #25d366; color: #fff; border-radius: 10px;
    font-size: 11px; font-weight: 700; line-height: 20px;
    text-align: center; display: none;
}
#floating-chat-icon .fab-badge.visible { display: block; }

.sajeelo-chat-widget {
    position: fixed !important;
    bottom: 96px !important;
    right: 30px !important;
    width: 380px;
    height: 520px;
    background: #fff;
    border-radius: 14px;
    box-shadow: 0 8px 30px rgba(0,0,0,.18);
    display: none;
    flex-direction: column;
    overflow: hidden;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    z-index: 9999;
}
.sajeelo-chat-widget.open { display: flex; }

.sajeelo-chat-widget .sc-list-screen,
.sajeelo-chat-widget .sc-conv-screen {
    display: none; flex-direction: column; height: 100%; min-height: 0;
}
.sajeelo-chat-widget .sc-list-screen.active,
.sajeelo-chat-widget .sc-conv-screen.active { display: flex; }

.sajeelo-chat-widget .sc-header {
    background: linear-gradient(to right, #63b3d9, #98d17c); color: #fff; padding: 12px 14px;
    display: flex; align-items: center; gap: 10px;
    flex-shrink: 0; min-height: 52px;
}
.sajeelo-chat-widget .sc-header .sc-h-title {
    font-size: 15px; font-weight: 600; flex: 1;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.sajeelo-chat-widget .sc-header .sc-h-back {
    cursor: pointer; font-size: 18px; padding: 2px 4px;
    margin-right: 2px; opacity: .9; transition: opacity .15s;
}
.sajeelo-chat-widget .sc-header .sc-h-back:hover { opacity: 1; }
.sajeelo-chat-widget .sc-header .sc-h-actions {
    display: flex; align-items: center; gap: 6px;
}
.sajeelo-chat-widget .sc-header .sc-h-btn {
    background: rgba(255,255,255,.15); border: none; color: #fff;
    border-radius: 6px; padding: 5px 10px; font-size: 12px;
    font-weight: 600; cursor: pointer; transition: background .15s; white-space: nowrap;
}
.sajeelo-chat-widget .sc-header .sc-h-btn:hover { background: rgba(255,255,255,.25); }

.sajeelo-chat-widget .sc-avatar {
    width: 40px; height: 40px; border-radius: 50%;
    background: linear-gradient(to right, #63b3d9, #98d17c); color: #fff; display: flex;
    align-items: center; justify-content: center;
    font-size: 15px; font-weight: 600; flex-shrink: 0;
    text-transform: uppercase;
}
.sajeelo-chat-widget .sc-avatar.sm { width: 32px; height: 32px; font-size: 13px; }
.sajeelo-chat-widget .sc-header .sc-avatar { background: rgba(255,255,255,.2); }

.sajeelo-chat-widget .sc-search-wrap {
    padding: 8px 12px; background: #f0f2f5; flex-shrink: 0;
}
.sajeelo-chat-widget .sc-search-wrap input {
    width: 100%; border: none; border-radius: 8px;
    padding: 8px 12px; font-size: 13px; background: #fff;
    outline: none; box-sizing: border-box;
}

.sajeelo-chat-widget .sc-chat-list { flex: 1; overflow-y: auto; background: #fff; }
.sajeelo-chat-widget .sc-chat-item {
    display: flex; align-items: center; gap: 10px;
    padding: 10px 14px; cursor: pointer; transition: background .12s;
    border-bottom: 1px solid #f0f2f5;
}
.sajeelo-chat-widget .sc-chat-item:hover { background: #f0f2f5; }
.sajeelo-chat-widget .sc-chat-item .sc-item-body { flex: 1; min-width: 0; }
.sajeelo-chat-widget .sc-chat-item .sc-item-title {
    font-size: 14px; font-weight: 600; color: #111b21;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.sajeelo-chat-widget .sc-chat-item .sc-item-preview {
    font-size: 12px; color: #667781; white-space: nowrap;
    overflow: hidden; text-overflow: ellipsis; margin-top: 2px;
}
.sajeelo-chat-widget .sc-chat-item .sc-item-meta {
    display: flex; flex-direction: column; align-items: flex-end;
    gap: 4px; flex-shrink: 0;
}
.sajeelo-chat-widget .sc-chat-item .sc-item-time {
    font-size: 11px; color: #667781; white-space: nowrap;
}
.sajeelo-chat-widget .sc-chat-item .sc-item-time.has-unread { color: #25d366; font-weight: 600; }
.sajeelo-chat-widget .sc-unread {
    min-width: 18px; height: 18px; padding: 0 5px;
    background: #25d366; color: #fff; border-radius: 9px;
    font-size: 11px; font-weight: 700; line-height: 18px;
    text-align: center; display: none;
}
.sajeelo-chat-widget .sc-unread.visible { display: inline-block; }
.sajeelo-chat-widget .sc-list-empty {
    text-align: center; padding: 40px 20px; color: #8696a0; font-size: 13px;
}

.sajeelo-chat-widget .sc-messages {
    flex: 1; overflow-y: auto; padding: 10px 14px;
    background: #efeae2;
    display: flex; flex-direction: column; gap: 2px;
}

.sajeelo-chat-widget .sc-date-sep { text-align: center; margin: 8px 0; }
.sajeelo-chat-widget .sc-date-sep span {
    display: inline-block; background: rgba(225,218,208,.9);
    color: #54656f; font-size: 11px; font-weight: 500;
    padding: 4px 12px; border-radius: 7px;
}

.sajeelo-chat-widget .sc-bubble {
    max-width: 80%; padding: 6px 8px 4px 8px; border-radius: 8px;
    position: relative; word-wrap: break-word; line-height: 1.35;
    font-size: 13.5px; margin-bottom: 1px;
}
.sajeelo-chat-widget .sc-bubble.incoming {
    align-self: flex-start; background: #fff;
    border-top-left-radius: 2px; color: #111b21;
}
.sajeelo-chat-widget .sc-bubble.outgoing {
    align-self: flex-end; background: #d9fdd3;
    border-top-right-radius: 2px; color: #111b21;
}
.sajeelo-chat-widget .sc-bubble .sc-b-sender {
    font-size: 11.5px; font-weight: 600; color: #075e54; margin-bottom: 1px;
}
.sajeelo-chat-widget .sc-bubble .sc-b-text { display: inline; }
.sajeelo-chat-widget .sc-bubble .sc-b-meta {
    float: right; margin-left: 8px; margin-top: 4px;
    display: flex; align-items: center; gap: 3px; line-height: 1;
}
.sajeelo-chat-widget .sc-bubble .sc-b-time { font-size: 10.5px; color: #667781; }
.sajeelo-chat-widget .sc-bubble.outgoing .sc-b-time { color: #5c8a6b; }

.sajeelo-chat-widget .sc-tick { display: inline-flex; align-items: center; font-size: 14px; line-height: 1; }
.sajeelo-chat-widget .sc-tick-sent { color: #8696a0; }
.sajeelo-chat-widget .sc-tick-seen { color: #53bdeb; }

.sajeelo-chat-widget .sc-input-bar {
    display: flex; align-items: center; gap: 8px;
    padding: 8px 10px; background: #f0f2f5; flex-shrink: 0;
}
.sajeelo-chat-widget .sc-input-bar input {
    flex: 1; border: none; border-radius: 20px;
    padding: 9px 14px; font-size: 13.5px; background: #fff;
    outline: none; box-sizing: border-box;
}
.sajeelo-chat-widget .sc-input-bar .sc-send-btn {
    width: 38px; height: 38px; border-radius: 50%;
    background: #075e54; color: #fff; border: none; cursor: pointer;
    display: flex; align-items: center; justify-content: center;
    font-size: 16px; flex-shrink: 0; transition: background .15s;
}
.sajeelo-chat-widget .sc-input-bar .sc-send-btn:hover { background: #064e46; }

.sajeelo-chat-widget .sc-close {
    cursor: pointer; font-size: 16px; opacity: .8;
    transition: opacity .15s; background: none; border: none; color: #fff;
    padding: 0; line-height: 1;
}
.sajeelo-chat-widget .sc-close:hover { opacity: 1; }

.sajeelo-chat-widget .sc-chat-list::-webkit-scrollbar,
.sajeelo-chat-widget .sc-messages::-webkit-scrollbar { width: 5px; }
.sajeelo-chat-widget .sc-chat-list::-webkit-scrollbar-thumb,
.sajeelo-chat-widget .sc-messages::-webkit-scrollbar-thumb {
    background: rgba(0,0,0,.15); border-radius: 3px;
}

@media (max-width: 480px) {
    .sajeelo-chat-widget {
        width: calc(100vw - 20px) !important;
        right: 10px !important; bottom: 80px !important;
        height: 70vh; border-radius: 10px;
    }
    #floating-chat-icon { right: 16px !important; bottom: 16px !important; width: 50px; height: 50px; font-size: 20px; }
}
</style>`);
        }

        const TICK_SENT = '<span class="sc-tick sc-tick-sent">&#10003;</span>';
        const TICK_SEEN = '<span class="sc-tick sc-tick-seen">&#10003;&#10003;</span>';
        const API = 'sajeelo_customizations.api.chat_api';
        const current_user = frappe.session.user;

        let selected_chat = null;
        let poll_interval = null;
        let known_ids = new Set();

        const $fab = $(`
            <div id="floating-chat-icon">
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>
                </svg>
                <span class="fab-badge"></span>
            </div>
        `);
        $('body').append($fab);

        const $widget = $(`
            <div class="sajeelo-chat-widget">
                <div class="sc-list-screen active">
                    <div class="sc-header">
                        <span class="sc-h-title">Chats</span>
                        <div class="sc-h-actions">
                            <button class="sc-h-btn sc-new-chat-btn">+ New</button>
                            <button class="sc-close">&#10005;</button>
                        </div>
                    </div>
                    <div class="sc-search-wrap">
                        <input type="text" class="sc-search" placeholder="Search chats...">
                    </div>
                    <div class="sc-chat-list"></div>
                </div>
                <div class="sc-conv-screen">
                    <div class="sc-header">
                        <span class="sc-h-back">&#8592;</span>
                        <div class="sc-avatar sm sc-conv-avatar"></div>
                        <div style="flex:1;min-width:0;">
                            <div class="sc-h-title sc-conv-title"></div>
                        </div>
                        <button class="sc-close">&#10005;</button>
                    </div>
                    <div class="sc-messages"></div>
                    <div class="sc-input-bar">
                        <input type="text" class="sc-msg-input" placeholder="Type a message...">
                        <button class="sc-send-btn">
                            <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>
                        </button>
                    </div>
                </div>
            </div>
        `);
        $('body').append($widget);

        const $listScreen = $widget.find('.sc-list-screen');
        const $convScreen = $widget.find('.sc-conv-screen');
        const $chatList = $widget.find('.sc-chat-list');
        const $messages = $widget.find('.sc-messages');
        const $msgInput = $widget.find('.sc-msg-input');
        const $fabBadge = $fab.find('.fab-badge');

        var list_poll_interval = null;

        function startListPolling() {
            stopListPolling();
            list_poll_interval = setInterval(function () {
                if (!$widget.hasClass('open')) return;
                if ($listScreen.hasClass('active')) {
                    loadChatList();
                }
            }, 5000);
        }

        function stopListPolling() {
            if (list_poll_interval) {
                clearInterval(list_poll_interval);
                list_poll_interval = null;
            }
        }

        function closeWidget() {
            $widget.removeClass('open');
            stopPolling();
            stopListPolling();
            refreshBadge();
        }

        $fab.on('click', function () {
            if ($widget.hasClass('open')) {
                closeWidget();
            } else {
                $widget.addClass('open');
                showScreen('list');
                loadChatList();
            }
        });
        $widget.on('click', '.sc-close', closeWidget);

        function showScreen(screen) {
            if (screen === 'list') {
                $listScreen.addClass('active');
                $convScreen.removeClass('active');
                selected_chat = null;
                stopPolling();
                loadChatList();
                startListPolling();
            } else {
                $listScreen.removeClass('active');
                $convScreen.addClass('active');
                stopListPolling();
            }
        }

        $widget.on('click', '.sc-h-back', function () {
            showScreen('list');
        });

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
                        openChat(select_name, chats.find(function (c) { return c.name === select_name; }));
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
                return;
            }

            filtered.forEach(function (chat) {
                var initials = getInitials(chat.chat_title);
                var time = relativeTime(chat.last_message_at);
                var preview = frappe.utils.escape_html(chat.last_message_preview || '');
                var unread = chat.unread_count || 0;

                $chatList.append(
                    '<div class="sc-chat-item" data-chat="' + chat.name + '">' +
                        '<div class="sc-avatar">' + initials + '</div>' +
                        '<div class="sc-item-body">' +
                            '<div class="sc-item-title">' + frappe.utils.escape_html(chat.chat_title || chat.name) + '</div>' +
                            '<div class="sc-item-preview">' + (preview || 'No messages yet') + '</div>' +
                        '</div>' +
                        '<div class="sc-item-meta">' +
                            '<span class="sc-item-time ' + (unread ? 'has-unread' : '') + '">' + time + '</span>' +
                            '<span class="sc-unread ' + (unread ? 'visible' : '') + '">' + unread + '</span>' +
                        '</div>' +
                    '</div>'
                );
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

        function openChat(chat_name, chat_meta) {
            selected_chat = chat_name;
            known_ids = new Set();
            $messages.empty();

            var title = (chat_meta && chat_meta.chat_title) || chat_name;
            $convScreen.find('.sc-conv-title').text(title);
            $convScreen.find('.sc-conv-avatar').text(getInitials(title));

            showScreen('conversation');
            loadMessages(chat_name);
            markSeen(chat_name);
            startPolling();
            setTimeout(function () { $msgInput.focus(); }, 100);
        }

        function loadMessages(chat_name, silent) {
            frappe.call({
                method: API + '.get_chat_messages',
                args: { chat_name: chat_name },
                async: true,
                callback: function (r) {
                    if (!r.message || chat_name !== selected_chat) return;
                    var msgs = r.message;
                    var new_ids = new Set(msgs.map(function (m) { return m.name; }));
                    if (silent && setsEqual(new_ids, known_ids)) {
                        updateTicksInPlace(msgs);
                        return;
                    }
                    known_ids = new_ids;
                    renderMessages(msgs);
                }
            });
        }

        function updateTicksInPlace(msgs) {
            msgs.forEach(function (m) {
                if (m.sender !== current_user) return;
                var $bubble = $messages.find('.sc-bubble[data-id="' + m.name + '"]');
                if (!$bubble.length) return;
                var $tickSpan = $bubble.find('.sc-tick');
                if (m.is_seen && !$tickSpan.hasClass('sc-tick-seen')) {
                    $tickSpan.replaceWith(TICK_SEEN);
                }
            });
        }

        function renderMessages(msgs) {
            $messages.empty();
            var last_date = null;

            msgs.forEach(function (m) {
                var msg_date = formatDateLabel(m.sent_at);
                if (msg_date !== last_date) {
                    $messages.append('<div class="sc-date-sep"><span>' + msg_date + '</span></div>');
                    last_date = msg_date;
                }

                var is_me = m.sender === current_user;
                var side = is_me ? 'outgoing' : 'incoming';
                var time = formatTime(m.sent_at);
                var content = frappe.utils.escape_html(m.content || '');
                var tick = is_me ? (m.is_seen ? TICK_SEEN : TICK_SENT) : '';
                var sender_label = (!is_me)
                    ? '<div class="sc-b-sender">' + frappe.utils.escape_html(m.sender_name || m.sender) + '</div>'
                    : '';

                $messages.append(
                    '<div class="sc-bubble ' + side + '" data-id="' + m.name + '">' +
                        sender_label +
                        '<span class="sc-b-text">' + content + '</span>' +
                        '<span class="sc-b-meta">' +
                            '<span class="sc-b-time">' + time + '</span>' +
                            tick +
                        '</span>' +
                    '</div>'
                );
            });

            $messages.scrollTop($messages[0].scrollHeight);
        }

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

            $messages.append(
                '<div class="sc-bubble outgoing" data-id="' + temp_id + '">' +
                    '<span class="sc-b-text">' + content + '</span>' +
                    '<span class="sc-b-meta">' +
                        '<span class="sc-b-time">' + time + '</span>' +
                        TICK_SENT +
                    '</span>' +
                '</div>'
            );
            $messages.scrollTop($messages[0].scrollHeight);
            $msgInput.val('');

            frappe.call({
                method: API + '.send_chat_message',
                args: { chat_name: selected_chat, content: msg },
                callback: function (r) {
                    if (r.message && r.message.sent_at) {
                        var $tmp = $messages.find('[data-id="' + temp_id + '"]');
                        if ($tmp.length && r.message.name) {
                            $tmp.attr('data-id', r.message.name);
                            known_ids.add(r.message.name);
                        }
                    }
                }
            });
        }

        function markSeen(chat_name) {
            frappe.call({
                method: API + '.mark_messages_as_seen',
                args: { chat_name: chat_name },
            });
        }

        function startPolling() {
            stopPolling();
            if (!selected_chat) return;
            poll_interval = setInterval(function () {
                if (!selected_chat) return;
                loadMessages(selected_chat, true);
                markSeen(selected_chat);
            }, 5000);
        }

        function stopPolling() {
            if (poll_interval) {
                clearInterval(poll_interval);
                poll_interval = null;
            }
        }

        $widget.on('click', '.sc-new-chat-btn', function () {
            frappe.prompt([
                { fieldname: 'chat_title', label: 'Chat Title', fieldtype: 'Data', reqd: 1 },
                { fieldname: 'participant', label: 'Participant', fieldtype: 'Link', options: 'User', reqd: 1 }
            ], function (values) {
                frappe.call({
                    method: API + '.create_chat',
                    args: {
                        chat_title: values.chat_title,
                        chat_type: 'Direct',
                        participants: JSON.stringify([values.participant]),
                    },
                    callback: function (r) {
                        if (r.message) {
                            frappe.toast({ message: 'Chat created', indicator: 'green' });
                            loadChatList(r.message.name);
                        }
                    }
                });
            }, 'New Chat', 'Create');
        });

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

        setInterval(function () {
            if ($widget.hasClass('open')) return;
            refreshBadge();
        }, 10000);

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
                var today = new Date();
                today.setHours(0, 0, 0, 0);
                var msg_day = new Date(d);
                msg_day.setHours(0, 0, 0, 0);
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
                var today = new Date();
                today.setHours(0, 0, 0, 0);
                var msg_day = new Date(d);
                msg_day.setHours(0, 0, 0, 0);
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
