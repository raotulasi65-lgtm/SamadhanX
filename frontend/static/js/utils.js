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

  return { esc, formatDate, formatShortDate, statusBadge, citizenStatusBadge, priorityBadge, toast, getQueryParam, getPathId, formatBytes, engineBadge, makeBarChart, makeDoughnutChart, makeLineChart };
})();
