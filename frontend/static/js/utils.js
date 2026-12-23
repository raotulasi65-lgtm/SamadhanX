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

    function setLoading(busy, msg = 'Loading location data…') {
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
      errorEl.innerHTML = `<span>${esc(msg)}</span> <button type="button" class="btn btn-outline btn-sm" id="smx-loc-retry" style="margin-left:0.5rem;">Retry</button>`;
      errorEl.classList.remove('hidden');
      const retry = errorEl.querySelector('#smx-loc-retry');
      if (retry) retry.addEventListener('click', () => loadStates(true));
    }

    function updateBadge(regionId) {
      selectedRegionId = regionId || null;
      if (!badgeEl) return;
      const reg = regionId ? regionsById[String(regionId)] : null;
      if (reg) {
        badgeEl.textContent = `Primary Region: ${reg.name}`;
        badgeEl.className = 'badge badge-navy';
        badgeEl.classList.remove('hidden');
      } else {
        badgeEl.textContent = 'Select State & District';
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
      setLoading(true, 'Loading states…');
      resetSelect(stateSel, 'Loading states…', true);
      resetSelect(distSel, 'Select state first', true);
      resetSelect(mandalSel, 'Select district first', true);
      resetSelect(villageSel, 'Select mandal first', true);
      mandalSel.required = true;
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
        stateSel.innerHTML = '<option value="">Select State</option>' +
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
      resetSelect(distSel, 'Loading districts…', true);
      resetSelect(mandalSel, 'Select district first', true);
      resetSelect(villageSel, 'Select mandal first', true);
      hasMandals = false;
      hasVillages = false;
      updateBadge(null);
      if (!stateName) {
        resetSelect(distSel, 'Select state first', true);
        return;
      }
      setLoading(true, `Loading districts for ${stateName}…`);
      try {
        districts = await SMX_API.get(`/api/locations/districts?state=${encodeURIComponent(stateName)}`);
        if (!Array.isArray(districts) || !districts.length) {
          resetSelect(distSel, 'No districts available for this state', true);
          showError(`No districts are configured for ${stateName}.`);
          return;
        }
        distSel.innerHTML = '<option value="">Select District</option>' +
          districts.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join('');
        distSel.disabled = false;

        if (applyInitial && initial.district_id) {
          const match = districts.find((d) => String(d.id) === String(initial.district_id));
          if (match) {
            distSel.value = String(match.id);
            updateBadge(match.region_id);
            await loadMandals(match.id, true);
          }
        }
      } catch {
        resetSelect(distSel, 'Unable to load districts', true);
        showError('Could not load districts. Please retry.');
      } finally {
        setLoading(false);
      }
    }

    async function loadMandals(districtId, applyInitial = false) {
      showError('');
      resetSelect(mandalSel, 'Loading mandals…', true);
      resetSelect(villageSel, 'Select mandal first', true);
      hasMandals = false;
      hasVillages = false;
      if (!districtId) {
        resetSelect(mandalSel, 'Select district first', true);
        updateBadge(null);
        return;
      }
      const distObj = districts.find((d) => String(d.id) === String(districtId));
      updateBadge(distObj ? distObj.region_id : initial.region_id);
      setLoading(true, 'Loading mandals / municipalities…');
      try {
        mandals = await SMX_API.get(`/api/locations/mandals?district_id=${encodeURIComponent(districtId)}`);
        if (!Array.isArray(mandals) || !mandals.length) {
          hasMandals = false;
          mandalSel.required = false;
          resetSelect(mandalSel, 'Not applicable for this district', true);
          resetSelect(villageSel, 'Not applicable', true);
          villageSel.required = false;
          return;
        }
        hasMandals = true;
        mandalSel.required = true;
        mandalSel.innerHTML = '<option value="">Select Mandal / Municipality</option>' +
          mandals.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join('');
        mandalSel.disabled = false;

        if (applyInitial && initial.mandal_id) {
          const match = mandals.find((m) => String(m.id) === String(initial.mandal_id));
          if (match) {
            mandalSel.value = String(match.id);
            await loadVillages(match.id, true);
          }
        }
      } catch {
        resetSelect(mandalSel, 'Unable to load mandals', true);
        showError('Could not load mandals/municipalities. Please retry.');
      } finally {
        setLoading(false);
      }
    }

    async function loadVillages(mandalId, applyInitial = false) {
      showError('');
      resetSelect(villageSel, 'Loading localities…', true);
      hasVillages = false;
      villageSel.required = false;
      if (!mandalId) {
        resetSelect(villageSel, 'Select mandal first', true);
        return;
      }
      setLoading(true, 'Loading villages / localities…');
      try {
        villages = await SMX_API.get(`/api/locations/villages?mandal_id=${encodeURIComponent(mandalId)}`);
        if (!Array.isArray(villages) || !villages.length) {
          hasVillages = false;
          villageSel.required = false;
          resetSelect(villageSel, 'Optional — enter street/area below', true);
          return;
        }
        hasVillages = true;
        villageSel.required = true;
        villageSel.innerHTML = '<option value="">Select Village / Locality</option>' +
          villages.map((v) => `<option value="${v.id}">${esc(v.name)}${v.pincode ? ' (' + esc(v.pincode) + ')' : ''}</option>`).join('');
        villageSel.disabled = false;

        if (applyInitial && initial.village_id) {
          const match = villages.find((v) => String(v.id) === String(initial.village_id));
          if (match) villageSel.value = String(match.id);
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
      const vObj = villages.find((v) => String(v.id) === String(villageSel.value));
      if (vObj && vObj.pincode) pincodeEl.value = vObj.pincode;
    });

    const ready = loadStates(false);

    return {
      ready,
      reload: () => loadStates(false),
      getSelection() {
        return {
          state_name: stateSel.value || null,
          district_id: distSel.value ? parseInt(distSel.value, 10) : null,
          mandal_id: mandalSel.value ? parseInt(mandalSel.value, 10) : null,
          village_id: villageSel.value ? parseInt(villageSel.value, 10) : null,
          region_id: selectedRegionId ? parseInt(selectedRegionId, 10) : null,
          hasMandals,
          hasVillages,
        };
      },
    };
  }

  return { esc, formatDate, formatShortDate, statusBadge, citizenStatusBadge, priorityBadge, toast, getQueryParam, getPathId, formatBytes, engineBadge, makeBarChart, makeDoughnutChart, makeLineChart, initPasswordToggles, initCascadingLocation };
})();
