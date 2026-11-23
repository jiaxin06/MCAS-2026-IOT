// 模擬收件人手機：輸入電話 → 每 2 秒抓一次傳給這支電話的簡訊
const esc = (t) => String(t ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;');
let phone = '', seen = 0, timer = null;
try { phone = localStorage.getItem('phone') || ''; } catch (e) { /* 無痕模式 */ }

function tick() { $('#clock').textContent = new Date().toTimeString().slice(0, 5); }
setInterval(tick, 10000); tick();

// 把簡訊裡的 4 位數取件碼放大，方便看
function fmt(msg, code) {
  const html = esc(msg);
  return code ? html.replace(new RegExp(`取件碼\\s*${code}`), `取件碼 <b class="sms-code">${code}</b>`) : html;
}

async function load() {
  if (!phone) return;
  try {
    const list = await api('/api/inbox?phone=' + encodeURIComponent(phone));
    const newest = list.length ? list[0].ts : 0;
    $('#inbox').innerHTML = list.length ? list.slice().reverse().map(m => `
      <div class="bubble ${m.ts > seen && seen ? 'new' : ''}">
        <div>${fmt(m.message, m.code)}</div>
        <div class="meta"><time>${new Date(m.ts * 1000).toLocaleString('zh-TW', { hour12: false, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</time>
          ${m.picked_up ? '<span class="chip ok plain">已取件</span>' : (m.code ? '<span class="chip accent plain">待取</span>' : '')}</div>
      </div>`).join('') : '<p class="muted small center">這支電話還沒收到任何簡訊。<br>請外送員在取件頁「寄放包裹」時填這支電話。</p>';
    if (seen && newest > seen && navigator.vibrate) navigator.vibrate(200);
    if (newest > seen) { seen = newest; $('#inbox').scrollTop = 1e9; }
  } catch (e) {
    $('#inbox').innerHTML = `<p class="banner warn small">${esc(e.message)}</p>`;
  }
}

function start(p) {
  phone = p.replace(/\D/g, ''); seen = 0;
  try { localStorage.setItem('phone', phone); } catch (e) { /* 無痕模式 */ }
  $('#phoneNo').value = phone;
  $('#who').textContent = phone ? phone.slice(0, 4) + '…' + phone.slice(-3) : '—';
  clearInterval(timer); load(); timer = setInterval(load, 2000);
}

$('#phoneForm').onsubmit = (e) => { e.preventDefault(); start($('#phoneNo').value); };
const q = new URLSearchParams(location.search).get('p');
if (q || phone) start(q || phone);
