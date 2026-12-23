async function loadDashboard() {
  try {
    const data = await apiFetch('/api/dashboard');
    const t = data.totals || {};
    setText('statTotal', t.total_devices || 0);
    setText('statAvailable', t.available_devices || 0);
    setText('statAtEvent', t.at_event_devices || 0);
    setText('statReserved', t.reserved_devices || 0);
    setText('statMaintenance', t.maintenance_devices || 0);
    setText('statDamaged', t.damaged_devices || 0);
    setText('statMissing', t.missing_devices || 0);
    setText('statEvents', t.active_events || 0);

    renderRunningEvents(data.running_events || []);
    renderRecentReturns(data.recently_returned || []);
    renderMovements(data.recent_movements || []);
    renderCharts(t, data.category_dist || [], data.event_allocation || []);
  } catch (err) {
    console.error(err);
    showToast(err.message || 'Failed to load dashboard', 'error');
  }
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function renderRunningEvents(rows) {
  const tbody = document.getElementById('runningEventsBody');
  if (!rows.length) {
    tbody.innerHTML = '<tr class="empty-row"><td colspan="5">No active events found. <a href="/events">Create an event</a>.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(r => `
    <tr>
      <td>
        <div class="fw-700">${escapeHtml(r.event_name)}</div>
        <div class="muted" style="font-size:12px;">${escapeHtml(r.event_id || '')}</div>
      </td>
      <td>${fmtDate(r.event_date)}</td>
      <td>${statusBadge(r.status)}</td>
      <td><span class="fw-700">${r.issued_count || 0}</span></td>
      <td>${r.returned_count || 0}</td>
    </tr>
  `).join('');
}

function renderRecentReturns(rows) {
  const tbody = document.getElementById('recentReturnsBody');
  if (!rows.length) {
    tbody.innerHTML = '<tr class="empty-row"><td colspan="4">No returns recorded yet.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(r => `
    <tr>
      <td>
        <div class="fw-700">${escapeHtml(r.device_name || '')}</div>
        <div class="muted" style="font-size:12px;">${escapeHtml(r.device_code || '')} · ${escapeHtml(r.qr_code || '')}</div>
      </td>
      <td>${escapeHtml(r.event_name || '')}</td>
      <td>${fmtDateTime(r.return_date)}</td>
      <td>${statusBadge('Returned')}</td>
    </tr>
  `).join('');
}

function renderMovements(rows) {
  const tbody = document.getElementById('movementsBody');
  if (!rows.length) {
    tbody.innerHTML = '<tr class="empty-row"><td colspan="8">No movement history yet. Scans will appear here.</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(r => `
    <tr>
      <td>${fmtDateTime(r.transaction_timestamp)}</td>
      <td>${statusBadge(r.transaction_type === 'OUTWARD' ? 'Issued' : 'Returned')}</td>
      <td>
        <div class="fw-700">${escapeHtml(r.device_name || '')}</div>
        <div class="muted" style="font-size:12px;">${escapeHtml(r.device_code || '')}</div>
      </td>
      <td><code class="inline">${escapeHtml(r.qr_code || '')}</code></td>
      <td>${escapeHtml(r.event_name || '-')}</td>
      <td>${escapeHtml(r.previous_status || '-')} → <span class="fw-700">${escapeHtml(r.new_status || '-')}</span></td>
      <td>${escapeHtml(r.branch_name || '-')}</td>
      <td>${escapeHtml(r.operator_name || '-')}</td>
    </tr>
  `).join('');
}

let charts = {};
function renderCharts(totals, categories, eventAlloc) {
  // Availability donut
  const availCtx = document.getElementById('availabilityChart');
  if (availCtx) {
    const data = [
      totals.available_devices || 0,
      totals.at_event_devices || 0,
      totals.reserved_devices || 0,
      totals.maintenance_devices || 0,
      totals.damaged_devices || 0,
      totals.missing_devices || 0
    ];
    if (charts.avail) charts.avail.destroy();
    charts.avail = new Chart(availCtx, {
      type: 'doughnut',
      data: {
        labels: ['Available', 'At Event', 'Reserved', 'Maintenance', 'Damaged', 'Missing'],
        datasets: [{
          data,
          backgroundColor: ['#1f9d63', '#f5c400', '#5b7cfa', '#f08a24', '#dc3545', '#8a9099'],
          borderWidth: 0,
          hoverOffset: 4
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, usePointStyle: true } } },
        cutout: '65%'
      }
    });
  }

  // Category bar
  const catCtx = document.getElementById('categoryChart');
  if (catCtx) {
    const labels = categories.map(c => c.category);
    const values = categories.map(c => c.count);
    if (charts.cat) charts.cat.destroy();
    charts.cat = new Chart(catCtx, {
      type: 'bar',
      data: {
        labels: labels.length ? labels : ['No data'],
        datasets: [{
          label: 'Devices',
          data: values.length ? values : [0],
          backgroundColor: '#f5c400',
          borderRadius: 6,
          maxBarThickness: 48
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#eef0f3' } },
          x: { grid: { display: false } }
        }
      }
    });
  }

  // Event allocation stacked/grouped bar
  const evCtx = document.getElementById('eventChart');
  if (evCtx) {
    const labels = eventAlloc.map(e => e.event_name.length > 16 ? e.event_name.slice(0, 16) + '…' : e.event_name);
    const issued = eventAlloc.map(e => e.issued || 0);
    const returned = eventAlloc.map(e => e.returned || 0);
    if (charts.ev) charts.ev.destroy();
    charts.ev = new Chart(evCtx, {
      type: 'bar',
      data: {
        labels: labels.length ? labels : ['No data'],
        datasets: [
          { label: 'Issued (Pending)', data: issued.length ? issued : [0], backgroundColor: '#f5c400', borderRadius: 5, maxBarThickness: 40 },
          { label: 'Returned', data: returned.length ? returned : [0], backgroundColor: '#1f9d63', borderRadius: 5, maxBarThickness: 40 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, usePointStyle: true } } },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#eef0f3' } },
          x: { grid: { display: false } }
        }
      }
    });
  }
}

document.addEventListener('DOMContentLoaded', loadDashboard);
