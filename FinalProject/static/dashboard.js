// 管理儀表板：WebSocket 即時狀態、數位分身、使用統計、待取包裹、簡訊、AI 助理
let S = null, hist = [], settingsTouched = 0, simTouched = 0;
const EVT = { pickup: ['ok', '取件'], deposit: ['accent', '寄放'], unlock: ['ok', '開門'], fail: ['warn', '輸入錯誤'],
  lockout: ['danger', '鎖定'], low_conf: ['', '字不清楚'], wake: ['accent', '有人靠近'], lock: ['', '上鎖'],
  lockout_end: ['', '解除鎖定'], setting: ['', '參數'], code_new: ['accent', '新取件碼'], code_del: ['', '作廢'],
  notify: ['accent', '簡訊'], notify_fail: ['warn', '推播失敗'], reset: ['', '重設'], finetune: ['accent', '模型更新'],
  courier_new: ['', '新外送員'], courier_del: ['', '停用外送員'] };
const LED_TEXT = { off: '熄滅', on: '恆亮（開鎖中）', fast: '快閃（輸入錯誤）', slow: '慢閃（鎖定中）' };
const esc = (t) => String(t ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;');

$('#mute').checked = localStorage.getItem('mute') === '1';
$('#mute').onchange = (e) => localStorage.setItem('mute', e.target.checked ? '1' : '0');

function srcChip(el, src) { el.className = 'chip ' + (src === 'real' ? 'ok' : 'warn'); el.textContent = src === 'real' ? '實體感測器' : '模擬值'; }
function fmt(v, n = 1) { return v == null ? '—' : v.toFixed(n); }

function render() {
  const s = S, t = s.twin, st = s.settings;
  $$('#fsm div').forEach(d => d.classList.toggle('on', d.dataset.s === s.state));
  const who = { pickup: '收件人取件', deposit: '外送員寄放', admin: '管理員遠端開鎖' }[s.opened_for] || '';
  const notes = { idle: '等超音波偵測到有人靠近。', awake: `櫃前有人，等待手寫取件碼。已錯 ${s.fails} / ${st.max_fails} 次。`,
    unlocked: `${who}，櫃門開啟中，${Math.ceil(s.remaining)} 秒後自動上鎖。`, lockout: `鎖定中，${Math.ceil(s.remaining)} 秒後解除。` };
  $('#fsmNote').textContent = notes[s.state] + `　櫃內待取 ${s.pending} 件`;
  renderSevenSeg($('#seg'), t.display);
  $('#led').classList.toggle('on', t.led);
  $('#ledLbl').textContent = '綠燈：' + LED_TEXT[t.led_mode];
  $$('#ledLegend span').forEach(e => e.classList.toggle('on', e.dataset.m === t.led_mode));
  $('#buzz').classList.toggle('on', !!t.buzzer); $('#buzz').textContent = t.buzzer ? '蜂鳴器 ♪ ' + t.buzzer : '蜂鳴器 靜音';
  $('#door').style.width = s.state === 'unlocked' ? Math.min(100, s.remaining / st.open_seconds * 100) + '%' : '0';
  $('#doorLbl').textContent = '櫃門：' + (s.state === 'unlocked' ? '已開鎖（' + who + '）' : '上鎖');
  $('#vD').textContent = fmt(s.sensors.distance);
  srcChip($('#srcD'), s.source.distance);
  $('#simD').hidden = s.source.distance !== 'sim';
  const e = $('#hwErr'); e.hidden = !s.hw_errors.length; e.textContent = s.hw_errors.join('；');
  // 參數與模擬拉桿：使用者正在拉的時候不要被伺服器的值蓋回去
  if (Date.now() - settingsTouched > 1500) $$('#settings [data-k]').forEach(i => {
    const v = st[i.dataset.k];
    if (i.type === 'checkbox') i.checked = !!v; else { i.value = v; $(`[data-v="${i.dataset.k}"]`).textContent = v; }
  });
  if (Date.now() - simTouched > 1500) { $('#sD').value = s.sim.distance; $('#vsD').textContent = s.sim.distance + ' cm'; }
  syncBuzzer(t);
}

function charts() {
  if (!S) return;
  lineChart($('#chD'), hist.slice(-300).map(p => p.distance), { min: 0, max: 200, color: css('--accent'), threshold: S.settings.wake_distance_cm });
}
setInterval(charts, 1000);
setInterval(() => { if (S) { hist.push({ ...S.sensors }); if (hist.length > 900) hist.shift(); } }, 1000);

// ---- 最近 24 小時統計
async function loadStats() {
  const k = await api('/api/stats');
  const tiles = [['寄放', k.deposits], ['取件', k.pickups], ['待取', k.pending], ['逾期', k.overdue],
    ['平均放多久', k.avg_wait_min == null ? '—' : (k.avg_wait_min < 60 ? k.avg_wait_min + ' 分' : (k.avg_wait_min / 60).toFixed(1) + ' 時')],
    ['輸入錯誤', k.fails], ['鎖定', k.lockouts], ['字不清楚', k.low_conf_rate == null ? '—' : Math.round(k.low_conf_rate * 100) + '%']];
  $('#kpis').innerHTML = tiles.map(([n, v]) => `<div class="stat"><b>${v}</b><span>${n}</span></div>`).join('');
  const busy = Object.entries(k.busy_hours).sort((a, b) => b[1] - a[1])[0];
  $('#kpiNote').textContent = (busy ? `最忙的時段：${busy[0]} 點（${busy[1]} 次）。` : '') +
    '「字不清楚」是辨識信心不足、請使用者重寫的比例，太高可以到 AI 實驗室蒐集筆跡微調。';
}
$('#statsRefresh').onclick = loadStats;
const refreshSoon = debounce(() => { loadStats(); loadCodes(); loadSms(); }, 400);

function addEvents(list, prepend) {
  const html = list.map(e => {
    const [cls, name] = EVT[e.type] || ['', e.type], d = new Date(e.ts * 1000);
    return `<div><time>${d.toTimeString().slice(0, 8)}</time><span class="chip ${cls} plain">${name}</span><span>${esc(e.detail)}</span></div>`;
  }).join('');
  $('#events').insertAdjacentHTML(prepend ? 'afterbegin' : 'beforeend', html);
}

connectWS((m) => {
  S = m.data; render();
  if (m.events) {
    addEvents(m.events.slice().reverse(), true);
    if (m.events.some(e => ['pickup', 'deposit', 'code_new', 'code_del', 'notify', 'fail', 'lockout', 'low_conf'].includes(e.type))) refreshSoon();
  }
}, (ok) => { $('#wsChip').className = 'chip ' + (ok ? 'ok' : 'danger'); $('#wsChip').textContent = ok ? 'WebSocket 已連線' : '連線中斷，重連中'; });

// ---- 操作
$('#aUnlock').onclick = () => api('/api/action', { action: 'unlock' });
$('#aReset').onclick = () => api('/api/action', { action: 'reset' });
$$('[data-beep]').forEach(b => b.onclick = () => api('/api/action', { action: b.dataset.beep }));
$$('#settings [data-k]').forEach(i => {
  const send = debounce(() => api('/api/settings', { name: i.dataset.k, value: i.type === 'checkbox' ? +i.checked : +i.value }), 200);
  i.oninput = () => { settingsTouched = Date.now(); if (i.type !== 'checkbox') $(`[data-v="${i.dataset.k}"]`).textContent = i.value; send(); };
});
const sendSim = debounce(() => api('/api/sim', { distance: +$('#sD').value }), 80);
$('#sD').oninput = (e) => { simTouched = Date.now(); $('#vsD').textContent = e.target.value + ' cm'; sendSim(); };

// ---- 待取包裹
const SRC = { courier: ['accent', '外送員'], admin: ['', '管理員'], ai: ['accent', 'AI'] };
function age(h) { return h < 1 ? Math.round(h * 60) + ' 分鐘' : h.toFixed(1) + ' 小時'; }
function showCodes(list) {
  $('#codes').innerHTML = list.length ? list.map(c => {
    const [cls, src] = SRC[c.source] || SRC.admin;
    return `<div class="${c.overdue ? 'overdue' : ''}"><span class="code">${c.code}</span>
      <span class="meta"><span>${esc(c.label) || '<span class="muted">（沒有備註）</span>'}</span>
      <small>${c.phone ? esc(c.phone) + ' · ' : ''}${c.courier ? esc(c.courier) + ' 放的 · ' : ''}放了 ${age(c.age_h)}${c.overdue ? ' · <b style="color:var(--warn)">逾期</b>' : ''}</small></span>
      <span class="chip ${cls} plain">${src}</span><button class="sm danger" data-del="${c.code}">作廢</button></div>`;
  }).join('') : '<p class="muted small">目前沒有待取的包裹。</p>';
  $$('[data-del]').forEach(b => b.onclick = async () => showCodes(await api('/api/codes/' + b.dataset.del, undefined, 'DELETE')));
}
async function loadCodes() { showCodes(await api('/api/codes')); }
$('#codeNew').onclick = async () => {
  try { showCodes(await api('/api/codes', { label: $('#codeLabel').value.trim(), phone: $('#codePhone').value.trim() })); $('#codeLabel').value = $('#codePhone').value = ''; }
  catch (e) { alert(e.message); }
};

// ---- 外送員
function showCouriers(list) {
  $('#couriers').innerHTML = list.length ? list.map(c => `<div><span class="code">${c.code}</span>
    <span style="flex:1">${esc(c.name)}</span><button class="sm danger" data-cdel="${c.code}">停用</button></div>`).join('')
    : '<p class="banner warn small">沒有任何外送員，現在沒有人能寄放包裹。</p>';
  $$('[data-cdel]').forEach(b => b.onclick = async () => {
    if (confirm(`停用代碼 ${b.dataset.cdel}？停用後這組代碼就不能開門了。`)) showCouriers(await api('/api/couriers/' + b.dataset.cdel, undefined, 'DELETE'));
  });
}
async function loadCouriers() { showCouriers(await api('/api/couriers')); }
$('#courierNew').onclick = async () => {
  try { showCouriers(await api('/api/couriers', { name: $('#courierName').value })); $('#courierName').value = ''; }
  catch (e) { alert(e.message); }
};

// ---- 簡訊
const SMS_KIND = { code: '取件碼', ai: 'AI 撰寫' };
function delivered(d) {
  if (!d) return '';
  return d === 'telegram' ? '<span class="chip ok plain">已推播 Telegram</span>' : `<span class="chip danger plain" title="${esc(d)}">推播失敗</span>`;
}
async function loadSms() {
  const list = await api('/api/notifications');
  $('#sms').innerHTML = list.length ? list.map(n => `<div><div class="to"><time>${new Date(n.ts * 1000).toTimeString().slice(0, 5)}</time>
    → ${esc(n.name)} ${esc(n.phone)}<span class="chip ${n.kind === 'ai' ? 'accent' : ''} plain">${SMS_KIND[n.kind] || n.kind}</span>${delivered(n.delivered)}</div>${esc(n.message)}</div>`).join('')
    : '<p class="muted small">還沒有寄出任何簡訊。</p>';
}

// ---- AI 助理
const chatHist = [];
function bubble(cls, text) { const d = document.createElement('div'); d.className = cls; d.textContent = text; $('#chat').append(d); $('#chat').scrollTop = 1e9; return d; }
async function ask(text) {
  if (!text) return;
  bubble('msg user', text); chatHist.push({ role: 'user', content: text });
  const wait = bubble('msg bot muted', '思考中…');
  try {
    const r = await api('/api/agent', { history: chatHist });
    wait.remove();
    for (const t of r.trace) {
      const d = document.createElement('div'); d.className = 'trace';
      d.innerHTML = `呼叫工具 <b>${t.tool}</b>(${esc(JSON.stringify(t.args))})`;
      d.title = JSON.stringify(t.result, null, 1); $('#chat').append(d);
    }
    bubble('msg bot', r.reply); if (!r.error) chatHist.push({ role: 'assistant', content: r.reply });
    if (r.trace.length) refreshSoon();
  } catch (e) { wait.textContent = e.message; }
}
$('#chatForm').onsubmit = (e) => { e.preventDefault(); const v = $('#chatIn').value.trim(); $('#chatIn').value = ''; ask(v); };
['現在取物櫃狀況如何？', '有哪些包裹還沒被領？', '幫王小明（0912345678）產生取件碼並通知他', '最近有沒有人在亂試取件碼？',
  '超過期限的包裹幫我發提醒簡訊', '辨識準不準？需要微調模型嗎？', '整理一份今天的使用報告']
  .forEach(q => { const b = document.createElement('button'); b.className = 'sm'; b.textContent = q; b.onclick = () => ask(q); $('#suggest').append(b); });

(async () => { hist = await api('/api/history'); addEvents(await api('/api/events')); loadCodes(); loadCouriers(); loadSms(); loadStats(); charts(); })();
