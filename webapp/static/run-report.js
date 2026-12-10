'use strict';

// "Original results": accuracy against the reference labels and cost per frame for each model, both from the same
// real runs of the cost study on these cameras (live: /api/report, static: snapshot/report.json). Nothing here is
// estimated.
function reportTable(label, columns) {
  const body = el('tbody');
  const table = el('table', { 'aria-label': label },
    el('thead', {}, el('tr', {}, columns.map(column => el('th', { scope: 'col' }, column)))), body);
  return { body, region: el('div', { class: 'report-table', tabindex: 0, 'aria-label': label }, table) };
}

async function loadReport() {
  if (!STATIC) return api('/api/report');
  const response = await fetch('snapshot/report.json');
  if (!response.ok) throw new Error('The saved results could not be loaded');
  return response.json();
}

const percent = v => `${Math.round(v)}%`;

// Frames right (y) against cost per frame relative to the cheapest model (x): one dot per model, named with its
// score beside it, on a log (default) or linear cost axis. Dollar amounts stay off the page; the ratio is what matters.
function tradeoffChart(points, log, base) {
  const W = 720, H = 320, L = 56, R = 150, T = 20, B = 52, pw = W - L - R, ph = H - T - B;
  const most = Math.max(...points.map(p => p.rel)), least = Math.min(...points.map(p => p.rel));
  let lo, hi, ticks = [];
  if (log) {
    lo = least / 1.6; hi = most * 1.6;
    for (let d = 10 ** Math.floor(Math.log10(lo)); d <= hi; d *= 10) for (const m of [1, 2, 5]) if (d * m >= lo && d * m <= hi) ticks.push(d * m);
  } else {
    const mag = 10 ** Math.floor(Math.log10(most)), step = mag * (most / mag > 5 ? 2 : most / mag > 2 ? 1 : 0.5);
    lo = 0; hi = Math.ceil(most * 1.1 / step) * step;
    ticks = Array.from({ length: Math.round(hi / step) + 1 }, (_, i) => i * step);
  }
  const x = v => L + pw * (log ? Math.log10(v / lo) / Math.log10(hi / lo) : (v - lo) / (hi - lo));
  const y = v => T + ph * (1 - v / 100);

  const svg = sv('svg', { viewBox: `0 0 ${W} ${H}`, class: 'tradeoff', role: 'img',
    'aria-label': `Frames right against cost per frame relative to ${base}, ${log ? 'log' : 'linear'} cost axis: ` +
      points.map(p => `${p.label} ${percent(p.acc)} at ${times(p.rel)}`).join(', ') });
  for (const v of [0, 25, 50, 75, 100]) {
    svg.append(sv('line', { x1: L, x2: L + pw, y1: y(v), y2: y(v), class: 'grid' }),
      sv('line', { x1: L - 5, x2: L, y1: y(v), y2: y(v), class: 'axis' }),
      svText({ x: L - 9, y: y(v) + 4, class: 'tick', 'text-anchor': 'end' }, `${v}%`));
  }
  for (const v of ticks) {
    svg.append(sv('line', { x1: x(v), x2: x(v), y1: T, y2: T + ph, class: 'grid' }),
      sv('line', { x1: x(v), x2: x(v), y1: T + ph, y2: T + ph + 5, class: 'axis' }),
      svText({ x: x(v), y: T + ph + 19, class: 'tick', 'text-anchor': 'middle' }, times(v)));
  }
  svg.append(sv('line', { x1: L, x2: L + pw, y1: T + ph, y2: T + ph, class: 'axis' }),
    sv('line', { x1: L, x2: L, y1: T, y2: T + ph, class: 'axis' }),
    svText({ x: L + pw / 2, y: H - 8, class: 'axis-title', 'text-anchor': 'middle' },
      `Cost per frame, × ${base}${log ? ' (log scale)' : ''}  →  more expensive`),
    svText({ x: 14, y: T + ph / 2, class: 'axis-title', 'text-anchor': 'middle', transform: `rotate(-90 14 ${T + ph / 2})` },
      'Frames right  →'));

  // Each dot is named with its score. Dots on the same spot share one line; a line that would cover another moves down.
  const marks = points.map(p => ({ ...p, px: x(p.rel), py: y(p.acc) })).sort((a, b) => a.py - b.py || a.px - b.px);
  const groups = [];
  for (const p of marks) {
    const g = groups.find(g => Math.hypot(g[0].px - p.px, g[0].py - p.py) < 10);
    g ? g.push(p) : groups.push([p]);
  }
  const placed = [];
  for (const g of groups) {
    const right = Math.max(...g.map(p => p.px));
    let ly = g[0].py + 4;
    while (placed.some(q => Math.abs(q.ly - ly) < 16 && Math.abs(q.px - right) < 120)) ly += 16;
    placed.push({ px: right, ly });
    const label = sv('text', { x: right + 11, y: ly, class: 'dot-label' });
    g.forEach((p, i) => {
      const name = sv('tspan', {}); name.textContent = (i ? ' · ' : '') + p.label;
      const score = sv('tspan', { class: 'dot-score' }); score.textContent = ` ${percent(p.acc)}`;
      label.append(name, score);
    });
    svg.append(...g.map(p => sv('circle', { cx: p.px, cy: p.py, r: 6, class: 'dot' })), label);
  }

  // Hover or keyboard focus shows every model whose dot is within reach, so dots that overlap stay readable.
  const tip = el('div', { class: 'chart-tip', hidden: true });
  const wrap = el('div', { class: 'tradeoff-wrap' }, svg, tip);
  const show = p => {
    tip.replaceChildren(...marks.filter(q => Math.hypot(q.px - p.px, q.py - p.py) < 12).map(q => el('div', {},
      el('b', {}, q.label), el('span', { class: 'mono' }, ` ${q.correct} of ${q.frames} right · ${times(q.rel)} ${base}'s cost`))));
    const box = svg.getBoundingClientRect(), k = box.width / W;
    tip.style.left = `${Math.max(0, Math.min(p.px * k + 12, box.width - 280))}px`;
    tip.style.top = `${p.py * k + 12}px`;
    tip.hidden = false;
  };
  const hide = () => { tip.hidden = true; };
  for (const p of marks) {
    svg.append(sv('circle', { cx: p.px, cy: p.py, r: 14, class: 'hit', tabindex: 0,
      'aria-label': `${p.label}: ${p.correct} of ${p.frames} frames right, ${times(p.rel)} ${base}'s cost per frame` }));
    const hit = svg.lastChild;
    hit.addEventListener('mouseenter', () => show(p));
    hit.addEventListener('focus', () => show(p));
    hit.addEventListener('mouseleave', hide);
    hit.addEventListener('blur', hide);
  }
  return wrap;
}

async function renderOriginalResults() {
  const content = $('#report-content');
  if (content.childNodes.length) return;
  content.append(el('p', { class: 'muted' }, 'Loading saved results'));
  try {
    const { accuracy } = await loadReport();
    const rc = state.config.relative_cost;
    const cost = key => rc?.models?.[key];
    const priced = state.config.models.filter(m => cost(m.key)).sort((a, b) => cost(a.key).relative - cost(b.key).relative);
    if (!priced.length) {
      content.replaceChildren(el('p', { class: 'muted' }, 'No cost study has been saved yet'));
      return;
    }
    const acc = key => accuracy?.models?.[key];
    const base = modelLabel(rc.base);
    const parts = [el('h2', {}, 'Pick the model for the store')];

    const points = priced.filter(m => acc(m.key)).map(m => ({ label: m.label,
      rel: cost(m.key).relative, acc: acc(m.key).pct, correct: acc(m.key).correct, frames: accuracy.frames }));
    if (points.length) {
      const chart = el('div');
      const seg = el('div', { class: 'seg', role: 'group', 'aria-label': 'Cost axis' });
      const draw = log => {
        seg.replaceChildren(...[['Linear', false], ['Log scale', true]].map(([text, value]) => el('button', {
          class: 'seg-btn' + (value === log ? ' sel' : ''), 'aria-pressed': String(value === log),
          onclick: () => { savePrefs({ report_log: value }); draw(value); } }, text)));
        chart.replaceChildren(tradeoffChart(points, log, base));
      };
      draw(state.prefs.report_log !== false);  // log scale unless turned off
      parts.push(el('div', { class: 'report-card-head' },
        el('p', { class: 'muted' }, `Higher is more frames right, further left is cheaper. ${accuracy.frames} labelled scenarios of these cameras.`), seg),
      chart);
    }

    const max = Math.max(...priced.map(m => cost(m.key).relative));
    const table = reportTable('Accuracy and cost per frame', ['Model', 'Answer', 'Frames right', `Cost per frame, vs ${base}`]);
    table.body.replaceChildren(...priced.map(m => el('tr', {},
      el('th', { scope: 'row' }, m.label),
      el('td', { class: 'muted' }, m.engine === 'vlm' ? 'Marks the item with a box' : 'Yes or no per zone'),
      el('td', { class: 'mono' }, acc(m.key) ? `${acc(m.key).correct} of ${accuracy.frames} · ${percent(acc(m.key).pct)}` : '—'),
      el('td', {}, el('div', { class: 'cost-bar' }, el('span', { style: `width:${Math.max(1, cost(m.key).relative / max * 100)}%` }),
        el('b', { class: 'mono' }, times(cost(m.key).relative)))))));
    parts.push(table.region, el('p', { class: 'muted report-note' },
      `Billed cost of real runs on all ${rc.frames} saved scenarios of these cameras, with ${base} as 1×. ` +
      (!accuracy ? 'No reference labels are saved yet.'
        : 'A frame counts as right when the flagged zones match the reference label exactly. ' +
          (accuracy.reviewed === accuracy.frames ? 'Every label was checked by hand by the project owner.'
            : `The labels were made by eye from the images; ${accuracy.reviewed} of ${accuracy.frames} have been checked by the project owner so far` +
              (accuracy.uncertain ? `, and ${accuracy.uncertain} unchecked ones are judgment calls.` : '.')))));
    content.replaceChildren(el('section', { class: 'report-card' }, parts));
  } catch (error) {
    content.replaceChildren(el('p', { class: 'warn-text', role: 'alert' }, error.message));
  }
}
