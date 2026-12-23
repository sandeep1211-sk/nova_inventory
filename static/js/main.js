/* NovaRace shared JS */
(function () {
  // Sidebar toggle
  const sidebar = document.getElementById('sidebar');
  const overlay = document.getElementById('sidebarOverlay');
  const toggle = document.getElementById('sidebarToggle');
  const closeBtn = document.getElementById('sidebarClose');

  function openSidebar() {
    sidebar && sidebar.classList.add('show');
    overlay && overlay.classList.add('show');
  }
  function closeSidebar() {
    sidebar && sidebar.classList.remove('show');
    overlay && overlay.classList.remove('show');
  }
  toggle && toggle.addEventListener('click', openSidebar);
  closeBtn && closeBtn.addEventListener('click', closeSidebar);
  overlay && overlay.addEventListener('click', closeSidebar);

  // Topbar date
  const dateEl = document.getElementById('topbarDate');
  if (dateEl) {
    const d = new Date();
    dateEl.textContent = d.toLocaleDateString(undefined, { weekday: 'short', year: 'numeric', month: 'short', day: 'numeric' });
  }

  // Toasts
  window.showToast = function (message, type = 'success', title) {
    const container = document.getElementById('toastContainer');
    if (!container) { alert(message); return; }
    const id = 't' + Date.now() + Math.random().toString(16).slice(2);
    const colorMap = { success: 'text-bg-success', error: 'text-bg-danger', warning: 'text-bg-warning', info: 'text-bg-dark' };
    const cls = colorMap[type] || colorMap.info;
    const safeTitle = title || (type === 'error' ? 'Error' : type === 'warning' ? 'Notice' : 'Success');
    const el = document.createElement('div');
    el.className = `toast align-items-center border-0 ${cls}`;
    el.id = id;
    el.setAttribute('role', 'alert');
    el.setAttribute('aria-live', 'assertive');
    el.setAttribute('aria-atomic', 'true');
    el.innerHTML = `
      <div class="d-flex">
        <div class="toast-body">
          <strong class="me-1">${escapeHtml(safeTitle)}:</strong> ${escapeHtml(message)}
        </div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
      </div>`;
    container.appendChild(el);
    const t = new bootstrap.Toast(el, { delay: type === 'error' ? 5000 : 3000 });
    t.show();
    el.addEventListener('hidden.bs.toast', () => el.remove());
  };

  // API helper
  window.apiFetch = async function (url, options = {}) {
    const opts = Object.assign({ headers: { 'Accept': 'application/json' } }, options);
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body !== 'string') {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(url, opts);
    const contentType = res.headers.get('content-type') || '';
    let data;
    if (contentType.includes('application/json')) {
      data = await res.json();
    } else {
      // for file downloads or errors
      if (!res.ok) {
        const text = await res.text();
        throw new Error(text || 'Request failed');
      }
      return res;
    }
    if (!res.ok) {
      const err = new Error(data.error || data.message || 'Request failed');
      err.data = data;
      err.status = res.status;
      throw err;
    }
    return data;
  };

  // Escape HTML
  window.escapeHtml = function (str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  };

  window.fmtDateTime = function (value) {
    if (!value) return '<span class="muted">-</span>';
    // keep as-is but make it nicer if ISO-like
    const s = String(value);
    // if already has space date time, show nicely
    return escapeHtml(s);
  };

  window.fmtDate = function (value) {
    if (!value) return '<span class="muted">-</span>';
    return escapeHtml(String(value));
  };

  window.statusBadge = function (status) {
    const s = (status || '').trim();
    const map = {
      'Available': 'available',
      'At Event': 'at-event',
      'Reserved': 'reserved',
      'Under Maintenance': 'maintenance',
      'Damaged': 'damaged',
      'Missing': 'missing',
      'Upcoming': 'upcoming',
      'Ongoing': 'ongoing',
      'Completed': 'completed',
      'Issued': 'issued',
      'Returned': 'returned'
    };
    const cls = map[s] || 'missing';
    return `<span class="badge-status ${cls}">${escapeHtml(s || 'Unknown')}</span>`;
  };

  window.setLoading = function (btn, loading, loadingText) {
    if (!btn) return;
    if (loading) {
      btn.dataset.originalHtml = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner-border spinner-inline me-2" role="status" aria-hidden="true"></span>${escapeHtml(loadingText || 'Processing...')}`;
    } else {
      btn.disabled = false;
      if (btn.dataset.originalHtml) btn.innerHTML = btn.dataset.originalHtml;
    }
  };

  // Simple debounce
  window.debounce = function (fn, delay) {
    let t;
    return function (...args) {
      clearTimeout(t);
      t = setTimeout(() => fn.apply(this, args), delay);
    };
  };

  // Play beep (Web Audio)
  window.playBeep = function (type = 'success') {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.type = 'sine';
      osc.frequency.value = type === 'error' ? 220 : 880;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + (type === 'error' ? 0.25 : 0.15));
      osc.start();
      osc.stop(ctx.currentTime + (type === 'error' ? 0.28 : 0.18));
      osc.onended = () => { try { ctx.close(); } catch (e) {} };
    } catch (e) {
      // ignore audio errors
    }
  };
})();
