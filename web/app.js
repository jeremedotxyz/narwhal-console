const $ = s => document.querySelector(s);
const fmt = new Intl.NumberFormat('en-US');

const PARAM_IDS = {
  range_max_m: 'p-range-max', range_min_m: 'p-range-min', rep_rate_hz: 'p-rep-rate',
  scan_rate_dps: 'p-scan-rate', field_of_regard_deg: 'p-for', tilt_deg: 'p-tilt',
  pulse_energy: 'p-energy',
};
const UNITS = {
  range_max_m: v => `${v} m`, range_min_m: v => `${v} m`, rep_rate_hz: v => `${fmt.format(v)} Hz`,
  scan_rate_dps: v => `${v}°/s`, field_of_regard_deg: v => `${v}°`, tilt_deg: v => `${v}°`,
  pulse_energy: v => `${v}`,
};

let view = 'fan';
let points = [];
let rateHistory = [];
let lastStatus = null;
let toastTimer;

function toast(msg, isError = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.toggle('error', isError);
  t.classList.add('visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('visible'), 6000);
}

async function api(path, body) {
  const opt = body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {};
  const res = await fetch(path, opt);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function sendCommand(command, params) {
  try {
    const r = await api('/api/command', { command, params });
    toast(`${command} → ${r.state}${r.emitting ? ' / emitting' : ''}`);
    pollStatus();
  } catch (e) {
    toast(e.message, true);
    pollStatus();
  }
}

/* ---------- status rendering ---------- */

function setText(id, v) { const el = $(id); if (el && el.textContent !== String(v)) el.textContent = v; }

function renderStatus(s) {
  lastStatus = s;
  setText('#scanner-id', s.link.scanner_id);
  setText('#scanner-fw', `fw ${s.link.firmware}`);
  setText('#link-mode', s.link.mode);
  setText('#t-state', s.state + (s.emitting ? ' · EMIT' : ''));
  setText('#t-uptime', `${Math.floor(s.link.uptime_s / 60)}m ${Math.round(s.link.uptime_s % 60)}s`);
  setText('#t-temp', `${s.link.die_temp_c.toFixed(1)} °C`);
  setText('#t-volt', `${s.link.supply_v.toFixed(1)} V`);
  setText('#t-mirror', `${s.link.mirror_temp_c.toFixed(1)} °C`);

  setText('#m-state', s.state);
  setText('#m-emitting', s.emitting ? 'emission ON' : 'emission off');
  setText('#c-points', fmt.format(s.counters.points_emitted));
  setText('#c-packets', fmt.format(s.counters.packets_sent));
  setText('#c-lines', fmt.format(s.counters.scan_lines));
  setText('#c-accepted', fmt.format(s.counters.commands_accepted));
  setText('#c-rejected', fmt.format(s.counters.commands_rejected));

  // Sync sliders to authoritative params, unless the user is dragging one.
  for (const [key, id] of Object.entries(PARAM_IDS)) {
    const el = $(id);
    if (el && document.activeElement !== el) {
      el.value = s.params[key];
      const out = $('#v-' + id.slice(2));
      if (out) out.textContent = UNITS[key](s.params[key]);
    }
  }

  // Command interlocks.
  const st = s.state;
  $('#cmd-arm').disabled = st !== 'SAFE';
  $('#cmd-disarm').disabled = st === 'SAFE';
  $('#cmd-scan').disabled = st !== 'ARMED';
  $('#cmd-stop').disabled = !(st === 'SCANNING' || s.emitting);
  $('#cmd-record').disabled = st === 'SAFE';
  $('#cmd-record').classList.toggle('on', s.recording);
  $('#cmd-record').textContent = s.recording ? '■ Stop recording' : '● Record mission';
  $('#mission-hint').textContent =
    st === 'SAFE' ? 'Scanner is safed. Arm to enable emission controls.' :
    st === 'ARMED' ? 'Armed. Start scan to emit and steer the beam.' :
    'Scanning. Stop scan to park emission.';

  renderEvents(s.events || []);
}

function renderLive(l) {
  setText('#m-pps', fmt.format(Math.round(l.points_per_s)));
  setText('#m-ppkt', l.packets_per_s.toFixed(1));
  setText('#m-lines', fmt.format(l.scan_lines));
  setText('#m-seq', `seq ${fmt.format(l.sequence)}`);
  setText('#status', l.emitting
    ? `Emitting · mirror ${l.mirror_angle_deg.toFixed(1)}° · ${fmt.format(Math.round(l.points_per_s))} pts/s`
    : 'Standing by — no emission');
  rateHistory.push(l.points_per_s);
  if (rateHistory.length > 240) rateHistory.shift();
}

function renderEvents(events) {
  const ol = $('#event-log');
  ol.innerHTML = '';
  for (const e of events.slice(-30).reverse()) {
    const li = document.createElement('li');
    const t = new Date(e.t * 1000).toLocaleTimeString();
    li.innerHTML = `<span class="t">${t}</span><span class="kind ${e.kind}">${e.kind}</span><span></span>`;
    li.lastElementChild.textContent = e.message;
    ol.appendChild(li);
  }
}

/* ---------- point fetch + canvas ---------- */

async function pollPoints() {
  try {
    const d = await api('/api/points?n=1500');
    points = d.points;
    setText('#point-count', `${fmt.format(points.length)} buffered returns`);
  } catch { /* keep last frame */ }
  draw();
}

function draw() {
  const cv = $('#scope');
  const ctx = cv.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== w * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const p = lastStatus ? lastStatus.params : null;
  const cx = w / 2, cy = view === 'rate' ? h - 30 : h * 0.52;

  if (view === 'rate') { drawRate(ctx, w, h); return; }

  // Grid rings for fan view.
  if (view === 'fan' && p) {
    const maxR = p.range_max_m;
    ctx.strokeStyle = '#22384a'; ctx.lineWidth = 1;
    for (const f of [0.25, 0.5, 0.75, 1]) {
      ctx.beginPath();
      ctx.ellipse(cx, cy, (w * 0.42) * f, (h * 0.4) * f, 0, Math.PI, 2 * Math.PI);
      ctx.stroke();
    }
    // Field-of-regard wedge edges.
    const half = p.field_of_regard_deg / 2 * Math.PI / 180;
    ctx.strokeStyle = '#3a5a6e';
    for (const s of [-1, 1]) {
      ctx.beginPath(); ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.sin(s * half) * w * 0.45, cy - Math.cos(s * half) * h * 0.42);
      ctx.stroke();
    }
  }

  const maxRange = p ? p.range_max_m : 30;
  for (const pt of points) {
    const r = Math.hypot(pt.x, pt.z);
    if (view === 'fan') {
      const ang = Math.atan2(pt.x, pt.z);           // rad from boresight
      const nx = cx + Math.sin(ang) * (r / maxRange) * w * 0.44;
      const ny = cy - Math.cos(ang) * (r / maxRange) * h * 0.40;
      plot(ctx, nx, ny, pt);
    } else {
      // Plan: X right, Z "up" on screen (forward = up).
      const nx = cx + (pt.x / maxRange) * w * 0.44;
      const ny = cy - (pt.z / maxRange) * h * 0.40;
      plot(ctx, nx, ny, pt);
    }
  }

  // Sensor origin marker.
  ctx.fillStyle = '#8ddcc2';
  ctx.beginPath(); ctx.arc(cx, cy, 3, 0, 7); ctx.fill();
}

function plot(ctx, x, y, pt) {
  if (x < -4 || y < -4 || x > ctx.canvas.clientWidth + 4 || y > ctx.canvas.clientHeight + 4) return;
  const hot = (pt.q & 0x20) ? '#8ddcc2' : '#5aa7b8';   // simulated vs flagged
  ctx.fillStyle = hot;
  ctx.fillRect(x - 0.75, y - 0.75, 1.5, 1.5);
}

function drawRate(ctx, w, h) {
  const hist = rateHistory;
  if (hist.length < 2) {
    ctx.fillStyle = '#67899c'; ctx.font = '10px ui-monospace,monospace';
    ctx.fillText('Collecting rate history…', 20, 30);
    return;
  }
  const max = Math.max(...hist, 1);
  ctx.strokeStyle = '#8ddcc2'; ctx.lineWidth = 1.5; ctx.beginPath();
  hist.forEach((v, i) => {
    const x = 10 + (i / (hist.length - 1)) * (w - 20);
    const y = h - 26 - (v / max) * (h - 60);
    i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  });
  ctx.stroke();
  ctx.fillStyle = '#7a99aa'; ctx.font = '8px ui-monospace,monospace';
  ctx.fillText(`${fmt.format(Math.round(max))} pts/s peak`, 12, 18);
}

/* ---------- wiring ---------- */

function bindCommands() {
  $('#cmd-arm').onclick = () => sendCommand('arm');
  $('#cmd-disarm').onclick = () => sendCommand('disarm');
  $('#cmd-scan').onclick = () => sendCommand('start_scan');
  $('#cmd-stop').onclick = () => sendCommand('stop_scan');
  $('#cmd-record').onclick = () =>
    sendCommand(lastStatus && lastStatus.recording ? 'record_stop' : 'record_start');

  for (const [key, id] of Object.entries(PARAM_IDS)) {
    const el = $('#' + id);
    const out = $('#v-' + id.slice(2));
    el.addEventListener('input', () => { out.textContent = UNITS[key](+el.value); });
  }
  $('#apply-params').onclick = () => {
    const params = {};
    for (const [key, id] of Object.entries(PARAM_IDS)) params[key] = +$('#' + id).value;
    sendCommand('set_params', params);
  };

  document.querySelectorAll('.view-tabs button').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.view-tabs button').forEach(b => b.setAttribute('aria-selected', b === btn));
      view = btn.dataset.view;
      $('#view-title').textContent = { fan: 'FAN VIEW', plan: 'PLAN VIEW', rate: 'RATE HISTORY' }[view];
      $('#view-subtitle').textContent = {
        fan: 'angle vs range · simulated returns',
        plan: 'X/Z plane · metres',
        rate: 'points per second · rolling',
      }[view];
      draw();
    };
  });

  window.addEventListener('resize', draw);
}

async function pollStatus() {
  try {
    const s = await api('/api/status');
    renderStatus(s);
    $('#conn-badge').textContent = 'LINK OK · SIM';
    $('#conn-badge').classList.remove('down');
  } catch {
    $('#conn-badge').textContent = 'LINK LOST';
    $('#conn-badge').classList.add('down');
    setText('#status', 'Console cannot reach the scanner service.');
  }
}

async function pollLive() {
  try { renderLive(await api('/api/live')); } catch { /* transient */ }
}

bindCommands();
pollStatus();
pollLive();
pollPoints();
setInterval(pollStatus, 1000);
setInterval(pollLive, 500);
setInterval(pollPoints, 1000);
