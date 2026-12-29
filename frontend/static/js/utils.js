const SMX_UTILS = (() => {
  function esc(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso.endsWith('Z') ? iso : iso + 'Z');
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  }

  function formatShortDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso.endsWith('Z') ? iso : iso + 'Z');
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  function statusBadge(status) {
    const map = {
      'New': 'badge-info',
      'Submitted': 'badge-gray',
      'Complaint Submitted': 'badge-gray',
      'Under AI Analysis': 'badge-gray',
      'Awaiting Admin Review': 'badge-amber',
      'Assigned': 'badge-navy',
      'Assigned to Department': 'badge-navy',
      'In Progress': 'badge-info',
      'Work in Progress': 'badge-info',
      'Pending': 'badge-amber',
      'Delayed': 'badge-danger',
      'Awaiting Additional Information': 'badge-saffron',
      'Awaiting Officer Approval': 'badge-saffron',
      'Waiting for Officer Approval': 'badge-saffron',
      'Resolution Submitted': 'badge-green',
      'Successfully Resolved': 'badge-green',
      'Awaiting Citizen Verification': 'badge-saffron',
      'Waiting for Your Confirmation': 'badge-saffron',
      'Citizen-Verified Resolved': 'badge-green',
      'Citizen Verification Completed': 'badge-green',
      'Resolved': 'badge-green',
      'Reopened': 'badge-danger',
      'Work Needs More Attention': 'badge-danger',
      'Escalated': 'badge-danger',
      'Sent for Further Attention': 'badge-danger',
      'Transferred': 'badge-purple',
      'Rejected': 'badge-danger',
    };
    const cls = map[status] || 'badge-gray';
    const display = (typeof SMX_I18N !== 'undefined') ? SMX_I18N.statusLabel(status) : (status || 'New');
    return `<span class="badge ${cls}">${esc(display)}</span>`;
  }

  function citizenStatusBadge(c) {
    const label = c.display_status || c.status || 'New';
    return statusBadge(label);
  }

  function priorityBadge(priority) {
    const map = {
      'Low': 'badge-gray',
      'Medium': 'badge-info',
      'High': 'badge-saffron',
      'Urgent': 'badge-danger',
    };
    const cls = map[priority] || 'badge-gray';
    const display = (typeof SMX_I18N !== 'undefined') ? SMX_I18N.priorityLabel(priority) : (priority || 'Medium');
    return `<span class="badge ${cls}">${esc(display)}</span>`;
  }

  function toast(message, type = 'info') {
    let container = document.getElementById('toast-container');
    if (!container) {
      container = document.createElement('div');
      container.id = 'toast-container';
      document.body.appendChild(container);
    }
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function getQueryParam(name) {
    return new URLSearchParams(window.location.search).get(name);
  }

  function getPathId() {
    const parts = window.location.pathname.split('/').filter(Boolean);
    const last = parts[parts.length - 1];
    return /^\d+$/.test(last) ? parseInt(last, 10) : null;
  }

  function formatBytes(bytes) {
    if (!bytes && bytes !== 0) return '—';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function engineBadge(mode, isFallback) {
    if (!mode) return '';
    if (isFallback || String(mode).includes('fallback')) {
      return `<span class="badge badge-amber" title="Transformer model unavailable; using clearly labelled fallback">Fallback Mode (TF-IDF)</span>`;
    }
    return `<span class="badge badge-green">Transformer AI (${esc(mode)})</span>`;
  }

  function makeBarChart(canvasId, labels, values, color = '#133a68', label = 'Complaints') {
    const el = document.getElementById(canvasId);
    if (!el || typeof Chart === 'undefined') return null;
    if (el._chartInstance) el._chartInstance.destroy();
    const ch = new Chart(el, {
      type: 'bar',
      data: {
        labels,
        datasets: [{ label, data: values, backgroundColor: color, borderRadius: 4 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    });
    el._chartInstance = ch;
    return ch;
  }

  function makeDoughnutChart(canvasId, labels, values) {
    const el = document.getElementById(canvasId);
    if (!el || typeof Chart === 'undefined') return null;
    if (el._chartInstance) el._chartInstance.destroy();
    const palette = ['#0b2545', '#e87a1e', '#138808', '#1d4e89', '#d97706', '#6b21a8', '#b91c1c', '#475467', '#0284c7', '#0f766e'];
    const ch = new Chart(el, {
      type: 'doughnut',
      data: {
        labels,
        datasets: [{ data: values, backgroundColor: labels.map((_, i) => palette[i % palette.length]), borderWidth: 1 }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, font: { size: 11 } } } },
      },
    });
    el._chartInstance = ch;
    return ch;
  }

  function makeLineChart(canvasId, labels, values, label = 'Daily Submissions') {
    const el = document.getElementById(canvasId);
    if (!el || typeof Chart === 'undefined') return null;
    if (el._chartInstance) el._chartInstance.destroy();
    const ch = new Chart(el, {
      type: 'line',
      data: {
        labels,
        datasets: [{
          label,
          data: values,
          borderColor: '#0b2545',
          backgroundColor: 'rgba(11, 37, 69, 0.12)',
          fill: true,
          tension: 0.25,
          pointRadius: 3,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    });
    el._chartInstance = ch;
    return ch;
  }

  const _KEYBOARD_RUNS = ['qwerty', 'asdfgh', 'zxcvbn', 'qazwsx', 'poiuy', 'lkjhg', 'mnbvc', 'abcdef'];

  function normalizePersonName(raw) {
    return String(raw || '').trim().replace(/\s+/g, ' ');
  }

  function _nameErrMsg(code, fallback) {
    if (typeof SMX_I18N !== 'undefined' && document.body && document.body.dataset.portal === 'citizen') {
      return SMX_I18N.t(code, fallback);
    }
    return fallback;
  }

  /**
   * Validate a person's name (mirrors backend/validators.py):
   * - Allows Unicode letters (English & Indian scripts), combining marks (matras), and spaces.
   * - Rejects numbers, dots/full stops, special characters, whitespace-only input.
   * - Rejects 3+ identical consecutive base letters, all-same-letter names,
   *   repeated gibberish chunks, and keyboard mashes.
   * - Allows legitimate double letters like Aarav, Mallika, Deepak, Pooja.
   */
  function validatePersonName(raw, opts = {}) {
    const { required = true } = opts;
    const cleaned = normalizePersonName(raw);
    if (!cleaned) {
      if (!required) return { ok: true, value: '', error: '' };
      return { ok: false, value: '', error: _nameErrMsg('name_err_required', 'Please enter a valid name. Spaces only are not allowed.') };
    }
    if (cleaned.length < 2) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_short', 'Name must be at least 2 characters long.') };
    }
    if (cleaned.length > 150) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_long', 'Name must be 150 characters or fewer.') };
    }
    if (cleaned.includes('.')) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_dots', 'Dots or full stops are not allowed in names. Use letters and spaces only.') };
    }
    if (/\p{N}/u.test(cleaned)) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_digits', 'Numbers are not allowed in names. Use letters and spaces only.') };
    }
    if (/[^\p{L}\p{M} ]/u.test(cleaned)) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_chars', 'Special characters are not allowed in names. Use letters and spaces only.') };
    }

    const baseLetters = [];
    let run = 0;
    let prev = '';
    let triple = false;
    for (const ch of cleaned) {
      if (ch === ' ') {
        run = 0;
        prev = '';
        continue;
      }
      if (/\p{M}/u.test(ch)) continue;
      const low = ch.toLowerCase();
      baseLetters.push(low);
      if (low === prev) {
        run += 1;
        if (run >= 3) triple = true;
      } else {
        prev = low;
        run = 1;
      }
    }
    if (baseLetters.length < 2) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_short', 'Please enter a valid name with at least 2 letters.') };
    }
    if (new Set(baseLetters).size === 1) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_repeat', 'Please enter a valid name without accidental repeated letters.') };
    }
    if (triple) {
      return { ok: false, value: cleaned, error: _nameErrMsg('name_err_triple', 'Please avoid repeating the same letter three or more times in a row.') };
    }
    for (const tok of cleaned.split(' ')) {
      const lowTok = tok.toLowerCase();
      if (lowTok.length >= 6 && /(.{2,4})\1{2,}/iu.test(lowTok)) {
        return { ok: false, value: cleaned, error: _nameErrMsg('name_err_repeat', 'Please enter a valid name without accidental repeated characters.') };
      }
      if (/^[a-z]+$/.test(lowTok)) {
        if (_KEYBOARD_RUNS.some(r => lowTok.includes(r))) {
          return { ok: false, value: cleaned, error: _nameErrMsg('name_err_invalid', 'Please enter a real, valid name.') };
        }
        if (/[bcdfghjklmnpqrstvwxz]{5,}/i.test(lowTok)) {
          return { ok: false, value: cleaned, error: _nameErrMsg('name_err_invalid', 'Please enter a valid name. This looks like accidental typing.') };
        }
        if (lowTok.length >= 4 && !/[aeiouy]/.test(lowTok)) {
          return { ok: false, value: cleaned, error: _nameErrMsg('name_err_invalid', 'Please enter a valid name. This looks like accidental typing.') };
        }
      }
    }
    return { ok: true, value: cleaned, error: '' };
  }

  /**
   * Validate and normalize an Indian mobile number (mirrors backend/validators.py):
   * - Accepts 10-digit Indian mobile numbers starting with 6, 7, 8, or 9.
   * - Optionally accepts +91 country code prefix; strips spaces and hyphens.
   * - Rejects letters, invalid symbols, wrong country codes, and incomplete numbers.
   */
  function validateIndianMobile(raw, opts = {}) {
    const { required = true } = opts;
    const trimmed = String(raw || '').trim();
    if (!trimmed) {
      if (!required) return { ok: true, value: '', error: '' };
      return { ok: false, value: '', error: _nameErrMsg('mobile_err_required', 'Mobile number is required.') };
    }
    if (/[^0-9+\s\-]/.test(trimmed)) {
      return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_chars', 'Mobile number must contain digits only (optional +91, spaces, or hyphens).') };
    }
    const compact = trimmed.replace(/[\s\-]+/g, '');
    let digits = compact;
    if (compact.startsWith('+')) {
      if (!compact.startsWith('+91')) {
        return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_cc', 'Only the +91 Indian country code is supported. Enter a 10-digit Indian mobile number.') };
      }
      digits = compact.slice(3);
    } else if (compact.includes('+')) {
      return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_invalid', 'Please enter a valid Indian mobile number (e.g. 9876543210 or +91 9876543210).') };
    }
    if (!/^\d+$/.test(digits)) {
      return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_chars', 'Mobile number must contain digits only.') };
    }
    if (digits.length < 10) {
      return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_short', 'Mobile number is incomplete. Enter a full 10-digit Indian mobile number.') };
    }
    if (digits.length > 10) {
      return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_long', 'Mobile number is too long. Enter a 10-digit Indian mobile number (optional +91).') };
    }
    if (!/^[6-9]\d{9}$/.test(digits)) {
      return { ok: false, value: trimmed, error: _nameErrMsg('mobile_err_start', 'Please enter a valid Indian mobile number starting with 6, 7, 8, or 9.') };
    }
    return { ok: true, value: digits, error: '' };
  }

  /**
   * Validate email syntax strictly (mirrors backend/validators.py).
   * Supports Gmail and all valid email providers without forcing Gmail.
   * Never claims inbox existence based on syntax validation alone.
   */
  function validateEmailAddress(raw, opts = {}) {
    const { required = true } = opts;
    const cleaned = String(raw || '').trim().toLowerCase();
    if (!cleaned) {
      if (!required) return { ok: true, value: '', error: '' };
      return { ok: false, value: '', error: _nameErrMsg('email_err_required', 'Email address is required.') };
    }
    if (/\s/.test(cleaned)) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_spaces', 'Email address must not contain spaces.') };
    }
    if (cleaned.length > 255) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_long', 'Email address must be 255 characters or fewer.') };
    }
    const parts = cleaned.split('@');
    if (parts.length !== 2 || !parts[0] || !parts[1]) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_format', 'Please enter a valid email address (for example, name@example.com).') };
    }
    const [local, domain] = parts;
    if (local.length > 64) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_format', 'The username part of the email address is too long.') };
    }
    if (local.startsWith('.') || local.endsWith('.') || local.includes('..') || !/^[A-Za-z0-9._%+\-]+$/.test(local)) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_format', 'Please enter a valid email username without invalid characters or extra dots.') };
    }
    if (!domain.includes('.') || domain.includes('..') || domain.length > 253) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_domain', 'Please enter a valid email domain (for example, gmail.com or example.com).') };
    }
    const labels = domain.split('.');
    const labelRe = /^[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?$/;
    if (labels.some(l => !labelRe.test(l)) || !/^[A-Za-z]{2,24}$/.test(labels[labels.length - 1])) {
      return { ok: false, value: cleaned, error: _nameErrMsg('email_err_domain', 'Please enter a valid email domain extension (for example, .com or .in).') };
    }
    return { ok: true, value: cleaned, error: '' };
  }

  function attachMobileValidation(inputId, opts = {}) {
    const inputEl = document.getElementById(inputId);
    if (!inputEl) return { validate: () => ({ ok: true, value: '' }) };
    const errEl = opts.errorId ? document.getElementById(opts.errorId) : null;
    const check = () => {
      const res = validateIndianMobile(inputEl.value, opts);
      showFieldError(inputEl, errEl, res.ok ? '' : res.error);
      return res;
    };
    inputEl.addEventListener('blur', () => {
      if (inputEl.value.trim().length > 0 || opts.required !== false) check();
    });
    inputEl.addEventListener('input', () => {
      if (inputEl.classList.contains('is-invalid')) check();
      if (typeof opts.onChange === 'function') opts.onChange();
    });
    return { validate: check };
  }

  function attachEmailValidation(inputId, opts = {}) {
    const inputEl = document.getElementById(inputId);
    if (!inputEl) return { validate: () => ({ ok: true, value: '' }) };
    const errEl = opts.errorId ? document.getElementById(opts.errorId) : null;
    const check = () => {
      const res = validateEmailAddress(inputEl.value, opts);
      showFieldError(inputEl, errEl, res.ok ? '' : res.error);
      return res;
    };
    inputEl.addEventListener('blur', () => {
      const trimmed = inputEl.value.trim();
      if (trimmed !== inputEl.value) inputEl.value = trimmed;
      if (trimmed.length > 0 || opts.required !== false) check();
    });
    inputEl.addEventListener('input', () => {
      if (inputEl.classList.contains('is-invalid')) check();
      if (typeof opts.onChange === 'function') opts.onChange();
    });
    return { validate: check };
  }

  function showFieldError(inputEl, errorEl, msg) {
    if (!inputEl) return;
    let err = errorEl;
    if (!err) {
      err = inputEl.parentElement && inputEl.parentElement.querySelector('.field-error');
      if (!err) {
        err = document.createElement('div');
        err.className = 'field-error';
        err.setAttribute('role', 'alert');
        inputEl.insertAdjacentElement('afterend', err);
      }
    }
    if (msg) {
      inputEl.classList.add('is-invalid');
      inputEl.setAttribute('aria-invalid', 'true');
      err.textContent = msg;
      err.classList.remove('hidden');
    } else {
      inputEl.classList.remove('is-invalid');
      inputEl.removeAttribute('aria-invalid');
      err.textContent = '';
      err.classList.add('hidden');
    }
  }

  function attachNameValidation(inputId, opts = {}) {
    const inputEl = document.getElementById(inputId);
    if (!inputEl) return { validate: () => ({ ok: true, value: '' }) };
    const errEl = opts.errorId ? document.getElementById(opts.errorId) : null;
    const check = () => {
      const res = validatePersonName(inputEl.value, opts);
      showFieldError(inputEl, errEl, res.ok ? '' : res.error);
      return res;
    };
    inputEl.addEventListener('blur', () => {
      const trimmed = normalizePersonName(inputEl.value);
      if (trimmed !== inputEl.value) inputEl.value = trimmed;
      if (inputEl.value.length > 0 || opts.required !== false) check();
    });
    inputEl.addEventListener('input', () => {
      if (inputEl.classList.contains('is-invalid')) check();
    });
    return { validate: check };
  }

  function initPasswordToggles(root = document) {
    root.querySelectorAll('[data-pw-toggle]').forEach((btn) => {
      if (btn.dataset.bound === '1') return;
      btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        const input = document.getElementById(btn.dataset.pwToggle);
        if (!input) return;
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        btn.textContent = show ? 'Hide' : 'Show';
        btn.setAttribute('aria-pressed', String(show));
      });
    });
  }

  function validateGmailAddress(raw) {
    const cleaned = String(raw || '').trim().toLowerCase();
    if (!cleaned || /\s/.test(cleaned)) {
      return { ok: false, value: cleaned, error: _nameErrMsg('gmail_invalid', 'Enter a valid Gmail address.') };
    }
    const base = validateEmailAddress(cleaned, { required: true });
    if (!base.ok) {
      return { ok: false, value: cleaned, error: _nameErrMsg('gmail_invalid', 'Enter a valid Gmail address.') };
    }
    const [local, domain] = cleaned.split('@');
    if (domain !== 'gmail.com' || local.length < 3 || local.length > 64) {
      return { ok: false, value: cleaned, error: _nameErrMsg('gmail_invalid', 'Enter a valid Gmail address.') };
    }
    return { ok: true, value: cleaned, error: '' };
  }

  function initCascadingLocation(opts) {
    const stateSel = document.getElementById(opts.stateId);
    const distSel = document.getElementById(opts.districtId);
    const mandalSel = document.getElementById(opts.mandalId);
    const villageSel = document.getElementById(opts.villageId);
    const pincodeEl = opts.pincodeId ? document.getElementById(opts.pincodeId) : null;
    const loadingEl = opts.loadingId ? document.getElementById(opts.loadingId) : null;
    const errorEl = opts.errorId ? document.getElementById(opts.errorId) : null;
    const badgeEl = opts.regionBadgeId ? document.getElementById(opts.regionBadgeId) : null;
    const initial = opts.initial || {};

    let regionsById = {};
    let districts = [];
    let mandals = [];
    let villages = [];
    let hasMandals = false;
    let hasVillages = false;
    let selectedRegionId = initial.region_id || null;

    const _ltr = (k, fb, vars) => (typeof SMX_I18N !== 'undefined' && !SMX_I18N.isEnglishOnlyPortal()) ? SMX_I18N.t(k, fb, vars) : (vars ? Object.entries(vars).reduce((s, [a, b]) => s.replace(new RegExp(`\\{${a}\\}`, 'g'), String(b)), fb) : fb);

    function setLoading(busy, msg = _ltr('loading_text', 'Loading location data…')) {
      if (!loadingEl) return;
      if (busy) {
        loadingEl.innerHTML = `<span class="spinner" style="width:14px;height:14px;border-width:2px;"></span> <span>${esc(msg)}</span>`;
        loadingEl.classList.remove('hidden');
      } else {
        loadingEl.classList.add('hidden');
        loadingEl.innerHTML = '';
      }
    }

    function showError(msg) {
      if (!errorEl) return;
      if (!msg) {
        errorEl.classList.add('hidden');
        errorEl.innerHTML = '';
        return;
      }
      errorEl.innerHTML = `<span>${esc(msg)}</span> <button type="button" class="btn btn-outline btn-sm" id="smx-loc-retry" style="margin-left:0.5rem;">${esc(_ltr('loc_retry', 'Retry'))}</button>`;
      errorEl.classList.remove('hidden');
      const retry = errorEl.querySelector('#smx-loc-retry');
      if (retry) retry.addEventListener('click', () => loadStates(true));
    }

    function updateBadge(regionId) {
      selectedRegionId = regionId || null;
      if (!badgeEl) return;
      const reg = regionId ? regionsById[String(regionId)] : null;
      if (reg) {
        badgeEl.textContent = _ltr('loc_primary_badge', `Primary Region: ${reg.name}`, { name: reg.name });
        badgeEl.className = 'badge badge-navy';
        badgeEl.classList.remove('hidden');
      } else {
        badgeEl.textContent = _ltr('loc_select_state_dist_badge', 'Select State & District');
        badgeEl.className = 'badge badge-gray';
      }
    }

    function resetSelect(sel, placeholder, disabled = true) {
      sel.innerHTML = `<option value="">${esc(placeholder)}</option>`;
      sel.disabled = disabled;
    }

    async function loadRegionsMap() {
      try {
        const regs = await SMX_API.get('/api/public/regions');
        regionsById = {};
        regs.forEach((r) => { regionsById[String(r.id)] = r; });
      } catch {
        regionsById = {};
      }
    }

    async function loadStates(preserveSelection = false) {
      showError('');
      setLoading(true, _ltr('loading_text', 'Loading states…'));
      resetSelect(stateSel, _ltr('loading_text', 'Loading states…'), true);
      resetSelect(distSel, _ltr('loc_select_state_first', 'Select state first'), true);
      resetSelect(mandalSel, _ltr('loc_select_dist_first', 'Select district first'), true);
      resetSelect(villageSel, _ltr('loc_select_mandal_first', 'Select mandal first'), true);
      mandalSel.required = false;
      villageSel.required = false;
      hasMandals = false;
      hasVillages = false;
      updateBadge(null);

      try {
        const [states] = await Promise.all([SMX_API.get('/api/locations/states'), loadRegionsMap()]);
        if (!Array.isArray(states) || !states.length) {
          resetSelect(stateSel, 'No states configured', true);
          showError('Location master data is currently unavailable. Please retry or contact support.');
          setLoading(false);
          return;
        }
        stateSel.innerHTML = `<option value="">${esc(_ltr('loc_select_state', 'Select State'))}</option>` +
          states.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
        stateSel.disabled = false;

        const targetState = (!preserveSelection && initial.state_name && states.includes(initial.state_name))
          ? initial.state_name
          : (!preserveSelection && states.includes('Andhra Pradesh') && opts.defaultAndhraPradesh !== false ? 'Andhra Pradesh' : '');
        if (targetState) {
          stateSel.value = targetState;
          await loadDistricts(targetState, !preserveSelection);
        }
      } catch {
        resetSelect(stateSel, 'Unable to load states', true);
        showError('Unable to load states from the server. Please check your connection and retry.');
      } finally {
        setLoading(false);
      }
    }

    async function loadDistricts(stateName, applyInitial = false) {
      showError('');
      districts = [];
      mandals = [];
      villages = [];
      resetSelect(distSel, _ltr('loading_text', 'Loading districts…'), true);
      resetSelect(mandalSel, _ltr('loc_select_dist_first', 'Select district first'), true);
      resetSelect(villageSel, _ltr('loc_select_mandal_first', 'Select mandal first'), true);
      hasMandals = false;
      hasVillages = false;
      mandalSel.required = false;
      villageSel.required = false;
      updateBadge(null);
      if (!stateName) {
        resetSelect(distSel, _ltr('loc_select_state_first', 'Select state first'), true);
        return;
      }
      setLoading(true, _ltr('loading_text', `Loading districts for ${stateName}…`));
      try {
        districts = await SMX_API.get(`/api/locations/districts?state=${encodeURIComponent(stateName)}`);
        if (!Array.isArray(districts) || !districts.length) {
          resetSelect(distSel, 'No districts available for this state', true);
          return;
        }
        distSel.innerHTML = `<option value="">${esc(_ltr('loc_select_district', 'Select District'))}</option>` +
          districts.map((d) => `<option value="${esc(d.code || d.id)}">${esc(d.name)}</option>`).join('');
        distSel.disabled = false;

        if (applyInitial && (initial.district_code || initial.district_name || initial.district_id)) {
          const match = districts.find((d) =>
            (initial.district_code && d.code === initial.district_code) ||
            (initial.district_name && d.name.toLowerCase() === String(initial.district_name).toLowerCase()) ||
            (initial.district_id && String(d.id) === String(initial.district_id))
          );
          if (match) {
            distSel.value = match.code || String(match.id);
            updateBadge(match.region_id);
            await loadMandals(distSel.value, true);
          }
        }
      } catch {
        resetSelect(distSel, 'Unable to load districts', true);
        showError('Could not load districts. Please retry.');
      } finally {
        setLoading(false);
      }
    }

    async function loadMandals(districtCode, applyInitial = false) {
      showError('');
      mandals = [];
      villages = [];
      resetSelect(mandalSel, _ltr('loading_text', 'Loading mandals…'), true);
      resetSelect(villageSel, _ltr('loc_select_mandal_first', 'Select mandal first'), true);
      hasMandals = false;
      hasVillages = false;
      mandalSel.required = false;
      villageSel.required = false;
      if (!districtCode) {
        resetSelect(mandalSel, _ltr('loc_select_dist_first', 'Select district first'), true);
        updateBadge(null);
        return;
      }
      const distObj = districts.find((d) => String(d.code || d.id) === String(districtCode));
      updateBadge(distObj ? distObj.region_id : initial.region_id);
      setLoading(true, _ltr('loading_text', 'Loading mandals / municipalities…'));
      try {
        const qs = `state=${encodeURIComponent(stateSel.value || '')}&district_code=${encodeURIComponent(districtCode)}`;
        mandals = await SMX_API.get(`/api/locations/mandals?${qs}`);
        if (!Array.isArray(mandals) || !mandals.length) {
          hasMandals = false;
          mandalSel.required = false;
          resetSelect(mandalSel, 'Not in dataset — enter locality below', true);
          resetSelect(villageSel, 'Enter street/locality below', true);
          villageSel.required = false;
          return;
        }
        hasMandals = true;
        mandalSel.required = true;
        mandalSel.innerHTML = `<option value="">${esc(_ltr('loc_select_mandal', 'Select Mandal / Municipality'))}</option>` +
          mandals.map((m) => `<option value="${esc(m.code || m.id)}">${esc(m.name)}</option>`).join('');
        mandalSel.disabled = false;

        if (applyInitial && (initial.mandal_code || initial.mandal_name || initial.mandal_id)) {
          const match = mandals.find((m) =>
            (initial.mandal_code && m.code === initial.mandal_code) ||
            (initial.mandal_name && m.name.toLowerCase() === String(initial.mandal_name).toLowerCase()) ||
            (initial.mandal_id && String(m.id) === String(initial.mandal_id))
          );
          if (match) {
            mandalSel.value = match.code || String(match.id);
            await loadVillages(mandalSel.value, true);
          }
        }
      } catch {
        resetSelect(mandalSel, 'Unable to load mandals', true);
        showError('Could not load mandals/municipalities. Please retry.');
      } finally {
        setLoading(false);
      }
    }

    async function loadVillages(mandalCode, applyInitial = false) {
      showError('');
      villages = [];
      resetSelect(villageSel, _ltr('loading_text', 'Loading localities…'), true);
      hasVillages = false;
      villageSel.required = false;
      if (!mandalCode) {
        resetSelect(villageSel, _ltr('loc_select_mandal_first', 'Select mandal first'), true);
        return;
      }
      setLoading(true, _ltr('loading_text', 'Loading villages / localities…'));
      try {
        const qs = `state=${encodeURIComponent(stateSel.value || '')}&district_code=${encodeURIComponent(distSel.value || '')}&mandal_code=${encodeURIComponent(mandalCode)}`;
        villages = await SMX_API.get(`/api/locations/villages?${qs}`);
        if (!Array.isArray(villages) || !villages.length) {
          hasVillages = false;
          villageSel.required = false;
          resetSelect(villageSel, 'Optional — enter street/area below', true);
          return;
        }
        hasVillages = true;
        villageSel.required = false;
        villageSel.innerHTML = `<option value="">${esc(_ltr('loc_select_village', 'Select Village / Locality'))}</option>` +
          villages.map((v) => `<option value="${esc(v.code || v.id)}">${esc(v.name)}${v.pincode ? ' (' + esc(v.pincode) + ')' : ''}</option>`).join('');
        villageSel.disabled = false;

        if (applyInitial && (initial.village_code || initial.village_name || initial.village_id)) {
          const match = villages.find((v) =>
            (initial.village_code && v.code === initial.village_code) ||
            (initial.village_name && v.name.toLowerCase() === String(initial.village_name).toLowerCase()) ||
            (initial.village_id && String(v.id) === String(initial.village_id))
          );
          if (match) villageSel.value = match.code || String(match.id);
        }
      } catch {
        resetSelect(villageSel, 'Unable to load villages', true);
        showError('Could not load villages/localities. Please retry.');
      } finally {
        setLoading(false);
      }
    }

    stateSel.addEventListener('change', () => loadDistricts(stateSel.value, false));
    distSel.addEventListener('change', () => loadMandals(distSel.value, false));
    mandalSel.addEventListener('change', () => loadVillages(mandalSel.value, false));
    villageSel.addEventListener('change', () => {
      if (!pincodeEl || pincodeEl.value.trim()) return;
      const vObj = villages.find((v) => String(v.code || v.id) === String(villageSel.value));
      if (vObj && vObj.pincode) pincodeEl.value = vObj.pincode;
    });

    const ready = loadStates(false);

    return {
      ready,
      reload: () => loadStates(false),
      async applySelection(sel = {}) {
        const matchExact = (selectEl, text) => {
          if (!text) return '';
          const target = String(text).trim().toLowerCase();
          const opts = Array.from(selectEl.options);
          const exact = opts.find(o => o.value && o.textContent.trim().toLowerCase() === target);
          return exact ? exact.value : '';
        };

        await ready;
        const result = { stateMatched: false, districtMatched: false, mandalMatched: false, villageMatched: false };

        if (sel.state_name) {
          const sv = matchExact(stateSel, sel.state_name);
          if (sv) {
            stateSel.value = sv;
            result.stateMatched = true;
            await loadDistricts(sv, false);
          }
        }
        // Only select district when backend matched against authoritative LGD code/name
        if (result.stateMatched && sel.matched_district_code) {
          const dv = String(sel.matched_district_code);
          if (Array.from(distSel.options).some(o => o.value === dv)) {
            distSel.value = dv;
            result.districtMatched = true;
            await loadMandals(dv, false);
          }
        }
        // NEVER pick an unrelated mandal! Only select when backend verified exact LGD match inside this district.
        if (result.districtMatched && sel.matched_mandal_code && hasMandals) {
          const mv = String(sel.matched_mandal_code);
          if (Array.from(mandalSel.options).some(o => o.value === mv)) {
            mandalSel.value = mv;
            result.mandalMatched = true;
            await loadVillages(mv, false);
          }
        }
        if (result.mandalMatched && sel.matched_village_code && hasVillages) {
          const vv = String(sel.matched_village_code);
          if (Array.from(villageSel.options).some(o => o.value === vv)) {
            villageSel.value = vv;
            result.villageMatched = true;
          }
        }
        if (pincodeEl && sel.pincode && !pincodeEl.value.trim()) {
          pincodeEl.value = sel.pincode;
        }
        return result;
      },
      getSelection() {
        const dObj = districts.find((d) => String(d.code || d.id) === String(distSel.value));
        const mObj = mandals.find((m) => String(m.code || m.id) === String(mandalSel.value));
        const vObj = villages.find((v) => String(v.code || v.id) === String(villageSel.value));
        return {
          country: 'India',
          state_name: stateSel.value || null,
          district_code: dObj ? (dObj.code || null) : (distSel.value || null),
          district_name: dObj ? dObj.name : null,
          mandal_code: mObj ? (mObj.code || null) : (mandalSel.value || null),
          mandal_name: mObj ? mObj.name : null,
          village_code: vObj ? (vObj.code || null) : (villageSel.value || null),
          village_name: vObj ? vObj.name : null,
          region_id: selectedRegionId ? parseInt(selectedRegionId, 10) : null,
          hasMandals,
          hasVillages,
        };
      },
    };
  }

  return { esc, formatDate, formatShortDate, statusBadge, citizenStatusBadge, priorityBadge, toast, getQueryParam, getPathId, formatBytes, engineBadge, makeBarChart, makeDoughnutChart, makeLineChart, initPasswordToggles, initCascadingLocation, normalizePersonName, validatePersonName, validateIndianMobile, validateEmailAddress, validateGmailAddress, showFieldError, attachNameValidation, attachMobileValidation, attachEmailValidation };
})();
