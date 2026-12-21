    var TARGET_USER_ID = window.INFOBOARD_ADMIN.targetUserId;
    var PICKER_MEDIA = window.INFOBOARD_ADMIN.pickerMedia;

    // Confirm dialogs: <form data-confirm="...">. The text stays plain data, so names
    // containing quotes can never break or inject script.
    document.addEventListener('submit', function(e) {
        var msg = e.target && e.target.dataset ? e.target.dataset.confirm : '';
        if (msg && !confirm(msg)) e.preventDefault();
    });

    // Tab switching
    function switchTab(name, btn) {
        ['displays', 'content', 'users', 'logs'].forEach(function(t) {
            var el = document.getElementById('tab-' + t);
            if (el) el.style.display = t === name ? '' : 'none';
        });
        document.querySelectorAll('.tab-btn').forEach(function(b) { b.classList.remove('active'); });
        btn.classList.add('active');
        sessionStorage.setItem('adminTab', name);
        if (name === 'logs' && typeof window.loadAdminLogs === 'function') {
            window.loadAdminLogs(1);
        }
    }
    // Restore tab on page load
    (function() {
        var saved = sessionStorage.getItem('adminTab') || 'displays';
        if (saved !== 'displays') {
            var btn = document.querySelector('[data-tab="' + saved + '"]');
            if (btn) switchTab(saved, btn);
        }
    })();

    // Auto-submit media search with debounce (replaces redundant "Filtern" button)
    (function() {
        var inp = document.getElementById('media-q-input');
        var form = document.getElementById('media-filter-form');
        if (!inp || !form) return;
        var timer = null;
        var initialVal = inp.value;
        function submitSearch() {
            if (inp.value === initialVal) return;
            try { sessionStorage.setItem('mediaSearchFocus', '1'); } catch (e) {}
            form.submit();
        }
        inp.addEventListener('input', function() {
            clearTimeout(timer);
            timer = setTimeout(submitSearch, 380);
        });
        inp.addEventListener('search', function() {
            clearTimeout(timer);
            submitSearch();
        });
        try {
            if (sessionStorage.getItem('mediaSearchFocus') === '1') {
                sessionStorage.removeItem('mediaSearchFocus');
                var contentTab = document.getElementById('tab-content');
                if (contentTab && contentTab.style.display !== 'none') {
                    inp.focus();
                    var len = inp.value.length;
                    if (inp.setSelectionRange) inp.setSelectionRange(len, len);
                }
            }
        } catch (e) {}
    })();

    // Accordion display drawer helper (only one drawer open per display at a time)
    var DISPLAY_DRAWERS = {
        settings: { prefix: 'display-settings-', btnPrefix: 'btn-toggle-settings-', label: '⚙ Einstellungen' },
        layout:   { prefix: 'display-layout-',   btnPrefix: 'btn-toggle-layout-',   label: '⊞ Layout' },
        schedule: { prefix: 'display-schedule-', btnPrefix: 'btn-toggle-schedule-', label: '📅 Anzeigeplan' },
        power:    { prefix: 'display-power-',    btnPrefix: 'btn-toggle-power-',    label: '⚡ Ein- und Ausschaltzeiten' }
    };

    function _setDrawerState(kind, id, open) {
        var cfg = DISPLAY_DRAWERS[kind];
        if (!cfg) return;
        var panel = document.getElementById(cfg.prefix + id);
        var btn = document.getElementById(cfg.btnPrefix + id);
        if (panel) panel.style.display = open ? 'block' : 'none';
        if (btn) {
            btn.classList.toggle('active', open);
            btn.innerHTML = cfg.label + (open ? ' ▴' : ' ▾');
        }
    }

    function _toggleAccordionDrawer(kind, id) {
        var cfg = DISPLAY_DRAWERS[kind];
        var panel = cfg ? document.getElementById(cfg.prefix + id) : null;
        if (!panel) return;
        var shouldOpen = panel.style.display === 'none';
        Object.keys(DISPLAY_DRAWERS).forEach(function(k) {
            _setDrawerState(k, id, shouldOpen && k === kind);
        });
        var state = {};
        try { state = JSON.parse(sessionStorage.getItem('openDisplayDrawers') || '{}'); } catch (e) {}
        if (shouldOpen) state[id] = kind;
        else delete state[id];
        sessionStorage.setItem('openDisplayDrawers', JSON.stringify(state));
    }

    function _restoreAccordionDrawers() {
        var state = {};
        try { state = JSON.parse(sessionStorage.getItem('openDisplayDrawers') || '{}'); } catch (e) {}
        Object.keys(state).forEach(function(id) {
            if (DISPLAY_DRAWERS[state[id]]) _setDrawerState(state[id], id, true);
        });
    }

    function toggleDisplaySettings(id) { _toggleAccordionDrawer('settings', id); }
    function toggleDisplayLayout(id)   { _toggleAccordionDrawer('layout', id); }
    function toggleDisplaySchedule(id) { _toggleAccordionDrawer('schedule', id); }
    function toggleDisplayPower(id)    { _toggleAccordionDrawer('power', id); }

    function toggleBurnInInterval(displayId, mode) {
        var isStd = (mode === 'standard');
        var wrap = document.getElementById('burn-in-interval-wrap-' + displayId);
        var sel = document.getElementById('burn-in-interval-sel-' + displayId);
        if (wrap) wrap.style.opacity = isStd ? '1' : '0.5';
        if (sel) sel.disabled = !isStd;
    }

    function toggleBrowserRestartFields(displayId, mode) {
        var isOff        = (mode === 'off');
        var showWeekday  = (mode === 'weekly');
        var showTime     = (mode !== 'interval');
        var enableTime   = (mode === 'daily' || mode === 'weekly');
        var showInterval = (mode === 'interval');

        var detailCol = document.getElementById('browser-restart-detail-col-' + displayId);
        var wdWrap    = document.getElementById('browser-restart-weekday-wrap-' + displayId);
        var wdSel     = document.getElementById('browser-restart-weekday-sel-' + displayId);
        var tmWrap    = document.getElementById('browser-restart-time-wrap-' + displayId);
        var tmInp     = document.getElementById('browser-restart-time-inp-' + displayId);
        var intWrap   = document.getElementById('browser-restart-interval-wrap-' + displayId);
        var intSel    = document.getElementById('browser-restart-interval-sel-' + displayId);

        if (detailCol) detailCol.style.opacity = isOff ? '0.5' : '1';
        if (wdWrap)    wdWrap.style.display    = showWeekday ? '' : 'none';
        if (wdSel)     wdSel.disabled          = !showWeekday;
        if (tmWrap)    tmWrap.style.display    = showTime ? '' : 'none';
        if (tmInp)     tmInp.disabled          = !enableTime;
        if (intWrap)   intWrap.style.display   = showInterval ? '' : 'none';
        if (intSel)    intSel.disabled         = !showInterval;
    }

    function toggleHeaderFields(displayId, enabled) {
        var clockWrap = document.getElementById('header-clock-wrap-' + displayId);
        var clockCb   = document.getElementById('header-clock-' + displayId);
        var titleInp  = document.getElementById('header-title-' + displayId);
        var logoWrap  = document.getElementById('header-logo-wrap-' + displayId);
        var logoFile  = document.getElementById('header-logo-file-' + displayId);
        var logoRem   = document.getElementById('header-logo-remove-' + displayId);
        if (clockWrap) clockWrap.style.opacity = enabled ? '1' : '0.5';
        if (clockCb)   clockCb.disabled = !enabled;
        if (titleInp) {
            titleInp.disabled = !enabled;
            titleInp.style.opacity = enabled ? '1' : '0.5';
        }
        if (logoWrap) logoWrap.style.opacity = enabled ? '1' : '0.5';
        if (logoFile) logoFile.disabled = !enabled;
        if (logoRem)  logoRem.disabled  = !enabled;
    }

    function toggleTickerFields(displayId, enabled) {
        var speedSel = document.getElementById('ticker-speed-' + displayId);
        if (speedSel) {
            speedSel.disabled = !enabled;
            speedSel.style.opacity = enabled ? '1' : '0.5';
        }
    }

    function applyResolutionPreset(displayId, width, height) {
        var w = document.getElementById('disp-width-' + displayId);
        var h = document.getElementById('disp-height-' + displayId);
        if (w) w.value = width;
        if (h) h.value = height;
    }

    function focusPlaylistZone(displayId, zoneIndex) {
        var panel = document.getElementById('zone-panel-' + displayId + '-' + zoneIndex);
        if (!panel) return;
        panel.scrollIntoView({ behavior: 'smooth', block: 'center' });
        panel.classList.remove('is-highlighted');
        void panel.offsetWidth;
        panel.classList.add('is-highlighted');
        if (panel.__highlightTimer) clearTimeout(panel.__highlightTimer);
        panel.__highlightTimer = setTimeout(function() {
            panel.classList.remove('is-highlighted');
        }, 4300);
        var addBtn = panel.querySelector('.zone-add-trigger-btn');
        if (addBtn) {
            setTimeout(function() {
                try { addBtn.focus({ preventScroll: true }); }
                catch (e) { addBtn.focus(); }
            }, 220);
        }
    }

    function copyKioskUrl(btn, path) {
        var fullUrl = window.location.origin + path;
        var origText = btn.textContent;
        function markCopied() {
            btn.textContent = '✓ Kopiert';
            setTimeout(function() { btn.textContent = origText; }, 1800);
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(fullUrl).then(markCopied).catch(function() {
                window.prompt('Kiosk-URL kopieren:', fullUrl);
            });
        } else {
            var ta = document.createElement('textarea');
            ta.value = fullUrl;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            try { document.execCommand('copy'); markCopied(); }
            catch (e) { window.prompt('Kiosk-URL kopieren:', fullUrl); }
            document.body.removeChild(ta);
        }
    }

    function selectLayoutPresetCard(radio) {
        var grid = radio.closest('.layout-preset-grid');
        if (!grid) return;
        grid.querySelectorAll('.layout-preset-card').forEach(function(card) {
            card.classList.remove('is-selected');
        });
        var parent = radio.closest('.layout-preset-card');
        if (parent) parent.classList.add('is-selected');
    }

    function triggerManualScreenWash(displayId, btn) {
        var msg = document.getElementById('screen-wash-msg-' + displayId);
        if (btn) btn.disabled = true;
        fetch('/admin/display/' + displayId + '/screen-wash', {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (btn) btn.disabled = false;
                if (!msg) return;
                msg.style.display = 'block';
                if (data.ok) {
                    msg.style.color = '#28a745';
                    msg.textContent = '✓ Ausgelöst – startet in wenigen Sekunden auf dem Display.';
                } else {
                    msg.style.color = '#dc3545';
                    msg.textContent = data.error || 'Fehler beim Auslösen.';
                }
                clearTimeout(msg._t);
                msg._t = setTimeout(function() { msg.style.display = 'none'; }, 6000);
            })
            .catch(function() {
                if (btn) btn.disabled = false;
                if (msg) {
                    msg.style.display = 'block';
                    msg.style.color = '#dc3545';
                    msg.textContent = 'Fehler beim Auslösen.';
                }
            });
    }

    function triggerManualBrowserRestart(displayId, btn) {
        if (!confirm('Firefox auf diesem Kiosk-Display jetzt neu starten?')) return;
        var msg = document.getElementById('screen-wash-msg-' + displayId);
        if (btn) btn.disabled = true;
        fetch('/admin/display/' + displayId + '/browser-restart', {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (btn) btn.disabled = false;
                if (!msg) return;
                msg.style.display = 'block';
                if (data.ok) {
                    msg.style.color = '#28a745';
                    msg.textContent = '✓ Browser-Neustart ausgelöst – Kiosk startet in bis zu 30 Sekunden neu.';
                } else {
                    msg.style.color = '#dc3545';
                    msg.textContent = data.error || 'Fehler beim Auslösen.';
                }
                clearTimeout(msg._t);
                msg._t = setTimeout(function() { msg.style.display = 'none'; }, 8000);
            })
            .catch(function() {
                if (btn) btn.disabled = false;
                if (msg) {
                    msg.style.display = 'block';
                    msg.style.color = '#dc3545';
                    msg.textContent = 'Fehler beim Auslösen.';
                }
            });
    }

    function _formatPowerDuration(onVal, offVal) {
        if (!onVal && !offVal) return 'Inaktiv';
        if (onVal && !offVal) return 'Nur Ein';
        if (!onVal && offVal) return 'Nur Aus';
        var onParts = onVal.split(':');
        var offParts = offVal.split(':');
        if (onParts.length < 2 || offParts.length < 2) return 'Aktiv';
        var onMin = parseInt(onParts[0], 10) * 60 + parseInt(onParts[1], 10);
        var offMin = parseInt(offParts[0], 10) * 60 + parseInt(offParts[1], 10);
        if (isNaN(onMin) || isNaN(offMin)) return 'Aktiv';
        var diff = offMin - onMin;
        if (diff <= 0) diff += 24 * 60;
        var h = Math.floor(diff / 60);
        var m = diff % 60;
        return h + 'h ' + (m < 10 ? '0' : '') + m + 'm';
    }

    function _refreshPowerDayRow(displayId, wd) {
        var form = document.getElementById('power-form-' + displayId);
        if (!form) return;
        var row = form.querySelector('[data-power-day-row="' + wd + '"]');
        var onInput = form.querySelector('input[name="power_on_' + wd + '"]');
        var offInput = form.querySelector('input[name="power_off_' + wd + '"]');
        var cb = row ? row.querySelector('.power-day-toggle') : null;
        var durEl = document.getElementById('power-dur-' + displayId + '-' + wd);
        var onVal = onInput ? onInput.value : '';
        var offVal = offInput ? offInput.value : '';
        var active = !!(onVal || offVal);
        if (cb) cb.checked = active;
        if (row) row.classList.toggle('is-inactive', !active);
        if (durEl) durEl.textContent = _formatPowerDuration(onVal, offVal);
    }

    function _refreshPowerActiveCount(displayId) {
        var form = document.getElementById('power-form-' + displayId);
        var badge = document.getElementById('power-active-count-' + displayId);
        if (!form || !badge) return;
        var count = 0;
        for (var wd = 0; wd < 7; wd++) {
            var onInput = form.querySelector('input[name="power_on_' + wd + '"]');
            var offInput = form.querySelector('input[name="power_off_' + wd + '"]');
            if ((onInput && onInput.value) || (offInput && offInput.value)) count++;
        }
        badge.textContent = count + ' / 7 Tage aktiv';
    }

    function onPowerTimeChanged(displayId, wd) {
        _refreshPowerDayRow(displayId, wd);
        _refreshPowerActiveCount(displayId);
    }

    function togglePowerDay(displayId, wd, enabled) {
        var form = document.getElementById('power-form-' + displayId);
        if (!form) return;
        var onInput = form.querySelector('input[name="power_on_' + wd + '"]');
        var offInput = form.querySelector('input[name="power_off_' + wd + '"]');
        if (!onInput || !offInput) return;
        if (!enabled) {
            if (onInput.value) onInput.dataset.prevVal = onInput.value;
            if (offInput.value) offInput.dataset.prevVal = offInput.value;
            onInput.value = '';
            offInput.value = '';
        } else {
            if (!onInput.value && !offInput.value) {
                onInput.value = onInput.dataset.prevVal || '07:00';
                offInput.value = offInput.dataset.prevVal || '18:00';
            }
        }
        _refreshPowerDayRow(displayId, wd);
        _refreshPowerActiveCount(displayId);
    }

    function copyMondayPowerTimes(displayId, endWd) {
        var form = document.getElementById('power-form-' + displayId);
        if (!form) return;
        var lastWd = (typeof endWd === 'number') ? endWd : 4;
        var monOn = form.querySelector('input[name="power_on_0"]').value;
        var monOff = form.querySelector('input[name="power_off_0"]').value;
        for (var wd = 1; wd <= lastWd; wd++) {
            var onInput = form.querySelector('input[name="power_on_' + wd + '"]');
            var offInput = form.querySelector('input[name="power_off_' + wd + '"]');
            if (onInput) onInput.value = monOn;
            if (offInput) offInput.value = monOff;
            _refreshPowerDayRow(displayId, wd);
        }
        _refreshPowerActiveCount(displayId);
    }

    function applyWorkweekPowerPreset(displayId, onTime, offTime) {
        var form = document.getElementById('power-form-' + displayId);
        if (!form) return;
        for (var wd = 0; wd <= 4; wd++) {
            var onInput = form.querySelector('input[name="power_on_' + wd + '"]');
            var offInput = form.querySelector('input[name="power_off_' + wd + '"]');
            if (onInput) onInput.value = onTime;
            if (offInput) offInput.value = offTime;
            _refreshPowerDayRow(displayId, wd);
        }
        _refreshPowerActiveCount(displayId);
    }

    function clearAllPowerTimes(displayId) {
        var form = document.getElementById('power-form-' + displayId);
        if (!form) return;
        for (var wd = 0; wd < 7; wd++) {
            var onInput = form.querySelector('input[name="power_on_' + wd + '"]');
            var offInput = form.querySelector('input[name="power_off_' + wd + '"]');
            if (onInput) onInput.value = '';
            if (offInput) offInput.value = '';
            _refreshPowerDayRow(displayId, wd);
        }
        _refreshPowerActiveCount(displayId);
    }

    function updatePowerPauseUI(displayId) {
        var fromInput = document.getElementById('power-pause-from-' + displayId);
        var untilInput = document.getElementById('power-pause-' + displayId);
        var clearBtn = document.getElementById('power-pause-clear-' + displayId);
        var box = document.getElementById('power-pause-box-' + displayId);
        var fromVal = fromInput ? fromInput.value : '';
        var untilVal = untilInput ? untilInput.value : '';
        var todayIso = (fromInput && fromInput.dataset.today) ? fromInput.dataset.today : '';
        if (untilInput) {
            untilInput.min = fromVal || todayIso;
            if (fromVal && untilVal && untilVal < fromVal) {
                untilInput.value = fromVal;
                untilVal = fromVal;
            }
        }
        var hasVal = !!(fromVal || untilVal);
        if (clearBtn) clearBtn.style.display = hasVal ? '' : 'none';
        if (box) box.classList.toggle('is-paused', hasVal);
    }

    function clearPowerPause(displayId) {
        var fromInput = document.getElementById('power-pause-from-' + displayId);
        var untilInput = document.getElementById('power-pause-' + displayId);
        if (fromInput) fromInput.value = '';
        if (untilInput) untilInput.value = '';
        updatePowerPauseUI(displayId);
        if (fromInput) fromInput.focus();
    }

    function updatePowerCecEnabledUI(displayId, cecDeviceValue) {
        var form = document.getElementById('power-form-' + displayId);
        if (!form) return;
        var isDisabled = !cecDeviceValue;
        form.classList.toggle('is-cec-disabled', isDisabled);
        form.querySelectorAll('.power-manual-bar, .power-pause-box, .power-week-card').forEach(function(section) {
            section.setAttribute('aria-disabled', isDisabled ? 'true' : 'false');
            section.querySelectorAll('input, button, select').forEach(function(ctrl) {
                if (isDisabled) ctrl.setAttribute('tabindex', '-1');
                else ctrl.removeAttribute('tabindex');
            });
        });
    }

    // Initialize live durations and CEC disabled state for all rendered power schedules
    document.querySelectorAll('form[id^="power-form-"]').forEach(function(form) {
        var did = form.id.replace('power-form-', '');
        for (var wd = 0; wd < 7; wd++) {
            _refreshPowerDayRow(did, wd);
        }
        _refreshPowerActiveCount(did);
        var cecSel = form.querySelector('select[name="cec_device"]');
        if (cecSel) updatePowerCecEnabledUI(did, cecSel.value);
    });

    _restoreAccordionDrawers();

    // Toggle new display form
    function toggleNewDisplayForm() {
        var form = document.getElementById('new-display-form');
        var btnTop = document.getElementById('btn-new-display-top');
        if (!form) return;
        var isHidden = form.style.display === 'none';
        if (isHidden) {
            form.style.display = 'block';
            if (btnTop) btnTop.textContent = '✕ Abbrechen';
            var nameInput = form.querySelector('input[name="name"]');
            if (nameInput) nameInput.focus();
        } else {
            form.style.display = 'none';
            if (btnTop) btnTop.textContent = '+ Neues Display';
        }
    }

    // Toggle new user form
    function toggleNewUserForm() {
        var form = document.getElementById('new-user-form');
        var btn = document.getElementById('btn-new-user');
        if (!form) return;
        var isHidden = form.style.display === 'none';
        if (isHidden) {
            form.style.display = 'block';
            if (btn) btn.textContent = '✕ Abbrechen';
            var nameInput = form.querySelector('input[name="display_name"]');
            if (nameInput) nameInput.focus();
        } else {
            form.style.display = 'none';
            if (btn) btn.textContent = '+ Neuer Benutzer';
        }
    }

    // Collapsible user edit drawers (state persisted in sessionStorage)
    function _setUserCardState(userId, open) {
        var card = document.getElementById('user-card-' + userId);
        var drawer = document.getElementById('user-drawer-' + userId);
        var btn = document.getElementById('btn-toggle-user-' + userId);
        if (!drawer) return;
        drawer.style.display = open ? 'block' : 'none';
        if (card) card.classList.toggle('is-open', open);
        if (btn) {
            btn.classList.toggle('active', open);
            btn.innerHTML = open ? '✎ Bearbeiten ▴' : '✎ Bearbeiten ▾';
        }
    }

    function _saveOpenUserDrawers() {
        var openIds = [];
        document.querySelectorAll('.user-card.is-open').forEach(function(card) {
            var m = card.id.match(/^user-card-(\d+)$/);
            if (m) openIds.push(m[1]);
        });
        try { sessionStorage.setItem('openUserDrawers', JSON.stringify(openIds)); } catch (e) {}
    }

    function toggleUserCard(userId) {
        var drawer = document.getElementById('user-drawer-' + userId);
        if (!drawer) return;
        var willOpen = drawer.style.display === 'none';
        _setUserCardState(userId, willOpen);
        _saveOpenUserDrawers();
    }

    function focusUserCard(userId) {
        var card = document.getElementById('user-card-' + userId);
        if (!card) return;
        _setUserCardState(userId, true);
        _saveOpenUserDrawers();
        card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        card.classList.remove('is-highlighted');
        void card.offsetWidth;
        card.classList.add('is-highlighted');
        setTimeout(function() { card.classList.remove('is-highlighted'); }, 1500);
    }

    (function() {
        try {
            var saved = JSON.parse(sessionStorage.getItem('openUserDrawers') || '[]');
            if (Array.isArray(saved)) {
                saved.forEach(function(uid) { _setUserCardState(uid, true); });
            }
        } catch (e) {}

        var params = new URLSearchParams(window.location.search);
        var openUser = params.get('open_user');
        if (openUser && /^\d+$/.test(openUser)) {
            var usersTabBtn = document.querySelector('[data-tab="users"]');
            if (usersTabBtn) switchTab('users', usersTabBtn);
            focusUserCard(openUser);
            params.delete('open_user');
            var cleanUrl = window.location.pathname + (params.toString() ? '?' + params.toString() : '') + window.location.hash;
            window.history.replaceState({}, '', cleanUrl);
        }
    })();

    function switchUploadTab(mode, btn) {
        document.querySelectorAll('.upload-pane').forEach(function(p) { p.style.display = 'none'; });
        document.querySelectorAll('.upload-tab-btn').forEach(function(b) { b.classList.remove('active'); });
        var pane = document.getElementById('upload-pane-' + mode);
        if (pane) pane.style.display = '';
        if (btn) btn.classList.add('active');
        try { sessionStorage.setItem('infoboard_upload_tab', mode); } catch (e) {}
    }
    (function() {
        try {
            var saved = sessionStorage.getItem('infoboard_upload_tab');
            if (saved && saved !== 'file') {
                var btn = document.querySelector('.upload-tab-btn[data-upload-tab="' + saved + '"]');
                if (btn) switchUploadTab(saved, btn);
            }
        } catch (e) {}
    })();

    function toggleRename(id) {
        var form = document.getElementById('rename-' + id);
        if (!form) return;
        var isOpen = form.classList.toggle('active');
        if (isOpen) {
            var input = form.querySelector('input[name="new_name"]');
            if (input) {
                input.focus();
                input.select();
            }
        }
    }
    function openMediaOwnerSelect(mediaId) {
        var badge = document.getElementById('owner-badge-' + mediaId);
        var sel = document.getElementById('owner-select-' + mediaId);
        if (!badge || !sel) return;
        sel.value = badge.dataset.ownerId || '0';
        badge.style.visibility = 'hidden';
        sel.style.display = 'inline-block';
        sel.focus();
    }
    function closeMediaOwnerSelect(mediaId) {
        var badge = document.getElementById('owner-badge-' + mediaId);
        var sel = document.getElementById('owner-select-' + mediaId);
        if (!badge || !sel || sel.disabled) return;
        sel.style.display = 'none';
        badge.style.visibility = '';
    }
    function saveMediaOwner(mediaId, sel) {
        var badge = document.getElementById('owner-badge-' + mediaId);
        if (!badge || !sel) return;
        var prevId = badge.dataset.ownerId || '0';
        var newId = sel.value;
        if (newId === prevId) {
            closeMediaOwnerSelect(mediaId);
            return;
        }
        sel.disabled = true;
        fetch('/admin/media/' + mediaId + '/owner', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'user_id=' + encodeURIComponent(newId)
        }).then(function(r) { return r.json(); }).then(function(data) {
            sel.disabled = false;
            if (!data || !data.ok) {
                sel.value = prevId;
                closeMediaOwnerSelect(mediaId);
                return;
            }
            badge.dataset.ownerId = String(data.user_id);
            badge.style.background = data.user_id === -1 ? '#0d9488' : (data.user_id === 0 ? '#667eea' : '#6c757d');
            var lbl = badge.querySelector('.owner-badge-label');
            if (lbl) lbl.textContent = data.owner_name === 'Administrator' ? 'Admin' : data.owner_name;
            closeMediaOwnerSelect(mediaId);
            badge.style.boxShadow = '0 0 0 2px #22c55e';
            setTimeout(function() { badge.style.boxShadow = ''; }, 1000);
        }).catch(function() {
            sel.disabled = false;
            sel.value = prevId;
            closeMediaOwnerSelect(mediaId);
        });
    }
    function toggleUrlOpts(id) {
        var row = document.getElementById('url-opts-' + id);
        row.style.display = row.style.display === 'none' ? '' : 'none';
    }
    function toggleYtOpts(id) {
        var row = document.getElementById('yt-opts-' + id);
        row.style.display = row.style.display === 'table-row' ? 'none' : 'table-row';
    }
    function toggleCcLang(id) {
        var checked = document.getElementById('cc-' + id).checked;
        document.getElementById('cc-lang-label-' + id).style.display = checked ? '' : 'none';
    }

    // Duration auto-save on change (display playlists)
    document.addEventListener('change', function(e) {
        if (!e.target.classList.contains('dur-input') || e.target.classList.contains('zone-dur-input')) return;
        var displayId = e.target.dataset.display;
        var itemId    = e.target.dataset.item;
        var duration  = parseInt(e.target.value);
        if (!duration || duration < 1) return;
        fetch('/admin/display/' + displayId + '/playlist/item/' + itemId + '/duration', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'duration=' + duration + '&user_id=' + TARGET_USER_ID
        }).then(function(r) { return r.json(); }).then(function(data) {
            var cell = e.target.closest('.dur-cell');
            var saved = cell.querySelector('.dur-saved');
            if (!saved) {
                saved = document.createElement('span');
                saved.className = 'dur-saved';
                saved.style.cssText = 'font-size:11px;display:block;transition:opacity 0.5s;';
                cell.appendChild(saved);
            }
            var durTarget = e.target.closest('.dur-input-group') || e.target;
            durTarget.style.borderColor = data.ok ? '#28a745' : '#dc3545';
            saved.style.opacity = '1';
            saved.style.color = data.ok ? '#28a745' : '#dc3545';
            saved.textContent = data.ok ? 'gespeichert' : 'Fehler';
            clearTimeout(saved._t);
            saved._t = setTimeout(function() {
                durTarget.style.borderColor = '';
                saved.style.opacity = '0';
            }, 1500);
            if (data.ok) {
                updatePerUnitInfo(cell, duration);
                updatePlaylistSummary(e.target.closest('tbody'));
            }
        });
    });

    var TYPE_LABELS = { pdf: 'PDF', image: 'Bild', video: 'Video', youtube: 'YouTube', url: 'Website', gallery: 'Galerie' };

    function updatePlaylistSummary(tbody) {
        if (!tbody) return;
        var summaryEl = null;
        if (tbody.dataset.display) {
            summaryEl = document.querySelector('[data-summary-display="' + tbody.dataset.display + '"]');
        } else if (tbody.dataset.zone) {
            summaryEl = document.querySelector('[data-summary-zone="' + tbody.dataset.zone + '"]');
        }
        if (!summaryEl) return;
        var rows = tbody.querySelectorAll('tr');
        var panel = tbody.closest('.zone-panel');
        var addBtn = panel ? panel.querySelector('.zone-add-trigger-btn') : null;
        if (addBtn) {
            addBtn.textContent = rows.length === 0 ? '+ ersten Inhalt hinzufügen' : '+ weiteren Inhalt hinzufügen';
        }
        if (rows.length === 0) {
            summaryEl.textContent = summaryEl.dataset.emptyLabel || 'Leer';
            return;
        }
        var total = 0;
        rows.forEach(function(r) {
            var inp = r.querySelector('.dur-input');
            var val = inp ? parseInt(inp.value, 10) : 0;
            if (!isNaN(val) && val > 0) total += val;
        });
        var label = rows.length === 1 ? '1 Eintrag' : (rows.length + ' Einträge');
        summaryEl.textContent = label + ' · ' + total + ' s gesamt';
    }

    function updateDisplayPreview(displayId, slots) {
        if (!displayId || !Array.isArray(slots)) return;
        var preview = document.querySelector('.display-preview[data-display-preview="' + displayId + '"]');
        if (!preview) return;
        var pzEls = preview.querySelectorAll('.pz');
        var multiZone = pzEls.length > 1;
        pzEls.forEach(function(pzEl, idx) {
            var zi = pzEl.dataset.zoneIndex !== undefined ? parseInt(pzEl.dataset.zoneIndex, 10) : idx;
            var slot = slots[zi];
            if (!slot) return;
            pzEl.classList.toggle('pz-admin', !!slot.is_admin_content);
            pzEl.classList.toggle('pz-editable-empty', !!slot.is_editable_empty);
            var html = '';
            if (multiZone) {
                html += '<span class="pz-num">' + (zi + 1) + '</span>';
            }
            if (slot.thumb) {
                if (slot.is_admin_content) {
                    html += '<span class="pz-admin-badge">Admin</span>';
                }
                html += '<img src="' + escHtml(slot.thumb) + '" alt="">';
            } else if (slot.content_type === 'url' || slot.content_type === 'video') {
                if (slot.is_admin_content) {
                    html += '<span class="pz-admin-badge">Admin</span>';
                }
                html += '<div class="pz-empty">' + (slot.content_type === 'url' ? '🌐' : '▶') + '</div>';
            } else if (slot.is_locked) {
                html += '<div class="pz-empty" style="font-size:10px;font-weight:600;">Admin</div>';
            } else {
                html += '<div class="pz-empty">' + (slot.is_editable_empty ? '' : '—') + '</div>';
            }
            if (slot.is_editable_empty) {
                html += '<button type="button" class="pz-editable-hint" ' +
                    'onclick="focusPlaylistZone(' + parseInt(displayId, 10) + ', ' + zi + ')" ' +
                    'title="Bereich ' + (zi + 1) + ' in der Playlist bestücken">+ Bestückbar</button>';
            }
            pzEl.innerHTML = html;
        });
    }

    // Recompute the "N Seiten · ~Xs/Seite" line after a duration or spread_mode change, no reload needed
    function updatePerUnitInfo(cell, duration) {
        var row = cell ? (cell.closest('tr') || cell) : null;
        if (!row) return;
        var info = row.querySelector('.per-unit-info');
        if (!info) return;
        var count = parseInt(info.dataset.count, 10);
        if (!count) return;
        var spreadSel = row.querySelector('.spread-select, .zone-spread-select');
        if (spreadSel && spreadSel.value === 'first_page') {
            info.textContent = '1 von ' + count + ' ' + info.dataset.plural + ' · ' + duration + 's';
            return;
        }
        info.textContent = count + ' ' + info.dataset.plural + ' · ~' + Math.floor(duration / count) + 's/' + info.dataset.singular;
    }

    // Spread mode auto-save (display playlists)
    document.addEventListener('change', function(e) {
        if (!e.target.classList.contains('spread-select')) return;
        var displayId = e.target.dataset.display;
        var itemId    = e.target.dataset.item;
        var cell      = e.target.closest('.dur-cell');
        var durInput  = cell ? cell.querySelector('.dur-input') : null;
        if (cell && durInput) updatePerUnitInfo(cell, parseInt(durInput.value, 10) || 1);
        fetch('/admin/display/' + displayId + '/playlist/item/' + itemId + '/spread', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'spread_mode=' + encodeURIComponent(e.target.value) + '&user_id=' + TARGET_USER_ID
        });
    });

    // Spread mode auto-save (zone playlists)
    document.addEventListener('change', function(e) {
        if (!e.target.classList.contains('zone-spread-select')) return;
        var zoneId   = e.target.dataset.zone;
        var itemId   = e.target.dataset.item;
        var cell     = e.target.closest('.dur-cell');
        var durInput = cell ? cell.querySelector('.dur-input') : null;
        if (cell && durInput) updatePerUnitInfo(cell, parseInt(durInput.value, 10) || 1);
        fetch('/admin/zone/' + zoneId + '/playlist/item/' + itemId + '/spread', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'spread_mode=' + encodeURIComponent(e.target.value) + '&user_id=' + TARGET_USER_ID
        });
    });

    // Remove item
    document.addEventListener('click', function(e) {
        if (!e.target.classList.contains('remove-item')) return;
        var displayId = e.target.dataset.display;
        var itemId    = e.target.dataset.item;
        fetch('/admin/display/' + displayId + '/playlist/item/' + itemId + '/remove', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'user_id=' + TARGET_USER_ID
        }).then(function(r) { return r.json(); }).then(function(data) {
            if (!data.ok) return;
            var tr = e.target.closest('tr');
            var tbody = tr.closest('tbody');
            tr.remove();
            // Hide table and show empty message if no rows left
            if (tbody.querySelectorAll('tr').length === 0) {
                tbody.closest('table').style.display = 'none';
                var empty = document.querySelector('.playlist-empty-' + displayId);
                if (empty) empty.style.display = '';
            }
            updatePlaylistSummary(tbody);
            if (data.preview_slots) updateDisplayPreview(data.display_id || displayId, data.preview_slots);
        });
    });

    // SortableJS init
    document.querySelectorAll('.playlist-sortable').forEach(function(tbody) {
        Sortable.create(tbody, {
            handle: '.drag-handle',
            animation: 150,
            onEnd: function() {
                var displayId = tbody.dataset.display;
                var ids = Array.from(tbody.querySelectorAll('tr')).map(function(r) { return parseInt(r.dataset.id); });
                fetch('/admin/display/' + displayId + '/playlist/reorder', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'},
                    body: JSON.stringify({order: ids, user_id: TARGET_USER_ID})
                }).then(function(r) { return r.json(); }).then(function(data) {
                    if (data && data.ok && data.preview_slots) {
                        updateDisplayPreview(data.display_id || displayId, data.preview_slots);
                    }
                });
            }
        });
    });

    // Add item via AJAX
    document.querySelectorAll('.playlist-add-form').forEach(function(form) {
        form.addEventListener('submit', function(e) {
            e.preventDefault();
            var displayId = form.dataset.display;
            var data = new FormData(form);
            data.append('user_id', TARGET_USER_ID);
            fetch('/admin/display/' + displayId + '/playlist/add', {
                method: 'POST',
                headers: {'X-Requested-With': 'XMLHttpRequest'},
                body: new URLSearchParams(data)
            }).then(function(r) { return r.json(); }).then(function(item) {
                if (!item.ok) return;
                var tbody = document.querySelector('.playlist-sortable[data-display="' + displayId + '"]');
                tbody.appendChild(buildPlaylistRow('display', displayId, item));
                tbody.closest('table').style.display = '';
                var empty = document.querySelector('.playlist-empty-' + displayId);
                if (empty) empty.style.display = 'none';
                updatePlaylistSummary(tbody);
                if (item.preview_slots) updateDisplayPreview(item.display_id || displayId, item.preview_slots);
                form.reset();
                // Re-init Sortable on the tbody (already init'd, new row is auto-included)
            });
        });
    });

    // Playlist Content Picker Modal
    var _pickerState = { mode: null, ownerId: null, label: '', typeFilter: '' };

    function _getPickerTargetTbody() {
        if (_pickerState.mode === 'zone') {
            return document.querySelector('.zone-playlist-sortable[data-zone="' + _pickerState.ownerId + '"]');
        }
        return document.querySelector('.playlist-sortable[data-display="' + _pickerState.ownerId + '"]');
    }

    function _getPickerExistingMediaIds() {
        var ids = {};
        var tbody = _getPickerTargetTbody();
        if (!tbody) return ids;
        tbody.querySelectorAll('tr[data-media-id]').forEach(function(tr) {
            ids[tr.dataset.mediaId] = true;
        });
        return ids;
    }

    function openPlaylistPicker(mode, ownerId, label, defaultDuration) {
        _pickerState.mode = mode;
        _pickerState.ownerId = ownerId;
        _pickerState.label = label || 'Playlist';
        _pickerState.typeFilter = '';

        var modal = document.getElementById('playlist-picker-modal');
        var titleEl = document.getElementById('picker-modal-title');
        var searchEl = document.getElementById('picker-search-input');
        var durEl = document.getElementById('picker-duration-input');
        if (!modal) return;

        if (titleEl) titleEl.textContent = 'Inhalt zur Playlist für ' + _pickerState.label + ' hinzufügen';
        if (searchEl) searchEl.value = '';
        if (durEl) durEl.value = Math.max(1, parseInt(defaultDuration, 10) || 10);

        document.querySelectorAll('#picker-filter-chips .picker-chip').forEach(function(c) {
            c.classList.toggle('active', c.dataset.type === '');
        });

        renderPlaylistPickerList();
        modal.classList.add('is-open');
        if (searchEl) setTimeout(function() { searchEl.focus(); }, 40);
    }

    function closePlaylistPicker() {
        var modal = document.getElementById('playlist-picker-modal');
        if (modal) modal.classList.remove('is-open');
    }

    function setPickerTypeFilter(type, btn) {
        _pickerState.typeFilter = type || '';
        document.querySelectorAll('#picker-filter-chips .picker-chip').forEach(function(c) {
            c.classList.toggle('active', c === btn);
        });
        renderPlaylistPickerList();
    }

    function renderPlaylistPickerList() {
        var listEl = document.getElementById('picker-list');
        if (!listEl) return;
        var q = (document.getElementById('picker-search-input').value || '').trim().toLowerCase();
        var typeFilter = _pickerState.typeFilter;
        var existing = _getPickerExistingMediaIds();

        var filtered = (PICKER_MEDIA || []).filter(function(item) {
            if (typeFilter && item.content_type !== typeFilter) return false;
            if (q && (item.name || '').toLowerCase().indexOf(q) === -1) return false;
            return true;
        });

        var totalCount = (PICKER_MEDIA || []).length;
        var countEl = document.getElementById('picker-list-count');
        if (countEl) {
            if (filtered.length === totalCount) {
                countEl.textContent = totalCount === 1 ? '1 Inhalt' : (totalCount + ' Inhalte');
            } else {
                countEl.textContent = filtered.length + ' von ' + totalCount + ' Inhalten';
            }
        }

        if (filtered.length === 0) {
            listEl.innerHTML = '<div class="picker-empty">Keine passenden Inhalte gefunden.</div>';
            return;
        }

        listEl.innerHTML = filtered.map(function(item) {
            var typeLabel = TYPE_LABELS[item.content_type] || item.content_type;
            var thumbHtml = item.thumb
                ? '<img src="' + escHtml(item.thumb) + '" alt="" loading="lazy">'
                : (item.content_type === 'video' ? '🎬' : (item.content_type === 'url' ? '🌐' : '📄'));
            var extraInfo = '';
            if (item.content_type === 'pdf' && item.page_count > 1) {
                extraInfo = '<span>' + item.page_count + ' Seiten</span>';
            } else if (item.content_type === 'gallery' && item.image_count > 0) {
                extraInfo = '<span>' + item.image_count + ' Bilder</span>';
            }
            var sharedTag = item.shared
                ? '<span class="badge" style="background:#0d9488;font-size:10px;">Alle</span>'
                : '';
            var inListTag = existing[String(item.id)]
                ? '<span class="picker-in-list-tag">✓ In dieser Playlist</span>'
                : '';
            return '<div class="picker-item" data-picker-media="' + item.id + '">' +
                '<div class="picker-item-thumb">' + thumbHtml + '</div>' +
                '<div class="picker-item-meta">' +
                    '<div class="picker-item-name" title="' + escHtml(item.name) + '">' + escHtml(item.name) + '</div>' +
                    '<div class="picker-item-sub">' +
                        '<span class="badge badge-' + item.content_type + '" style="font-size:10px;">' + escHtml(typeLabel) + '</span>' +
                        sharedTag +
                        extraInfo +
                        inListTag +
                    '</div>' +
                '</div>' +
                '<button type="button" class="picker-add-btn" onclick="addMediaFromPicker(' + item.id + ', this)">+ zur Playlist hinzufügen</button>' +
            '</div>';
        }).join('');
    }

    function addMediaFromPicker(mediaId, btn) {
        if (!_pickerState.mode || !_pickerState.ownerId) return;
        var durEl = document.getElementById('picker-duration-input');
        var duration = Math.max(1, parseInt(durEl ? durEl.value : 10, 10) || 10);
        var url = _pickerState.mode === 'zone'
            ? ('/admin/zone/' + _pickerState.ownerId + '/playlist/add')
            : ('/admin/display/' + _pickerState.ownerId + '/playlist/add');

        if (btn) {
            btn.disabled = true;
            btn.textContent = '…';
        }
        var body = new URLSearchParams();
        body.append('media_id', String(mediaId));
        body.append('duration', String(duration));
        body.append('user_id', String(TARGET_USER_ID));

        fetch(url, {
            method: 'POST',
            headers: {'X-Requested-With': 'XMLHttpRequest'},
            body: body
        }).then(function(r) { return r.json(); }).then(function(item) {
            if (!item || !item.ok) {
                if (btn) { btn.disabled = false; btn.textContent = '+ zur Playlist hinzufügen'; }
                return;
            }
            var tbody = _getPickerTargetTbody();
            if (tbody) {
                tbody.appendChild(buildPlaylistRow(_pickerState.mode, _pickerState.ownerId, item));
                tbody.closest('table').style.display = '';
                var emptySel = _pickerState.mode === 'zone'
                    ? ('.zone-playlist-empty-' + _pickerState.ownerId)
                    : ('.playlist-empty-' + _pickerState.ownerId);
                var empty = document.querySelector(emptySel);
                if (empty) empty.style.display = 'none';
                updatePlaylistSummary(tbody);
            }
            if (item.preview_slots) updateDisplayPreview(item.display_id || _pickerState.ownerId, item.preview_slots);
            if (btn) {
                btn.classList.add('is-added');
                btn.textContent = '✓ Hinzugefügt';
                setTimeout(function() {
                    renderPlaylistPickerList();
                }, 550);
            }
        }).catch(function() {
            if (btn) { btn.disabled = false; btn.textContent = '+ zur Playlist hinzufügen'; }
        });
    }

    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape') {
            var pm = document.getElementById('playlist-picker-modal');
            if (pm && pm.classList.contains('is-open')) closePlaylistPicker();
        }
    });

    function buildPlaylistRow(mode, ownerId, item) {
        var isZone = mode === 'zone';
        var ownerAttr = isZone ? ('data-zone="' + ownerId + '"') : ('data-display="' + ownerId + '"');
        var durCls = isZone ? 'dur-input zone-dur-input' : 'dur-input';
        var spreadCls = isZone ? 'zone-spread-select' : 'spread-select';
        var rmCls = isZone ? 'zone-remove-item' : 'remove-item';
        var typeLabel = TYPE_LABELS[item.content_type] || item.content_type;

        var spreadHtml = '';
        var unitInfoHtml = '';
        if (item.content_type === 'pdf' && item.page_count > 1) {
            spreadHtml =
                '<select class="' + spreadCls + '" ' + ownerAttr + ' data-item="' + item.id + '" title="PDF-Seitenansicht">' +
                    '<option value="none" selected>Einzelseiten</option>' +
                    '<option value="first_page">Nur 1. Seite</option>' +
                    '<option value="paired">Doppelseiten (1+2, 3+4…)</option>' +
                    '<option value="book">Buchansicht (1, 2+3…)</option>' +
                '</select>';
            unitInfoHtml = '<span class="pl-item-sub per-unit-info" data-count="' + item.page_count + '" data-plural="Seiten" data-singular="Seite">' +
                item.page_count + ' Seiten · ~' + Math.floor(item.duration / item.page_count) + 's/Seite</span>';
        } else if (item.content_type === 'gallery' && item.image_count > 0) {
            unitInfoHtml = '<span class="pl-item-sub per-unit-info" data-count="' + item.image_count + '" data-plural="Bilder" data-singular="Bild">' +
                item.image_count + ' Bilder · ~' + Math.floor(item.duration / item.image_count) + 's/Bild</span>';
        }

        var thumbInner = item.thumb
            ? '<img src="' + escHtml(item.thumb) + '" alt="" loading="lazy">'
            : (item.content_type === 'video' ? '🎬' : (item.content_type === 'url' ? '🌐' : '📄'));
        var thumbBtn = item.media_id
            ? '<button type="button" class="pl-thumb" onclick="openMediaPreview(' + item.media_id + ')" title="Vorschau anzeigen">' + thumbInner + '</button>'
            : '<span class="pl-thumb">' + thumbInner + '</span>';

        var previewBtn = item.media_id
            ? '<button type="button" class="pl-icon-btn is-preview" onclick="openMediaPreview(' + item.media_id + ')" title="Vorschau anzeigen">👁</button> '
            : '';

        var tr = document.createElement('tr');
        tr.dataset.id = item.id;
        if (item.media_id) tr.dataset.mediaId = item.media_id;
        tr.innerHTML =
            '<td class="drag-handle" title="Ziehen zum Sortieren">☰</td>' +
            '<td class="pl-name-cell" title="' + escHtml(item.original_name) + '">' +
                '<div class="pl-item-main">' +
                    thumbBtn +
                    '<div class="pl-item-info">' +
                        '<div class="pl-item-title-row">' +
                            '<span class="badge badge-' + item.content_type + '" style="font-size:10px;">' + escHtml(typeLabel) + '</span>' +
                            '<span class="pl-name-text">' + escHtml(item.original_name) + '</span>' +
                        '</div>' +
                        unitInfoHtml +
                    '</div>' +
                '</div>' +
            '</td>' +
            '<td class="dur-cell">' +
                '<div class="dur-row">' +
                    spreadHtml +
                    '<span class="dur-input-group" title="Anzeigedauer in Sekunden">' +
                        '<input type="number" class="' + durCls + '" ' + ownerAttr + ' data-item="' + item.id + '" value="' + item.duration + '" min="1" aria-label="Anzeigedauer in Sekunden">' +
                        '<span class="dur-unit">s</span>' +
                    '</span>' +
                '</div>' +
            '</td>' +
            '<td class="pl-actions-cell">' +
                previewBtn +
                '<button type="button" class="pl-icon-btn is-remove ' + rmCls + '" ' + ownerAttr + ' data-item="' + item.id + '" title="Aus Playlist entfernen">✕</button>' +
            '</td>';
        return tr;
    }

    function escHtml(s) {
        return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }

    // Gallery editor toggle
    function toggleGalleryEditor(id) {
        var row = document.getElementById('gallery-edit-' + id);
        row.style.display = row.style.display === 'table-row' ? 'none' : 'table-row';
    }

    // Gallery image remove
    document.addEventListener('click', function(e) {
        if (!e.target.classList.contains('gallery-remove-img')) return;
        var galleryId = e.target.dataset.gallery;
        var imageId   = e.target.dataset.image;
        fetch('/admin/gallery/' + galleryId + '/image/' + imageId + '/remove', {
            method: 'POST', headers: {'X-Requested-With': 'XMLHttpRequest'}
        }).then(function(r) { return r.json(); }).then(function(data) {
            if (!data.ok) return;
            var tr = e.target.closest('tr');
            var tbody = tr.closest('tbody');
            tr.remove();
            if (tbody.querySelectorAll('tr').length === 0) {
                tbody.closest('table').style.display = 'none';
                var empty = document.querySelector('.gallery-empty-' + galleryId);
                if (empty) empty.style.display = '';
            }
            updateGalleryCount(galleryId, tbody.querySelectorAll('tr').length);
        });
    });

    // Gallery SortableJS init
    document.querySelectorAll('.gallery-sortable').forEach(function(tbody) {
        Sortable.create(tbody, {
            handle: '.gallery-drag-handle',
            animation: 150,
            onEnd: function() {
                var galleryId = tbody.dataset.gallery;
                var ids = Array.from(tbody.querySelectorAll('tr')).map(function(r) { return parseInt(r.dataset.id); });
                fetch('/admin/gallery/' + galleryId + '/image/reorder', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'},
                    body: JSON.stringify({order: ids})
                });
            }
        });
    });

    // Gallery batch upload
    document.querySelectorAll('.gallery-upload-form').forEach(function(form) {
        form.addEventListener('submit', function(e) {
            e.preventDefault();
            var galleryId = form.dataset.gallery;
            var btn = form.querySelector('button[type="submit"]');
            var status = document.getElementById('gallery-upload-status-' + galleryId);

            btn.disabled = true;
            status.style.color = '#888';
            status.textContent = 'Wird hochgeladen…';

            var formData = new FormData(form);
            fetch('/admin/gallery/' + galleryId + '/upload', {
                method: 'POST',
                headers: {'X-Requested-With': 'XMLHttpRequest'},
                body: formData
            }).then(function(r) { return r.json(); }).then(function(data) {
                btn.disabled = false;
                if (!data.ok) {
                    status.style.color = '#dc3545';
                    status.textContent = 'Fehler beim Hochladen.';
                    return;
                }
                var tbody = document.querySelector('.gallery-sortable[data-gallery="' + galleryId + '"]');
                data.images.forEach(function(img) { tbody.appendChild(buildGalleryImageRow(galleryId, img)); });
                tbody.closest('table').style.display = '';
                var empty = document.querySelector('.gallery-empty-' + galleryId);
                if (empty) empty.style.display = 'none';
                updateGalleryCount(galleryId, tbody.querySelectorAll('tr').length);
                form.reset();
                status.style.color = '#28a745';
                status.textContent = '✓ ' + data.images.length + ' Bild' + (data.images.length !== 1 ? 'er' : '') + ' hochgeladen.';
                setTimeout(function() { status.textContent = ''; }, 4000);
            }).catch(function() {
                btn.disabled = false;
                status.style.color = '#dc3545';
                status.textContent = 'Fehler beim Hochladen.';
            });
        });
    });

    function buildGalleryImageRow(galleryId, img) {
        var tr = document.createElement('tr');
        tr.dataset.id = img.id;
        tr.innerHTML =
            '<td class="gallery-drag-handle">☰</td>' +
            '<td><img src="/uploads/' + escHtml(img.filename) + '" class="gallery-thumb" alt=""> ' + escHtml(img.original_name) + '</td>' +
            '<td><button class="btn btn-sm btn-danger gallery-remove-img" data-gallery="' + galleryId + '" data-image="' + img.id + '">✕</button></td>';
        return tr;
    }

    function updateGalleryCount(galleryId, count) {
        // Update the "Bilder (N)" button label in the media library row
        document.querySelectorAll('[onclick="toggleGalleryEditor(' + galleryId + ')"]').forEach(function(btn) {
            btn.textContent = 'Bilder (' + count + ')';
        });
    }

    // === Zone playlist ===

    // Duration auto-save for zone items
    document.addEventListener('change', function(e) {
        if (!e.target.classList.contains('zone-dur-input')) return;
        var zoneId = e.target.dataset.zone;
        var itemId = e.target.dataset.item;
        var duration = parseInt(e.target.value);
        if (!duration || duration < 1) return;
        fetch('/admin/zone/' + zoneId + '/playlist/item/' + itemId + '/duration', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'duration=' + duration + '&user_id=' + TARGET_USER_ID
        }).then(function(r) { return r.json(); }).then(function(data) {
            var cell = e.target.closest('.dur-cell');
            var saved = cell.querySelector('.dur-saved');
            if (!saved) {
                saved = document.createElement('span');
                saved.className = 'dur-saved';
                saved.style.cssText = 'font-size:11px;display:block;transition:opacity 0.5s;';
                cell.appendChild(saved);
            }
            var durTarget = e.target.closest('.dur-input-group') || e.target;
            durTarget.style.borderColor = data.ok ? '#28a745' : '#dc3545';
            saved.style.opacity = '1';
            saved.style.color = data.ok ? '#28a745' : '#dc3545';
            saved.textContent = data.ok ? 'gespeichert' : 'Fehler';
            clearTimeout(saved._t);
            saved._t = setTimeout(function() {
                durTarget.style.borderColor = '';
                saved.style.opacity = '0';
            }, 1500);
            if (data.ok) {
                updatePerUnitInfo(cell, duration);
                updatePlaylistSummary(e.target.closest('tbody'));
            }
        });
    });

    // Remove zone item
    document.addEventListener('click', function(e) {
        if (!e.target.classList.contains('zone-remove-item')) return;
        var zoneId = e.target.dataset.zone;
        var itemId = e.target.dataset.item;
        fetch('/admin/zone/' + zoneId + '/playlist/item/' + itemId + '/remove', {
            method: 'POST',
            headers: {'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest'},
            body: 'user_id=' + TARGET_USER_ID
        }).then(function(r) { return r.json(); }).then(function(data) {
            if (!data.ok) return;
            var tr = e.target.closest('tr');
            var tbody = tr.closest('tbody');
            tr.remove();
            if (tbody.querySelectorAll('tr').length === 0) {
                tbody.closest('table').style.display = 'none';
                var empty = document.querySelector('.zone-playlist-empty-' + zoneId);
                if (empty) empty.style.display = '';
            }
            updatePlaylistSummary(tbody);
            if (data.preview_slots) updateDisplayPreview(data.display_id, data.preview_slots);
        });
    });

    // Zone SortableJS init
    document.querySelectorAll('.zone-playlist-sortable').forEach(function(tbody) {
        Sortable.create(tbody, {
            handle: '.drag-handle',
            animation: 150,
            onEnd: function() {
                var zoneId = tbody.dataset.zone;
                var ids = Array.from(tbody.querySelectorAll('tr')).map(function(r) { return parseInt(r.dataset.id); });
                fetch('/admin/zone/' + zoneId + '/playlist/reorder', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'},
                    body: JSON.stringify({order: ids, user_id: TARGET_USER_ID})
                }).then(function(r) { return r.json(); }).then(function(data) {
                    if (data && data.ok && data.preview_slots) {
                        updateDisplayPreview(data.display_id, data.preview_slots);
                    }
                });
            }
        });
    });

    // Add item to zone playlist via AJAX
    document.querySelectorAll('.zone-playlist-add-form').forEach(function(form) {
        form.addEventListener('submit', function(e) {
            e.preventDefault();
            var zoneId = form.dataset.zone;
            var data = new FormData(form);
            data.append('user_id', TARGET_USER_ID);
            fetch('/admin/zone/' + zoneId + '/playlist/add', {
                method: 'POST',
                headers: {'X-Requested-With': 'XMLHttpRequest'},
                body: new URLSearchParams(data)
            }).then(function(r) { return r.json(); }).then(function(item) {
                if (!item.ok) return;
                var tbody = document.querySelector('.zone-playlist-sortable[data-zone="' + zoneId + '"]');
                tbody.appendChild(buildPlaylistRow('zone', zoneId, item));
                tbody.closest('table').style.display = '';
                var empty = document.querySelector('.zone-playlist-empty-' + zoneId);
                if (empty) empty.style.display = 'none';
                updatePlaylistSummary(tbody);
                if (item.preview_slots) updateDisplayPreview(item.display_id, item.preview_slots);
                form.reset();
            });
        });
    });

// ---
(function() {
    var timer = null;

    function pollRenderJobs() {
        fetch(window.INFOBOARD_ADMIN.urls.renderJobs)
            .then(function(r) { return r.json(); })
            .then(function(jobs) {
                var anyActive = false;
                Object.keys(jobs).forEach(function(mediaId) {
                    var job = jobs[mediaId];
                    var el = document.querySelector('.render-status[data-media-id="' + mediaId + '"]');
                    if (!el) return;
                    if (job.status === 'rendering') {
                        anyActive = true;
                        el.style.display = 'inline';
                        el.textContent = '⏳ wird gerendert (Display ' + job.done + '/' + job.total + ')…';
                    } else {
                        el.style.display = 'none';
                    }
                });
                if (anyActive) {
                    timer = setTimeout(pollRenderJobs, 2000);
                } else if (timer !== null) {
                    // Was active before, now done — reload to show updated page counts etc.
                    window.location.reload();
                }
            })
            .catch(function() { /* ignore network errors */ });
    }

    // Start polling only if there are any PDF render-status elements on this page
    if (document.querySelector('.render-status')) {
        pollRenderJobs();
    }
})();

// ---
(function() {
    window.confirmPowerToggle = function(form) {
        var actionInput = form.querySelector('[data-power-toggle-action]');
        var action = actionInput ? actionInput.value : '';
        var name = form.dataset.displayName || 'Display';
        if (action === 'off') {
            return confirm('Display „' + name + '“ wirklich ausschalten (Standby)?');
        }
        if (action === 'on') {
            return confirm('Display „' + name + '“ wirklich einschalten?');
        }
        return false;
    };

    function applyPowerStatuses(data) {
        Object.keys(data).forEach(function(did) {
            var info = data[did];
            var bar = document.querySelector('[data-power-display="' + did + '"]');
            if (!bar) return;
            var state = info.state || 'unknown';
            var icon = bar.querySelector('[data-power-icon]');
            var label = bar.querySelector('[data-power-label]');
            var badge = bar.querySelector('.power-state-badge');
            var eventsEl = bar.querySelector('[data-power-events]');
            var toggleForm = bar.querySelector('[data-power-toggle-form]');
            if (icon) {
                icon.textContent = (state === 'standby')
                    ? '⏻'
                    : ((state === 'transition_on' || state === 'transition_off') ? '⏳' : '🖥');
            }
            if (label) label.textContent = info.label || 'Bildschirmstatus unbekannt';
            if (badge) {
                badge.className = 'power-state-badge state-' + state;
                badge.title = info.detail || info.cec_device || '';
            }
            var tvLed = document.querySelector('[data-tv-led="' + did + '"]');
            if (tvLed && tvLed.getAttribute('data-tv-led-source') === 'power') {
                tvLed.className = 'display-tv-led state-' + state;
                tvLed.title = info.label || 'Bildschirmstatus unbekannt';
            }
            if (toggleForm) {
                var actionInput = toggleForm.querySelector('[data-power-toggle-action]');
                var toggleBtn = toggleForm.querySelector('[data-power-toggle-btn]');
                if (state === 'on') {
                    toggleForm.style.display = '';
                    if (actionInput) actionInput.value = 'off';
                    if (toggleBtn) {
                        toggleBtn.className = 'power-toggle-btn is-power-off';
                        toggleBtn.textContent = '⏻ Ausschalten';
                        toggleBtn.title = 'Display über HDMI-CEC in Standby schalten';
                    }
                } else if (state === 'standby') {
                    toggleForm.style.display = '';
                    if (actionInput) actionInput.value = 'on';
                    if (toggleBtn) {
                        toggleBtn.className = 'power-toggle-btn is-power-on';
                        toggleBtn.textContent = '⏻ Einschalten';
                        toggleBtn.title = 'Display über HDMI-CEC einschalten';
                    }
                } else {
                    toggleForm.style.display = 'none';
                    if (actionInput) actionInput.value = '';
                }
            }
            if (eventsEl) {
                var htmlParts = [];
                if (info.paused && info.paused_until_formatted) {
                    var pauseText = info.paused_from_formatted
                        ? '⏸ Pausiert: ' + escHtml(info.paused_from_formatted) + ' – ' + escHtml(info.paused_until_formatted)
                        : '⏸ Pausiert bis einschl. ' + escHtml(info.paused_until_formatted);
                    htmlParts.push('<span class="power-pause-badge">' + pauseText + '</span>');
                } else if (info.pause_scheduled && info.paused_from_formatted && info.paused_until_formatted) {
                    htmlParts.push('<span class="power-pause-badge">⏸ Pause geplant: ' + escHtml(info.paused_from_formatted) + ' – ' + escHtml(info.paused_until_formatted) + '</span>');
                }
                var events = info.events || [];
                if (events.length > 0) {
                    events.forEach(function(ev) {
                        htmlParts.push('<span class="power-sched-item">' + escHtml(ev.prefix) + ' <strong>' + escHtml(ev.formatted) + '</strong></span>');
                    });
                } else {
                    htmlParts.push('<span class="power-sched-item">Keine Schaltzeiten geplant</span>');
                }
                eventsEl.innerHTML = htmlParts.join('');
            }
        });
    }

    window.refreshPowerStatuses = function(forceRefresh) {
        var url = window.INFOBOARD_ADMIN.urls.powerStatus + (forceRefresh ? '?refresh=1' : '');
        fetch(url)
            .then(function(r) { return r.json(); })
            .then(applyPowerStatuses)
            .catch(function() { /* ignore transient network errors */ });
    };

    if (document.querySelector('[data-power-display]')) {
        // Initial quick poll & periodic refresh every 30s
        setTimeout(function() { window.refreshPowerStatuses(false); }, 1500);
        setInterval(function() { window.refreshPowerStatuses(false); }, 30000);
    }

    function applyHeartbeats(data) {
        if (!data) return;
        Object.keys(data).forEach(function(did) {
            var hb = data[did];
            var badge = document.querySelector('[data-heartbeat-display="' + did + '"]');
            if (!badge || !hb) return;
            var state = hb.state || 'never';
            badge.className = 'heartbeat-badge state-' + state;
            badge.title = hb.detail || '';
            var dot = badge.querySelector('[data-heartbeat-dot]');
            if (dot) dot.className = 'heartbeat-dot state-' + state;
            var label = badge.querySelector('[data-heartbeat-label]');
            if (label) label.textContent = hb.label || 'Client nicht verbunden';
            var tvLed = document.querySelector('[data-tv-led="' + did + '"]');
            if (tvLed && tvLed.getAttribute('data-tv-led-source') !== 'power') {
                tvLed.className = 'display-tv-led state-' + state;
                tvLed.title = hb.label || '';
            }
        });
    }

    function refreshHeartbeats() {
        fetch(window.INFOBOARD_ADMIN.urls.heartbeat)
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(applyHeartbeats)
            .catch(function() { /* ignore transient network errors */ });
    }

    if (document.querySelector('[data-heartbeat-display]')) {
        setInterval(refreshHeartbeats, 15000);
    }

    if (window.INFOBOARD_ADMIN.isAdmin) {
    // --- Activity Logs Tab Controller (Admin only) ---
    var logsCurrentPage = 1;
    var logsTotalPages = 1;
    var logsSearchTimer = null;

    function escLogHtml(str) {
        return String(str || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function formatLogDateDe(iso) {
        if (!iso || iso.length < 19) return iso || '';
        return iso.slice(8, 10) + '.' + iso.slice(5, 7) + '.' + iso.slice(0, 4) + ' ' + iso.slice(11, 19);
    }

    function formatLogDayLabel(dateIso) {
        if (!dateIso || dateIso.length < 10) return dateIso || '';
        var ymd = dateIso.slice(0, 10);
        var parts = ymd.split('-');
        var de = parts.length === 3 ? (parts[2] + '.' + parts[1] + '.' + parts[0]) : ymd;
        var now = new Date();
        var pad = function(n) { return n < 10 ? '0' + n : String(n); };
        var todayYmd = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
        var yest = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
        var yestYmd = yest.getFullYear() + '-' + pad(yest.getMonth() + 1) + '-' + pad(yest.getDate());
        if (ymd === todayYmd) return 'Heute · ' + de;
        if (ymd === yestYmd) return 'Gestern · ' + de;
        return de;
    }

    window.toggleMediaSettingsDrawer = function() {
        var drawer = document.getElementById('media-settings-drawer');
        var btn = document.getElementById('media-settings-toggle');
        if (!drawer || !btn) return;
        var isOpen = drawer.style.display !== 'none';
        drawer.style.display = isOpen ? 'none' : '';
        btn.classList.toggle('is-open', !isOpen);
        btn.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
        btn.textContent = isOpen ? '⚙ Einstellungen ▾' : '⚙ Einstellungen ▴';
    };

    window.toggleLogsSettingsDrawer = function() {
        var drawer = document.getElementById('logs-settings-drawer');
        var btn = document.getElementById('logs-settings-toggle');
        if (!drawer || !btn) return;
        var isOpen = drawer.style.display !== 'none';
        drawer.style.display = isOpen ? 'none' : '';
        btn.classList.toggle('is-open', !isOpen);
        btn.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
        btn.textContent = isOpen ? '⚙ Einstellungen ▾' : '⚙ Einstellungen ▴';
    };

    function renderLogsStatus(status) {
        if (!status) return;
        var count = status.buffered_count || 0;
        var flushPart = status.last_flush_at
            ? ' · Letzter SD-Schreibvorgang: <strong>' + escLogHtml(status.last_flush_at) + '</strong>'
            : ' · Noch kein Schreibvorgang seit Serverstart';
        var el = document.getElementById('logs-buffer-status');
        if (el) {
            el.innerHTML = 'RAM-Puffer: <strong>' + count + '</strong> Einträge wartend'
                + flushPart
                + ' · Intervall: <strong>' + (status.flush_interval_sec || 60) + ' s</strong>';
        }
        var pill = document.getElementById('logs-ram-pill');
        var pillText = document.getElementById('logs-ram-pill-text');
        if (pill) {
            pill.classList.toggle('has-pending', count > 0);
            pill.title = (status.last_flush_at
                ? 'Letzter SD-Schreibvorgang: ' + status.last_flush_at
                : 'Noch kein Schreibvorgang seit Serverstart')
                + ' · Intervall: ' + (status.flush_interval_sec || 60) + ' s';
        }
        if (pillText) {
            pillText.textContent = count > 0
                ? ('RAM-Puffer: ' + count + ' wartend')
                : 'Alles gespeichert';
        }
        var flushBtn = document.getElementById('logs-flush-btn');
        if (flushBtn) {
            flushBtn.classList.toggle('is-highlight', count > 0);
        }
    }

    window.updateLogsResetButton = function() {
        var qEl = document.getElementById('logs-filter-q');
        var q = qEl ? qEl.value : '';
        var cat = (document.getElementById('logs-filter-category') || {}).value || '';
        var days = (document.getElementById('logs-filter-days') || {}).value || '';
        var lvl = (document.getElementById('logs-filter-level') || {}).value || '';
        var clearBtn = document.getElementById('logs-search-clear');
        if (clearBtn) clearBtn.classList.toggle('is-visible', q.length > 0);
        var btn = document.getElementById('logs-filter-reset-btn');
        if (btn) btn.disabled = !(q !== '' || cat || days || lvl);
    };

    window.onLogsSearchInput = function() {
        window.updateLogsResetButton();
        if (logsSearchTimer) clearTimeout(logsSearchTimer);
        logsSearchTimer = setTimeout(function() {
            window.loadAdminLogs(1);
        }, 300);
    };

    window.clearLogsSearch = function() {
        var qEl = document.getElementById('logs-filter-q');
        if (qEl) {
            qEl.value = '';
            qEl.focus();
        }
        if (logsSearchTimer) clearTimeout(logsSearchTimer);
        window.updateLogsResetButton();
        window.loadAdminLogs(1);
    };

    window.setLogLevelFilter = function(lvl) {
        var lvlEl = document.getElementById('logs-filter-level');
        if (lvlEl) lvlEl.value = lvl || '';
        document.querySelectorAll('.logs-level-chip').forEach(function(chip) {
            chip.classList.toggle('is-active', (chip.getAttribute('data-log-level') || '') === (lvl || ''));
        });
        window.updateLogsResetButton();
        window.loadAdminLogs(1);
    };

    window.filterLogsByCategory = function(cat) {
        var catEl = document.getElementById('logs-filter-category');
        if (!catEl) return;
        catEl.value = (catEl.value === cat) ? '' : cat;
        window.loadAdminLogs(1);
    };

    window.filterLogsByIp = function(ip) {
        var qEl = document.getElementById('logs-filter-q');
        if (!qEl || !ip) return;
        qEl.value = (qEl.value.trim() === ip) ? '' : ip;
        if (logsSearchTimer) clearTimeout(logsSearchTimer);
        window.loadAdminLogs(1);
    };

    window.resetLogFilters = function() {
        if (logsSearchTimer) clearTimeout(logsSearchTimer);
        var qEl = document.getElementById('logs-filter-q');
        var catEl = document.getElementById('logs-filter-category');
        var daysEl = document.getElementById('logs-filter-days');
        var lvlEl = document.getElementById('logs-filter-level');
        if (qEl) qEl.value = '';
        if (catEl) catEl.value = '';
        if (daysEl) daysEl.value = '';
        if (lvlEl) lvlEl.value = '';
        document.querySelectorAll('.logs-level-chip').forEach(function(chip) {
            chip.classList.toggle('is-active', (chip.getAttribute('data-log-level') || '') === '');
        });
        window.updateLogsResetButton();
        window.loadAdminLogs(1);
    };

    window.refreshAdminLogs = function() {
        window.loadAdminLogs(logsCurrentPage || 1);
    };

    window.loadAdminLogs = function(page) {
        logsCurrentPage = Math.max(1, page || 1);
        window.updateLogsResetButton();
        var q = (document.getElementById('logs-filter-q') || {}).value || '';
        var cat = (document.getElementById('logs-filter-category') || {}).value || '';
        var days = (document.getElementById('logs-filter-days') || {}).value || '';
        var lvl = (document.getElementById('logs-filter-level') || {}).value || '';
        var perPage = (document.getElementById('logs-per-page') || {}).value || '50';
        var hasFilters = !!(q.trim() || cat || days || lvl);
        var params = new URLSearchParams();
        params.set('page', String(logsCurrentPage));
        params.set('per_page', String(perPage));
        if (q.trim()) params.set('q', q.trim());
        if (cat) params.set('category', cat);
        if (days) params.set('days', days);
        if (lvl) params.set('level', lvl);

        fetch(window.INFOBOARD_ADMIN.urls.adminLogs + '?' + params.toString(), {
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (!data || !data.ok) return;
            renderLogsStatus(data.status);
            logsCurrentPage = data.page || 1;
            logsTotalPages = data.total_pages || 1;

            var tbody = document.getElementById('logs-table-body');
            if (!tbody) return;
            var cats = data.categories || {};
            if (!data.entries || !data.entries.length) {
                var emptyMsg = hasFilters
                    ? 'Keine Einträge für die gewählten Filter gefunden.'
                    : 'Keine Einträge im gewählten Zeitraum gefunden.';
                tbody.innerHTML = '<tr><td colspan="5" style="text-align:center; padding: 28px; color: #888;">' + emptyMsg + '</td></tr>';
            } else {
                var rowsHtml = [];
                var lastDay = '';
                data.entries.forEach(function(e) {
                    var dayKey = (e.created_at || '').slice(0, 10);
                    if (dayKey && dayKey !== lastDay) {
                        lastDay = dayKey;
                        rowsHtml.push('<tr class="log-day-sep"><td colspan="5">' + escLogHtml(formatLogDayLabel(e.created_at)) + '</td></tr>');
                    }
                    var catLabel = cats[e.category] || e.category || 'System';
                    var timeOnly = (e.created_at && e.created_at.length >= 19) ? e.created_at.slice(11, 19) : (e.created_at || '');
                    var fullDate = formatLogDateDe(e.created_at);
                    var ramTag = e.buffered ? '<span class="log-ram-badge" title="Noch im RAM-Puffer – wird beim nächsten Polling-Zyklus auf die SD-Karte geschrieben">RAM</span>' : '';
                    var lvlIcon = e.level === 'error'
                        ? '<span class="log-level-icon lvl-error" title="Fehler">✕</span>'
                        : (e.level === 'warning' ? '<span class="log-level-icon lvl-warning" title="Warnung">⚠</span>' : '');
                    var targetHtml = e.target ? '<span class="log-target-tag">' + escLogHtml(e.target) + '</span>' + (e.details ? ' – ' : '') : '';
                    var detailHtml = escLogHtml(e.details || e.action || '');
                    var lvlClass = e.level === 'error' ? 'log-level-error' : (e.level === 'warning' ? 'log-level-warning' : '');
                    var ipHtml = e.ip
                        ? '<button type="button" class="log-ip-link" onclick="filterLogsByIp(\'' + escLogHtml(e.ip).replace(/'/g, '&#39;') + '\')" title="Nach dieser IP filtern">' + escLogHtml(e.ip) + '</button>'
                        : '–';
                    rowsHtml.push('<tr class="' + lvlClass + '">'
                        + '<td class="log-time-cell" title="' + escLogHtml(fullDate) + '">' + escLogHtml(timeOnly) + ramTag + '</td>'
                        + '<td><button type="button" class="log-cat-pill cat-' + escLogHtml(e.category) + '" onclick="filterLogsByCategory(\'' + escLogHtml(e.category).replace(/'/g, '&#39;') + '\')" title="Nach Kategorie „' + escLogHtml(catLabel) + '“ filtern">' + escLogHtml(catLabel) + '</button></td>'
                        + '<td class="log-actor-cell" title="' + escLogHtml(e.actor) + '">' + escLogHtml(e.actor) + '</td>'
                        + '<td>' + lvlIcon + targetHtml + detailHtml + '</td>'
                        + '<td class="log-ip-cell">' + ipHtml + '</td>'
                        + '</tr>');
                });
                tbody.innerHTML = rowsHtml.join('');
            }

            var countEl = document.getElementById('logs-count-info');
            if (countEl) {
                var totalNum = data.total || 0;
                var suffix = hasFilters
                    ? ' (gefiltert)'
                    : (' · letzte ' + (data.status ? data.status.retention_days : 30) + ' Tage');
                countEl.textContent = totalNum + (totalNum === 1 ? ' Eintrag' : ' Einträge') + suffix;
            }
            var pageEl = document.getElementById('logs-page-info');
            if (pageEl) pageEl.textContent = 'Seite ' + logsCurrentPage + ' / ' + logsTotalPages;
            var prevBtn = document.getElementById('logs-prev-btn');
            var nextBtn = document.getElementById('logs-next-btn');
            if (prevBtn) prevBtn.disabled = logsCurrentPage <= 1;
            if (nextBtn) nextBtn.disabled = logsCurrentPage >= logsTotalPages;
        })
        .catch(function() { /* ignore transient errors */ });
    };

    window.stepLogsPage = function(delta) {
        var target = Math.max(1, Math.min(logsTotalPages, logsCurrentPage + delta));
        if (target !== logsCurrentPage) window.loadAdminLogs(target);
    };

    window.saveLogSettings = function(ev) {
        ev.preventDefault();
        var form = document.getElementById('logs-settings-form');
        var fb = document.getElementById('logs-settings-feedback');
        if (!form) return false;
        fetch(form.action, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            body: new FormData(form)
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (fb) {
                fb.style.color = data.ok ? '#16a34a' : '#dc2626';
                fb.textContent = data.ok ? '✓ Gespeichert' : (data.error || 'Fehler beim Speichern');
                setTimeout(function() { fb.textContent = ''; }, 3000);
            }
            if (data.ok) {
                renderLogsStatus(data.status);
                window.loadAdminLogs(1);
            }
        });
        return false;
    };

    window.flushLogsNow = function() {
        fetch(window.INFOBOARD_ADMIN.urls.flushLogs, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data && data.ok) {
                renderLogsStatus(data.status);
                window.loadAdminLogs(logsCurrentPage);
            }
        });
    };

    window.clearLogsNow = function() {
        if (!confirm('Wirklich alle gespeicherten und gepufferten Logs unwiderruflich löschen?')) return;
        fetch(window.INFOBOARD_ADMIN.urls.clearLogs, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data && data.ok) {
                renderLogsStatus(data.status);
                window.loadAdminLogs(1);
            }
        });
    };

    if (document.getElementById('tab-logs') && document.getElementById('tab-logs').style.display !== 'none') {
        window.loadAdminLogs(1);
    }
    }
})();

// ---
(function() {
    var modalEl = document.getElementById('media-preview-modal');
    var titleEl = document.getElementById('preview-modal-title');
    var bodyEl = document.getElementById('preview-modal-body');
    var footerEl = document.getElementById('preview-modal-footer');
    var pagerEl = document.getElementById('preview-modal-pager');
    var prevBtn = document.getElementById('preview-prev-btn');
    var nextBtn = document.getElementById('preview-next-btn');
    var pageInfoEl = document.getElementById('preview-page-info');
    var extraEl = document.getElementById('preview-modal-extra');

    var previewPages = [];
    var previewIndex = 0;
    var previewUnit = 'Seite';

    function renderPreviewPage() {
        if (!previewPages.length) return;
        bodyEl.innerHTML = '';
        var img = document.createElement('img');
        img.src = previewPages[previewIndex];
        img.alt = titleEl.textContent;
        bodyEl.appendChild(img);
        pageInfoEl.textContent = previewUnit + ' ' + (previewIndex + 1) + ' / ' + previewPages.length;
        prevBtn.disabled = previewIndex <= 0;
        nextBtn.disabled = previewIndex >= previewPages.length - 1;
    }

    window.stepPreviewPage = function(delta) {
        var next = previewIndex + delta;
        if (next < 0 || next >= previewPages.length) return;
        previewIndex = next;
        renderPreviewPage();
    };

    window.closeMediaPreview = function() {
        modalEl.classList.remove('open');
        bodyEl.innerHTML = '';
        footerEl.classList.remove('visible');
        previewPages = [];
        previewIndex = 0;
    };

    window.openMediaPreview = function(mediaId) {
        titleEl.textContent = 'Vorschau wird geladen…';
        bodyEl.innerHTML = '<div class="preview-modal-msg">Wird geladen…</div>';
        footerEl.classList.remove('visible');
        extraEl.innerHTML = '';
        previewPages = [];
        previewIndex = 0;
        modalEl.classList.add('open');

        fetch('/api/media/' + mediaId + '/preview')
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (!data.ok) {
                    titleEl.textContent = 'Fehler';
                    bodyEl.innerHTML = '<div class="preview-modal-msg">' + escHtml(data.error || 'Vorschau nicht verfügbar') + '</div>';
                    return;
                }
                titleEl.textContent = data.original_name || 'Vorschau';
                bodyEl.innerHTML = '';

                if (data.content_type === 'image') {
                    var img = document.createElement('img');
                    img.src = data.url;
                    img.alt = data.original_name;
                    bodyEl.appendChild(img);
                } else if (data.content_type === 'video') {
                    var vid = document.createElement('video');
                    vid.src = data.url;
                    vid.controls = true;
                    vid.autoplay = true;
                    vid.muted = true;
                    bodyEl.appendChild(vid);
                } else if (data.content_type === 'pdf' || data.content_type === 'gallery') {
                    previewPages = data.pages || [];
                    previewIndex = 0;
                    previewUnit = (data.content_type === 'pdf') ? 'Seite' : 'Bild';
                    if (previewPages.length > 0) {
                        renderPreviewPage();
                        if (previewPages.length > 1 || data.download_url) {
                            pagerEl.style.display = previewPages.length > 1 ? 'flex' : 'none';
                            if (data.download_url) {
                                extraEl.innerHTML = '<a href="' + escHtml(data.download_url) + '" target="_blank" class="btn btn-sm btn-info">Original-PDF öffnen</a>';
                            }
                            footerEl.classList.add('visible');
                        }
                    } else {
                        var msg = (data.content_type === 'pdf')
                            ? 'Noch keine gerenderten Seiten vorhanden (Rendering läuft ggf. noch).'
                            : 'Diese Galerie enthält noch keine Bilder.';
                        bodyEl.innerHTML = '<div class="preview-modal-msg">' + msg +
                            (data.download_url ? '<br><br><a href="' + escHtml(data.download_url) + '" target="_blank">Original-PDF öffnen</a>' : '') +
                            '</div>';
                    }
                } else if (data.content_type === 'youtube') {
                    var yt = document.createElement('iframe');
                    yt.src = data.embed_url;
                    yt.allow = 'autoplay; encrypted-media';
                    yt.allowFullscreen = true;
                    bodyEl.appendChild(yt);
                } else if (data.content_type === 'url') {
                    var fr = document.createElement('iframe');
                    fr.src = data.proxy_url;
                    bodyEl.appendChild(fr);
                    pagerEl.style.display = 'none';
                    extraEl.innerHTML = '<a href="' + escHtml(data.external_url) + '" target="_blank" rel="noopener" class="btn btn-sm btn-info">In neuem Tab öffnen ↗</a>';
                    footerEl.classList.add('visible');
                }
            })
            .catch(function() {
                titleEl.textContent = 'Fehler';
                bodyEl.innerHTML = '<div class="preview-modal-msg">Vorschau konnte nicht geladen werden.</div>';
            });
    };

    var LOCK_SVG_CLOSED = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect><path d="M7 11V7a5 5 0 0 1 10 0v4"></path></svg>';
    var LOCK_SVG_OPEN = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect><path d="M7 11V7a5 5 0 0 1 9.9-1"></path></svg>';

    window.toggleMediaProtect = function(btn, mediaId) {
        btn.disabled = true;
        fetch('/admin/media/' + mediaId + '/protect', {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                btn.disabled = false;
                if (!data.ok) return;
                var isProt = !!data.protected;
                btn.dataset.protected = isProt ? '1' : '0';
                btn.innerHTML = isProt ? LOCK_SVG_CLOSED : LOCK_SVG_OPEN;
                btn.classList.toggle('is-protected', isProt);
                btn.title = isProt
                    ? 'Vor automatischem Löschen geschützt – klicken zum Aufheben'
                    : 'Vor automatischem Löschen schützen';
                btn.setAttribute('aria-label', isProt ? 'Löschschutz aufheben' : 'Vor automatischem Löschen schützen');
            })
            .catch(function() { btn.disabled = false; });
    };

    // --- Media library bulk selection & actions ---
    function getSelectedMediaCheckboxes() {
        return Array.prototype.slice.call(document.querySelectorAll('.media-row-check:checked:not(:disabled)'));
    }

    window.updateMediaBulkBar = function() {
        var allEditable = Array.prototype.slice.call(document.querySelectorAll('.media-row-check:not(:disabled)'));
        var checked = getSelectedMediaCheckboxes();
        var bar = document.getElementById('media-bulk-bar');
        var countEl = document.getElementById('media-bulk-count');
        var selectAll = document.getElementById('media-select-all');

        allEditable.forEach(function(cb) {
            var tr = cb.closest('tr');
            if (tr) tr.classList.toggle('is-selected', cb.checked);
        });
        if (countEl) countEl.textContent = String(checked.length);
        if (bar) bar.classList.toggle('is-visible', checked.length > 0);
        if (selectAll) {
            selectAll.checked = allEditable.length > 0 && checked.length === allEditable.length;
            selectAll.indeterminate = checked.length > 0 && checked.length < allEditable.length;
        }
    };

    window.toggleSelectAllMedia = function(checked) {
        document.querySelectorAll('.media-row-check:not(:disabled)').forEach(function(cb) {
            cb.checked = !!checked;
        });
        window.updateMediaBulkBar();
    };

    window.clearMediaSelection = function() {
        window.toggleSelectAllMedia(false);
    };

    window.runMediaBulk = function(action) {
        var checked = getSelectedMediaCheckboxes();
        if (!checked.length) return;
        var ids = checked.map(function(cb) { return parseInt(cb.value, 10); });

        if (action === 'delete') {
            var protCount = 0;
            ids.forEach(function(id) {
                var pBtn = document.querySelector('[data-protect-btn="' + id + '"]');
                if (pBtn && pBtn.dataset.protected === '1') protCount++;
            });
            var msg = ids.length === 1
                ? 'Den ausgewählten Eintrag wirklich löschen?'
                : ('Alle ' + ids.length + ' ausgewählten Einträge wirklich unwiderruflich löschen?');
            if (protCount > 0) {
                msg += '\n\nHinweis: Davon ' + (protCount === 1 ? 'ist 1 Eintrag' : ('sind ' + protCount + ' Einträge')) + ' vor automatischem Löschen geschützt.';
            }
            if (!confirm(msg)) return;
        }

        var payload = { action: action, media_ids: ids };
        if (action === 'set_owner') {
            var ownerSel = document.getElementById('media-bulk-owner');
            if (!ownerSel) return;
            payload.owner_user_id = parseInt(ownerSel.value, 10);
        }

        fetch(window.INFOBOARD_ADMIN.urls.mediaBulkAction, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: JSON.stringify(payload)
        })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (data && data.ok) {
                    window.location.reload();
                } else {
                    alert((data && data.error) || 'Aktion fehlgeschlagen');
                }
            })
            .catch(function() {
                alert('Netzwerkfehler bei der Sammelaktion.');
            });
    };

    // --- Drag & Drop multi-file upload controller ---
    (function initUploadDropzone() {
        var dropzone = document.getElementById('upload-dropzone');
        var fileInput = document.getElementById('upload-file-input');
        var listEl = document.getElementById('upload-file-list');
        var submitBtn = document.getElementById('upload-submit-btn');
        if (!dropzone || !fileInput || !listEl) return;

        var selectedFiles = [];

        function formatBytes(bytes) {
            if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + ' MB';
            if (bytes >= 1024) return Math.round(bytes / 1024) + ' KB';
            return bytes + ' B';
        }

        function syncInputFiles() {
            if (typeof DataTransfer !== 'undefined') {
                var dt = new DataTransfer();
                selectedFiles.forEach(function(f) { dt.items.add(f); });
                fileInput.files = dt.files;
            }
            renderFileList();
        }

        function renderFileList() {
            listEl.innerHTML = '';
            listEl.classList.toggle('has-files', selectedFiles.length > 0);
            selectedFiles.forEach(function(f, idx) {
                var row = document.createElement('div');
                row.className = 'upload-file-chip';

                var meta = document.createElement('div');
                meta.className = 'upload-file-chip-meta';
                var nameSpan = document.createElement('span');
                nameSpan.className = 'upload-file-chip-name';
                nameSpan.textContent = f.name;
                var sizeSpan = document.createElement('span');
                sizeSpan.className = 'upload-file-chip-size';
                sizeSpan.textContent = formatBytes(f.size);
                meta.appendChild(nameSpan);
                meta.appendChild(sizeSpan);

                var remBtn = document.createElement('button');
                remBtn.type = 'button';
                remBtn.className = 'upload-file-chip-remove';
                remBtn.title = 'Datei entfernen';
                remBtn.textContent = '✕';
                remBtn.addEventListener('click', function() {
                    selectedFiles.splice(idx, 1);
                    syncInputFiles();
                });

                row.appendChild(meta);
                row.appendChild(remBtn);
                listEl.appendChild(row);
            });

            if (submitBtn) {
                submitBtn.textContent = selectedFiles.length > 1
                    ? (selectedFiles.length + ' Dateien hochladen')
                    : 'Hochladen';
            }
        }

        function addFiles(fileList) {
            Array.prototype.slice.call(fileList || []).forEach(function(f) {
                var dup = selectedFiles.some(function(ex) {
                    return ex.name === f.name && ex.size === f.size && ex.lastModified === f.lastModified;
                });
                if (!dup) selectedFiles.push(f);
            });
            syncInputFiles();
        }

        fileInput.addEventListener('change', function() {
            if (fileInput.files && fileInput.files.length) {
                addFiles(fileInput.files);
            }
        });

        ['dragenter', 'dragover'].forEach(function(evName) {
            dropzone.addEventListener(evName, function(e) {
                e.preventDefault();
                e.stopPropagation();
                dropzone.classList.add('is-dragover');
            });
        });
        ['dragleave', 'drop'].forEach(function(evName) {
            dropzone.addEventListener(evName, function(e) {
                e.preventDefault();
                e.stopPropagation();
                dropzone.classList.remove('is-dragover');
            });
        });
        dropzone.addEventListener('drop', function(e) {
            if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
                addFiles(e.dataTransfer.files);
            }
        });
    })();

    window.confirmMediaDelete = function(form) {
        var mediaId = form.dataset.mediaId;
        var name = form.dataset.mediaName || '';
        var btn = document.querySelector('[data-protect-btn="' + mediaId + '"]');
        var isProt = btn && btn.dataset.protected === '1';
        if (isProt) {
            return confirm('Hinweis: "' + name + '" ist vor automatischem Löschen geschützt (🔒).\n\nTrotzdem manuell löschen?');
        }
        return confirm('"' + name + '" wirklich löschen?');
    };

    document.addEventListener('keydown', function(e) {
        if (!modalEl.classList.contains('open')) return;
        if (e.key === 'Escape') closeMediaPreview();
        else if (e.key === 'ArrowLeft') stepPreviewPage(-1);
        else if (e.key === 'ArrowRight') stepPreviewPage(1);
    });
})();

// ---
(function() {
    var THEME_ORDER = ['system', 'light', 'dark'];
    var THEME_META = {
        system: {
            svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>',
            label: 'System',
            title: 'Darstellung: System-Einstellungen folgen (klicken für Hell)'
        },
        light: {
            svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
            label: 'Hell',
            title: 'Darstellung: Hell (klicken für Dunkel)'
        },
        dark: {
            svg: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
            label: 'Dunkel',
            title: 'Darstellung: Dunkel (klicken für System)'
        }
    };
    var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

    function getSavedMode() {
        try {
            var v = localStorage.getItem('infoboard_theme');
            if (v === 'light' || v === 'dark' || v === 'system') return v;
        } catch (e) {}
        return 'system';
    }

    function applyTheme(mode) {
        var isDark = mode === 'dark' || (mode === 'system' && mq && mq.matches);
        document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
        document.documentElement.setAttribute('data-theme-mode', mode);
        var btn = document.getElementById('theme-toggle-btn');
        var iconEl = document.getElementById('theme-toggle-icon');
        var labelEl = document.getElementById('theme-toggle-label');
        var meta = THEME_META[mode] || THEME_META.system;
        if (iconEl) iconEl.innerHTML = meta.svg;
        if (labelEl) labelEl.textContent = meta.label;
        if (btn) btn.title = meta.title;
    }

    window.cycleTheme = function() {
        var cur = getSavedMode();
        var next = THEME_ORDER[(THEME_ORDER.indexOf(cur) + 1) % THEME_ORDER.length];
        try { localStorage.setItem('infoboard_theme', next); } catch (e) {}
        applyTheme(next);
    };

    applyTheme(getSavedMode());

    if (mq) {
        var onSystemChange = function() {
            if (getSavedMode() === 'system') applyTheme('system');
        };
        if (mq.addEventListener) mq.addEventListener('change', onSystemChange);
        else if (mq.addListener) mq.addListener(onSystemChange);
    }
})();
