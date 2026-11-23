// 三個頁面共用的小工具：API、WebSocket、手寫板、七段顯示器、折線圖、虛擬蜂鳴器
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

async function api(path, body, method) {
  const opt = { method: method || (body !== undefined ? 'POST' : 'GET'), headers: {} };
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({ error: '伺服器沒有回應' }));
  if (!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
  return data;
}

function debounce(fn, ms) {
  let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// ---------------------------------------------------------------- WebSocket（斷線自動重連）
function connectWS(onMsg, onStatus) {
  let ws, alive = false;
  const open = () => {
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    ws.onopen = () => { alive = true; onStatus && onStatus(true); };
    ws.onmessage = (e) => onMsg(JSON.parse(e.data));
    ws.onclose = () => { if (alive) onStatus && onStatus(false); alive = false; setTimeout(open, 1500); };
    ws.onerror = () => ws.close();
  };
  open();
}

// ---------------------------------------------------------------- 手寫板
// 筆畫以「向量」保存，所以可以隨時改粗細重畫；送給模型時轉成黑底白字。
class DrawPad {
  constructor(canvas, { lineWidth = 14, onChange = null } = {}) {
    this.c = canvas; this.ctx = canvas.getContext('2d');
    this.strokes = []; this.cur = null; this.lineWidth = lineWidth; this.onChange = onChange;
    this.overlay = null;
    canvas.style.touchAction = 'none';
    canvas.addEventListener('pointerdown', (e) => { canvas.setPointerCapture(e.pointerId); this.cur = [this.pos(e)]; this.strokes.push(this.cur); this.overlay = null; this.draw(); });
    canvas.addEventListener('pointermove', (e) => { if (!this.cur) return; this.cur.push(this.pos(e)); this.draw(); });
    const end = () => { if (!this.cur) return; this.cur = null; this.onChange && this.onChange(); };
    canvas.addEventListener('pointerup', end); canvas.addEventListener('pointercancel', end);
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }
  pos(e) { const r = this.c.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
  resize() {
    const r = this.c.getBoundingClientRect(), d = window.devicePixelRatio || 1;
    if (!r.width) return;
    // 版面寬度改變時，把既有筆畫等比例縮放，字不會跑掉
    if (this.w && this.w !== r.width) { const k = r.width / this.w; this.strokes.forEach(s => s.forEach(p => { p.x *= k; p.y *= k; })); }
    this.w = r.width; this.h = r.height;
    this.c.width = r.width * d; this.c.height = r.height * d;
    this.draw();
  }
  get empty() { return this.strokes.length === 0; }
  clear() { this.strokes = []; this.overlay = null; this.draw(); this.onChange && this.onChange(); }
  undo() { this.strokes.pop(); this.overlay = null; this.draw(); this.onChange && this.onChange(); }
  paint(ctx, color, scale) {
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = color; ctx.fillStyle = color;
    ctx.lineWidth = this.lineWidth * scale;
    for (const s of this.strokes) {
      if (s.length === 1) { ctx.beginPath(); ctx.arc(s[0].x * scale, s[0].y * scale, this.lineWidth * scale / 2, 0, 7); ctx.fill(); continue; }
      ctx.beginPath(); ctx.moveTo(s[0].x * scale, s[0].y * scale);
      for (const p of s) ctx.lineTo(p.x * scale, p.y * scale);
      ctx.stroke();
    }
  }
  draw() {
    const d = window.devicePixelRatio || 1, ctx = this.ctx;
    ctx.clearRect(0, 0, this.c.width, this.c.height);
    this.paint(ctx, css('--ink'), d);
    if (this.overlay) this.overlay(ctx, d);
  }
  // 在畫布上疊加辨識框。boxes: [{box:[x,y,w,h], label, ok}]，座標是匯出影像的像素
  showBoxes(items, exportScale) {
    this.overlay = (ctx, d) => {
      const k = d / exportScale;
      ctx.font = `600 ${13 * d}px ui-monospace, monospace`; ctx.lineWidth = 2 * d;
      for (const it of items) {
        const [x, y, w, h] = it.box.map(v => v * k), pad = 6 * d;
        const col = it.ok ? css('--ok') : css('--warn');
        ctx.strokeStyle = col; ctx.setLineDash([5 * d, 4 * d]);
        ctx.strokeRect(x - pad, y - pad, w + pad * 2, h + pad * 2); ctx.setLineDash([]);
        if (it.label) { ctx.fillStyle = col; ctx.fillText(it.label, x - pad, Math.max(13 * d, y - pad - 5 * d)); }
      }
    };
    this.draw();
  }
  // 匯出成模型要的格式：黑底白字 PNG。回傳 {image, scale}
  export(maxSide = 560) {
    const scale = Math.min(1, maxSide / Math.max(this.w, this.h));
    const off = document.createElement('canvas');
    off.width = Math.round(this.w * scale); off.height = Math.round(this.h * scale);
    const ctx = off.getContext('2d');
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, off.width, off.height);
    this.paint(ctx, '#fff', scale);
    return { image: off.toDataURL('image/png'), scale };
  }
}

// ---------------------------------------------------------------- 七段顯示器（和 TM1637 用同一張字型表）
const SEG = { ' ': 0, '-': 0x40, '*': 0x63 };
'3F 06 5B 4F 66 6D 7D 07 7F 6F'.split(' ').forEach((h, i) => SEG[i] = parseInt(h, 16));
'77 7C 39 5E 79 71 3D 76 06 1E 76 38 55 54 3F 73 67 50 6D 78 3E 1C 2A 76 6E 5B'.split(' ')
  .forEach((h, i) => SEG[String.fromCharCode(97 + i)] = parseInt(h, 16));
const SEG_SHAPES = [ // a b c d e f g
  'M8,4 L32,4 L28,9 L12,9 Z', 'M34,6 L34,31 L29,28 L29,11 Z', 'M34,35 L34,60 L29,55 L29,38 Z',
  'M8,62 L32,62 L28,57 L12,57 Z', 'M6,35 L6,60 L11,55 L11,38 Z', 'M6,6 L6,31 L11,28 L11,11 Z',
  'M9,33 L12,30.5 L28,30.5 L31,33 L28,35.5 L12,35.5 Z'];
function renderSevenSeg(el, text) {
  const colon = text.endsWith(':'); const chars = text.replace(':', '').padEnd(4).slice(0, 4).toLowerCase();
  let svg = '<svg viewBox="0 0 178 66" role="img" aria-label="七段顯示器：' + chars.trim() + '">';
  [...chars].forEach((ch, i) => {
    const bits = SEG[ch] || 0, ox = i * 42 + (i > 1 ? 10 : 0);
    svg += `<g transform="translate(${ox},0)">` + SEG_SHAPES.map((p, b) => `<path d="${p}" class="${bits >> b & 1 ? 'on' : 'off'}"/>`).join('') + '</g>';
  });
  svg += `<g class="${colon ? 'on' : 'off'}"><circle cx="89" cy="22" r="2.6"/><circle cx="89" cy="44" r="2.6"/></g></svg>`;
  el.innerHTML = svg;
}

// ---------------------------------------------------------------- 折線圖（自己畫，不依賴外部函式庫，離線也能用）
function lineChart(canvas, points, { min, max, color, threshold = null, unit = '', fill = true, labels = null } = {}) {
  const d = window.devicePixelRatio || 1, r = canvas.getBoundingClientRect();
  if (!r.width) return;
  canvas.width = r.width * d; canvas.height = r.height * d;
  const ctx = canvas.getContext('2d'); ctx.scale(d, d);
  const W = r.width, H = r.height, L = 34, R = 8, T = 8, B = labels ? 20 : 8;
  const vals = points.filter(v => v != null);
  if (min == null) min = Math.min(...vals, threshold ?? Infinity);
  if (max == null) max = Math.max(...vals, threshold ?? -Infinity);
  if (!(max > min)) { max = min + 1; }
  const pad = (max - min) * 0.08; const lo = min - pad, hi = max + pad;
  const X = (i) => L + (W - L - R) * (points.length < 2 ? 0.5 : i / (points.length - 1));
  const Y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  ctx.font = '11px ui-monospace, monospace'; ctx.fillStyle = css('--muted'); ctx.strokeStyle = css('--line'); ctx.lineWidth = 1;
  for (const v of [min, (min + max) / 2, max]) {
    ctx.beginPath(); ctx.moveTo(L, Y(v)); ctx.lineTo(W - R, Y(v)); ctx.stroke();
    ctx.textAlign = 'right'; ctx.fillText((Math.abs(v) < 10 ? v.toFixed(1) : Math.round(v)) + '', L - 5, Y(v) + 4);
  }
  if (labels) { ctx.textAlign = 'center'; labels.forEach((t, i) => ctx.fillText(t, X(i), H - 5)); }
  if (threshold != null) {
    ctx.strokeStyle = css('--danger'); ctx.setLineDash([5, 4]);
    ctx.beginPath(); ctx.moveTo(L, Y(threshold)); ctx.lineTo(W - R, Y(threshold)); ctx.stroke(); ctx.setLineDash([]);
  }
  if (!vals.length) return;
  ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.beginPath();
  let started = false, first = 0, last = 0;
  points.forEach((v, i) => { if (v == null) return; if (!started) { ctx.moveTo(X(i), Y(v)); started = true; first = i; } else ctx.lineTo(X(i), Y(v)); last = i; });
  ctx.stroke();
  if (fill) { ctx.lineTo(X(last), H - B); ctx.lineTo(X(first), H - B); ctx.closePath(); ctx.globalAlpha = 0.1; ctx.fillStyle = color; ctx.fill(); ctx.globalAlpha = 1; }
  if (labels) { ctx.fillStyle = color; points.forEach((v, i) => { if (v != null) { ctx.beginPath(); ctx.arc(X(i), Y(v), 3, 0, 7); ctx.fill(); } }); }
}

// ---------------------------------------------------------------- 虛擬蜂鳴器：用瀏覽器播出和實體蜂鳴器一樣的旋律
const MELODIES = {
  wake: [[880, .06]], key: [[1320, .04]], success: [[523, .12], [659, .12], [784, .2]],
  fail: [[196, .25], [0, .05], [196, .25]], alarm: [[988, .15], [0, .08], [988, .15], [0, .08], [988, .15]], lock: [[659, .08], [523, .12]],
};
let audioCtx = null;
document.addEventListener('pointerdown', () => { try { audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { } }, { once: true });
function playMelody(name) {
  if (!audioCtx || !MELODIES[name] || localStorage.getItem('mute') === '1') return;
  let t = audioCtx.currentTime + 0.02;
  for (const [f, dur] of MELODIES[name]) {
    if (f) {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = 'square'; o.frequency.value = f; g.gain.value = 0.04;
      o.connect(g).connect(audioCtx.destination); o.start(t); o.stop(t + dur);
    }
    t += dur;
  }
}
let lastBuzzSeq = null;
function syncBuzzer(twin) {
  if (lastBuzzSeq !== null && twin.buzzer_seq !== lastBuzzSeq) playMelody(twin.buzzer_last);
  lastBuzzSeq = twin.buzzer_seq;
}

const STATE_TEXT = { idle: '待機中', awake: '請輸入取件碼', unlocked: '開鎖中', lockout: '鎖定中' };
