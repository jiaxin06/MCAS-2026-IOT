// AI 實驗室：即時辨識、參數調整、特徵圖、成績單、微調
const P = { prep: 'full', rotate: 0, noise: 0, shift: 0 };
let thr = 0.8, last = null;
const PREP_HINT = {
  full: '把字裁下來、縮到 20px、再用「重心」置中——和 MNIST 訓練資料的做法一樣，所以最準。',
  bbox: '只裁切、用外框置中。大部分時候沒差，但字歪一邊時會稍微不準。',
  raw: '整張畫布直接縮小。字寫小一點或寫在角落，模型就認不出來了——這就是前處理的重要性。',
};
const pad = new DrawPad($('#pad'), { lineWidth: 18, onChange: debounce(run, 120) });

// ---- 一次性建立畫面元素
$('#bars').innerHTML = [...Array(10).keys()].map(i =>
  `<div class="b" data-i="${i}"><span>${i}</span><div class="track"><i style="width:0"></i><span class="thr"></span></div><span class="p">0%</span></div>`).join('');
$('#maps1').innerHTML = '<canvas width="28" height="28"></canvas>'.repeat(16);
$('#maps2').innerHTML = '<canvas width="14" height="14"></canvas>'.repeat(32);
$('#digitBtns').innerHTML = [...Array(10).keys()].map(i => `<button data-d="${i}">${i}<small>0</small></button>`).join('');
$('#prepHint').textContent = PREP_HINT.full;

function drawGray(canvas, px, n, heat) {
  const ctx = canvas.getContext('2d'), img = ctx.createImageData(n, n);
  for (let i = 0; i < n * n; i++) {
    const v = px[i], h = heat ? heat[i] / 255 : 0;
    img.data[i * 4] = Math.min(255, v * (1 - h * .5) + 255 * h);
    img.data[i * 4 + 1] = v * (1 - h * .75) + 40 * h;
    img.data[i * 4 + 2] = v * (1 - h * .75) + 30 * h;
    img.data[i * 4 + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
}
function drawMaps(sel, b64, n) {
  const raw = atob(b64), cvs = $$(sel + ' canvas');
  cvs.forEach((c, k) => {
    const ctx = c.getContext('2d'), img = ctx.createImageData(n, n);
    for (let i = 0; i < n * n; i++) {
      const v = raw.charCodeAt(k * n * n + i);          // 用青綠色階顯示反應強度
      img.data[i * 4] = v * .25; img.data[i * 4 + 1] = v * .92; img.data[i * 4 + 2] = v * .85; img.data[i * 4 + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
  });
}
function setThrLines() { $$('#bars .thr').forEach(e => e.style.left = `calc(${thr * 100}% - 1px)`); }
setThrLines();

function blank() {
  last = null;
  $('#big').textContent = $('#big2').textContent = '?'; $('#verdict').className = 'chip'; $('#verdict').textContent = '還沒寫';
  $('#explain').textContent = '寫完一筆就會自動辨識。'; $('#conf2').textContent = '信心 —';
  $$('#bars .b').forEach(b => { b.classList.remove('top'); $('i', b).style.width = 0; $('.p', b).textContent = '0%'; });
  ['#pxIn', '#pxSal'].forEach(s => drawGray($(s), new Uint8Array(784), 28));
  $$('.maps canvas').forEach(c => c.getContext('2d').clearRect(0, 0, 28, 28));
}

function verdict() {
  if (!last) return;
  const ok = last.conf >= thr, v = $('#verdict');
  v.className = 'chip ' + (ok ? 'ok' : 'warn');
  v.textContent = ok ? '通過門檻，會採用' : '信心不夠，會請你重寫';
  $('#explain').textContent = `模型有 ${(last.conf * 100).toFixed(1)}% 把握是 ${last.digit}` +
    (last.conf < 0.98 ? `，第二可能是 ${last.second}（${(last.probs[last.second] * 100).toFixed(1)}%）。` : '。');
}

let seq = 0;
async function run() {
  $('#ghost').hidden = !pad.empty;
  if (pad.empty) return blank();
  const my = ++seq, { image, scale } = pad.export(420);
  let r;
  try { r = await api('/api/recognize', { image, mode: 'single', maps: true, saliency: $('#cSal').checked, ...P }); }
  catch (e) { $('#verdict').className = 'chip danger'; $('#verdict').textContent = e.message; return; }
  if (my !== seq || !r.digits.length) return;       // 只採用最新一次請求的結果
  const d = last = r.digits[0];
  $('#big').textContent = $('#big2').textContent = d.digit;
  $('#conf2').textContent = `信心 ${(d.conf * 100).toFixed(1)}%`;
  $('#latency').textContent = `推論 ${r.infer_ms} ms · 全程 ${r.total_ms} ms`;
  $$('#bars .b').forEach((b, i) => {
    b.classList.toggle('top', i === d.digit); $('i', b).style.width = d.probs[i] * 100 + '%';
    $('.p', b).textContent = (d.probs[i] * 100).toFixed(d.probs[i] > .0995 ? 0 : 1) + '%';
  });
  drawGray($('#pxIn'), d.pixels, 28);
  drawGray($('#pxSal'), d.pixels, 28, d.saliency);
  drawMaps('#maps1', d.conv1, 28); drawMaps('#maps2', d.conv2, 14);
  if (P.prep !== 'raw') pad.showBoxes([{ box: d.box, label: '', ok: d.conf >= thr }], scale);
  verdict();
}
const runSoon = debounce(run, 60);

// ---- 控制項
$('#clear').onclick = () => pad.clear(); $('#undo').onclick = () => pad.undo();
$('#sWidth').oninput = (e) => { pad.lineWidth = +e.target.value; $('#vWidth').textContent = e.target.value; pad.overlay = null; pad.draw(); runSoon(); };
$('#sThr').oninput = (e) => { thr = +e.target.value; $('#vThr').textContent = thr.toFixed(2); setThrLines(); verdict(); };
$('#sRot').oninput = (e) => { P.rotate = +e.target.value; $('#vRot').textContent = P.rotate + '°'; runSoon(); };
$('#sNoise').oninput = (e) => { P.noise = +e.target.value; $('#vNoise').textContent = P.noise.toFixed(2); runSoon(); };
$('#sShift').oninput = (e) => { P.shift = +e.target.value; $('#vShift').textContent = P.shift + ' px'; runSoon(); };
$('#cSal').onchange = run;
$('#resetP').onclick = () => { for (const [id, v] of [['#sRot', 0], ['#sNoise', 0], ['#sShift', 0]]) { $(id).value = v; $(id).oninput({ target: $(id) }); } };
$$('#prep button').forEach(b => b.onclick = () => {
  $$('#prep button').forEach(x => x.classList.toggle('on', x === b));
  P.prep = b.dataset.v; $('#prepHint').textContent = PREP_HINT[P.prep]; pad.overlay = null; pad.draw(); run();
});

// ---- 成績單
async function loadCard() {
  const m = await api('/api/model');
  setCounts(m.samples);
  if (m.finetune) showReport(m.finetune);
  const k = m.metrics;
  if (!k) { $('#stats').innerHTML = '<p class="muted">模型還沒訓練：請先執行 <span class="mono">python training/train_mnist.py</span></p>'; return; }
  const st = [[(k.test_acc * 100).toFixed(2) + '%', 'MNIST 測試準確率'], [k.params.toLocaleString(), '模型參數量'],
    [(m.size_kb || '—') + ' KB', 'ONNX 檔案大小'], [(m.benchmark ? m.benchmark.p50_ms.toFixed(2) : '—') + ' ms', '樹莓派單張推論（中位數）'],
    [k.epochs + ' 回', '訓練回合數'], [Math.round(k.train_time_s / 60) + ' 分鐘', '訓練時間 · ' + k.trained_on]];
  $('#stats').innerHTML = st.map(([b, s]) => `<div class="stat"><b>${b}</b><span>${s}</span></div>`).join('');
  const labels = k.history.map(h => h.epoch);
  const draw = () => {
    lineChart($('#chAcc'), k.history.map(h => h.test_acc * 100), { color: css('--accent'), labels, fill: false });
    lineChart($('#chLoss'), k.history.map(h => h.train_loss), { color: css('--warn'), labels, fill: false });
  };
  draw(); window.addEventListener('resize', debounce(draw, 150));
  // 混淆矩陣：對角線用綠色深淺、其他格子有錯才上紅色
  const cm = k.confusion, maxOff = Math.max(1, ...cm.flatMap((r, i) => r.filter((_, j) => j !== i)));
  let h = '<div></div>' + [...Array(10).keys()].map(i => `<div class="h">${i}</div>`).join('');
  cm.forEach((row, i) => {
    h += `<div class="h">${i}</div>`;
    row.forEach((v, j) => {
      const bg = i === j ? `rgba(11,110,105,${.25 + .75 * v / Math.max(...row)})` : v ? `rgba(194,55,28,${.15 + .85 * v / maxOff})` : 'var(--bg)';
      h += `<div style="background:${bg};color:${i === j || v > maxOff * .5 ? '#fff' : 'var(--ink)'}" title="正確 ${i}，模型答 ${j}：${v} 張">${v && i !== j ? v : i === j ? v : ''}</div>`;
    });
  });
  $('#cm').innerHTML = h;
  $('#mistakes').innerHTML = k.mistakes.slice(0, 16).map((_, i) => `<figure><canvas class="pix" width="28" height="28" data-i="${i}"></canvas>${k.mistakes[i].true} → ${k.mistakes[i].pred}</figure>`).join('');
  $$('#mistakes canvas').forEach(c => drawGray(c, k.mistakes[c.dataset.i].pixels, 28));
}

// ---- 樣本蒐集與微調
function setCounts(c) {
  $$('#digitBtns button').forEach((b, i) => $('small', b).textContent = c[i]);
  const n = c.reduce((a, b) => a + b, 0);
  $('#sampleMsg').textContent = `目前共 ${n} 筆樣本` + (n < 10 ? `，還差 ${10 - n} 筆才能微調` : '，可以微調了');
}
$$('#digitBtns button').forEach(b => b.onclick = async () => {
  if (pad.empty) { $('#sampleMsg').textContent = '先在最上面的畫布寫一個數字喔'; return; }
  try {
    const r = await api('/api/recognize', { image: pad.export(420).image, mode: 'single' });   // 存「乾淨」的版本，不含旋轉雜訊
    const s = await api('/api/samples', { pixels: r.digits[0].pixels, label: +b.dataset.d });
    setCounts(s.counts); pad.clear();
  } catch (e) { $('#sampleMsg').textContent = e.message; }
});
function showReport(r) {
  const pct = v => (v * 100).toFixed(1) + '%', diff = (r.after.user - r.before.user) * 100;
  $('#ftReport').innerHTML = `<div class="stats">
    <div class="stat"><b>${pct(r.before.user)} → ${pct(r.after.user)}</b><span>你的筆跡（${r.holdout ? r.holdout + ' 筆沒看過的考題' : '樣本太少，用訓練樣本估計'}）</span></div>
    <div class="stat"><b>${pct(r.before.mnist)} → ${pct(r.after.mnist)}</b><span>MNIST 測試集（確認沒有忘記舊的）</span></div></div>
    <p class="small muted" style="margin-top:8px">${r.at} · ${r.samples} 筆樣本 · ${r.epochs} 回合 · ${r.seconds} 秒 · ${r.accepted ? (diff >= 0 ? '新模型已上線' : '已上線（這次沒有明顯進步）') : '未採用（MNIST 準確率掉太多）'}</p>`;
}
async function pollFT() {
  const s = await api('/api/finetune');
  const lines = s.log.map(l => l.stage === 'before' ? `微調前：你的筆跡 ${(l.user * 100).toFixed(1)}%，MNIST ${(l.mnist * 100).toFixed(2)}%`
    : l.stage === 'epoch' ? `第 ${l.epoch}/${l.epochs} 回合　loss ${l.loss}　你的筆跡 ${(l.user * 100).toFixed(1)}%`
      : l.message || '');
  if (s.running) lines.push(`訓練中…（${Math.round(s.elapsed)} 秒）`);
  if (lines.length) $('#ftLog').textContent = lines.join('\n');
  $('#ftStart').disabled = $('#ftReset').disabled = s.running;
  if (s.running) setTimeout(pollFT, 1000);
  else if (s.log.some(l => l.stage === 'done')) { loadCard(); run(); }
}
const ft = (body) => async () => { try { await api('/api/finetune', body); $('#ftReport').innerHTML = ''; pollFT(); } catch (e) { $('#ftLog').textContent = e.message; } };
$('#ftStart').onclick = ft({ epochs: 4 });
$('#ftReset').onclick = ft({ reset: true });
$('#ftClear').onclick = async () => { if (!confirm('確定要清空所有蒐集的樣本嗎？')) return; try { setCounts((await api('/api/samples', undefined, 'DELETE')).counts); } catch (e) { $('#sampleMsg').textContent = e.message; } };

blank(); loadCard(); pollFT();
