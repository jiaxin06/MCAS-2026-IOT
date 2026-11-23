// 取件頁：寫 4 位數 → 即時預覽辨識結果 → 送出 → 樹莓派決定要不要開鎖
// 「寄放包裹」模式：外送員填收件人 + 手寫外送員代碼 → 開門放包裹 → 關門時系統自動產生取件碼並通知收件人
let threshold = 0.8, state = null, busy = false, mode = 'pickup', lastNotice = 0;
const pad = new DrawPad($('#pad'), { lineWidth: 8, onChange: debounce(preview, 220) });
pad.lineWidth = Math.max(6, Math.min(12, pad.h * 0.05));   // 筆畫粗細跟著畫布大小走

const MODE = {
  pickup: { ghost: '用手指在這裡寫下 4 位數取件碼', send: '送出取件碼', api: '/api/pickup' },
  deposit: { ghost: '寫下 4 位數外送員代碼', send: '開門寄放', api: '/api/deposit' },
};

function renderSlots(digits) {
  $('#slots').innerHTML = [0, 1, 2, 3].map(i => {
    const d = digits[i];
    if (!d) return '<div class="slot"><div class="d muted">·</div><div class="bar"><i style="width:0"></i></div><div class="c">&nbsp;</div></div>';
    const low = d.conf < threshold;
    return `<div class="slot ${low ? 'low' : ''}"><div class="d">${d.digit}</div><div class="bar"><i style="width:${d.conf * 100}%"></i></div><div class="c">${low ? '不太確定 ' : ''}${Math.round(d.conf * 100)}%</div></div>`;
  }).join('');
}
renderSlots([]);

function showResult(kind, text) {
  const el = $('#result'); el.hidden = !text; el.className = 'banner ' + kind; el.textContent = text || '';
}

function setMode(m) {
  mode = m;
  $$('.mode-ctl button').forEach(b => { b.classList.toggle('on', b.dataset.mode === m); b.setAttribute('aria-selected', b.dataset.mode === m); });
  $('#depositForm').hidden = m !== 'deposit';
  $('#ghost').firstChild.textContent = MODE[m].ghost;
  $('#send').textContent = MODE[m].send;
  pad.clear(); showResult('', '');
  if (state) renderState();
}
$$('.mode-ctl button').forEach(b => b.onclick = () => setMode(b.dataset.mode));

async function preview() {
  $('#ghost').hidden = !pad.empty;
  $('#send').disabled = pad.empty || busy;
  if (pad.empty) { renderSlots([]); showResult('', ''); return; }
  const { image, scale } = pad.export();
  try {
    const r = await api('/api/recognize', { image, mode: 'code' });
    renderSlots(r.digits);
    pad.showBoxes(r.digits.map(d => ({ box: d.box, label: String(d.digit), ok: d.conf >= threshold })), scale);
    if (r.digits.length > 4) showResult('warn', `我看到 ${r.digits.length} 個數字，只要寫 4 個，是不是有筆畫斷開了？`);
    else showResult('', '');
  } catch (e) { showResult('danger', e.message); }
}

function resetPad() { pad.strokes = []; pad.overlay = null; pad.draw(); $('#ghost').hidden = false; renderSlots([]); $('#send').disabled = true; }

$('#clear').onclick = () => pad.clear();
$('#undo').onclick = () => pad.undo();
$('#send').onclick = async () => {
  busy = true; $('#send').disabled = true; $('#send').textContent = '辨識中…';
  try {
    const { image, scale } = pad.export();
    const body = mode === 'deposit' ? { image, name: $('#rName').value, phone: $('#rPhone').value } : { image };
    const r = await api(MODE[mode].api, body);
    threshold = r.threshold;
    renderSlots(r.digits || []);
    if (r.digits) pad.showBoxes(r.digits.map(d => ({ box: d.box, label: String(d.digit), ok: d.conf >= threshold })), scale);
    const soft = ['low_conf', 'length', 'no_presence', 'form', 'courier'];
    showResult(r.ok ? 'ok' : (soft.includes(r.reason) ? 'warn' : 'danger'), r.message);
    if (r.ok && mode === 'deposit') { $('#rName').value = ''; $('#rPhone').value = ''; }
    if (r.ok || r.reason === 'wrong' || r.reason === 'lockout') setTimeout(resetPad, 1600);
  } catch (e) { showResult('danger', e.message); }
  busy = false; $('#send').textContent = MODE[mode].send; $('#send').disabled = pad.empty;
};

$('#simBtn').onclick = () => api('/api/sim', { distance: state && state.presence ? 150 : 30 });
$('#closeBtn').onclick = () => api('/api/close', {});

const HINTS = {
  pickup: { idle: '走到取物櫃前面，螢幕就會亮起來', awake: '在下面寫下你的 4 位數取件碼' },
  deposit: { idle: '走到取物櫃前面，螢幕就會亮起來', awake: '填好收件人，再手寫外送員代碼' },
  unlocked: { pickup: '櫃門已開，請取出物品', deposit: '櫃門已開，請放入包裹後關門', admin: '管理員遠端開鎖中' },
  lockout: '錯誤次數太多，請稍等一下',
};
function renderState() {
  const s = state, dep = s.state === 'unlocked' && s.opened_for === 'deposit';
  $('#orb').className = 'orb ' + s.state + (dep ? ' deposit' : '');
  $('#orb').textContent = { idle: '◎', awake: '✎', unlocked: dep ? '⇣' : '✓', lockout: '✕' }[s.state];
  let text = STATE_TEXT[s.state];
  if (s.state === 'awake' && mode === 'deposit') text = '請輸入外送員代碼';
  if (dep) text = '請放入包裹';
  if (s.state === 'lockout') text += `（${Math.ceil(s.remaining)} 秒）`;
  $('#stateText').textContent = text;
  let hint = s.state === 'unlocked' ? HINTS.unlocked[s.opened_for] || HINTS.unlocked.pickup
    : s.state === 'lockout' ? HINTS.lockout : HINTS[mode][s.state];
  if (s.state === 'idle' && !s.settings.require_presence) hint = HINTS[mode].awake;
  $('#stateHint').textContent = hint;
  $('#simBar').hidden = s.source.distance !== 'sim';
  $('#simBtn').textContent = s.presence ? '模擬離開' : '模擬走到櫃前';
  $('#openBox').hidden = s.state !== 'unlocked';
  $('#closeBtn').textContent = dep ? '包裹放好了，關門' : '我好了，關門';
  if (s.state === 'unlocked') $('#cd').firstElementChild.style.width = Math.min(100, s.remaining / s.settings.open_seconds * 100) + '%';
  // 寄放完成、關門那一刻：顯示「已通知收件人」
  if (s.notice && s.notice.ts > lastNotice) { showResult('ok', s.notice.text); lastNotice = s.notice.ts; }
}
connectWS((m) => {
  state = m.data; threshold = state.settings.conf_threshold;
  if (!lastNotice) lastNotice = state.notice ? state.notice.ts : 1;   // 剛打開頁面時不要顯示舊通知
  renderState();
  syncBuzzer(state.twin);
}, (ok) => { if (!ok) { $('#stateText').textContent = '連線中斷'; $('#stateHint').textContent = '正在重新連線…'; } });

if (location.hash === '#deposit') setMode('deposit');
