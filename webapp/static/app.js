'use strict';

// ---------------------------------------------------------------- helpers
const $ = s => document.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'style') e.style.cssText = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k in e && k !== 'list') e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat().filter(k => k !== null && k !== undefined && k !== false));
  return e;
};
const SVGNS = 'http://www.w3.org/2000/svg';
const sv = (tag, attrs = {}, ...kids) => {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined) e.setAttribute(k, v);
  e.append(...kids.flat().filter(Boolean));
  return e;
};
const svText = (attrs, text) => { const t = sv('text', attrs); t.textContent = text; return t; };
const secs = ms => ms == null ? '—' : `${(ms / 1000).toFixed(1)} s`;
const when = iso => new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const listText = xs => xs.length <= 1 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs.at(-1)}`;
const pct = v => v == null ? '' : `${Math.round(v * 100)}%`;
const times = v => v == null ? '—' : `${v >= 10 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, '')}×`;

// lucide icons, 1.5 stroke
const ICONS = {
  camera: '<path d="M14 4H10L8 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-4z"/><circle cx="12" cy="13" r="3"/>',
  zones: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 12h18m-9-9v18"/>',
  flag: '<path d="M5 21V3m0 1h14l-3 4 3 4H5"/>',
  scan: '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="12" r="3"/><path d="m16 16-1.9-1.9"/>',
  replay: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2m-7.07-2.93 1.41-1.41m11.32-11.32 1.41-1.41M2 12h2m16 0h2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  sliders: '<path d="M21 4h-7M10 4H3M21 12h-9M8 12H3M21 20h-5M12 20H3M14 2v4M8 10v4M16 18v4"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  expand: '<path d="M8 3H5a2 2 0 0 0-2 2v3m13-5h3a2 2 0 0 1 2 2v3M3 16v3a2 2 0 0 0 2 2h3m13-5v3a2 2 0 0 1-2 2h-3"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  minus: '<path d="M5 12h14"/>',
  plus: '<path d="M5 12h14m-7-7v14"/>',
};
function icon(name, size = 16) {
  const s = document.createElementNS(SVGNS, 'svg');
  for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor',
    'stroke-width': 1.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: 'icon' })) s.setAttribute(k, v);
  s.innerHTML = ICONS[name];
  return s;
}

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), keepalive: path === '/api/prefs' });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
let toastTimer;
function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast show' + (bad ? ' bad' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.className = 'toast' + (bad ? ' bad' : ''); }, bad ? 6000 : 3000);
}

// ---------------------------------------------------------------- theme
const darkNow = () => document.documentElement.dataset.theme === 'dark'
  || (document.documentElement.dataset.theme === 'system' && matchMedia('(prefers-color-scheme: dark)').matches);
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem('shelfwatch-theme', theme);
  document.querySelectorAll('.theme-btn').forEach(b => {
    b.replaceChildren(icon(darkNow() ? 'sun' : 'moon'));
    b.title = darkNow() ? 'Light mode' : 'Dark mode';
    b.setAttribute('aria-label', b.title);
  });
}
function toggleTheme() {
  const t = darkNow() ? 'light' : 'dark';
  applyTheme(t); savePrefs({ theme: t });
}

// ---------------------------------------------------------------- page 1: the story, told with saved results
// The chapters are picked from saved runs by rule, never by camera. A frame qualifies when more than half of the
// models give the same answer as the lead vision model (the one that marks boxes): one zone flagged, several zones
// flagged, or none. Each chapter uses a different camera. The alerts on the phone are those same saved verdicts.
// Nothing on this page is made up, and nothing here calls a model.
const NUMBER_WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six'];
const numberWord = n => NUMBER_WORDS[n] || String(n);
const sentence = text => { const t = (text || '').trim().replace(/\.$/, ''); return t && t[0].toUpperCase() + t.slice(1); };
const scenarioName = (cam, s) => `Scenario ${cam.scenarios.indexOf(s) + 1}`;
const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

function storyCandidates() {
  const vlm = state.config.models.filter(m => m.engine === 'vlm').map(m => m.key);
  const order = [...new Set([...PREFERRED.filter(k => vlm.includes(k)), ...vlm])];   // models that mark the item
  const out = [];
  for (const cam of state.cameras) for (const s of cam.scenarios) {
    const run = selectedRun(keyOf(cam.id, s.id));
    if (!run || run.image_changed || run.zone_id || run.status !== 'done') continue;
    const models = run.models.filter(m => m.status === 'done' && !m.errors);
    if (models.length < 2 || models.length !== run.models.length) continue;
    const lead = order.map(k => models.find(m => m.key === k)).find(Boolean);
    if (!lead) continue;
    const flagged = [...lead.flagged].sort();
    const agree = models.filter(m => [...m.flagged].sort().join() === flagged.join());
    if (agree.length * 2 <= models.length) continue;                     // a majority, the lead model included
    if (!flagged.every(z => lead.zones.find(x => x.zone_id === z)?.box)) continue;
    out.push({ cam, s, run, flagged, lead, models: agree, zones: run.zones || cam.original_zones || cam.zones });
  }
  return out;
}

function storyChapters() {
  const all = storyCandidates(), used = new Set();
  const take = list => { const c = list.find(i => !used.has(i.cam.id)); if (c) used.add(c.cam.id); return c; };
  return [
    take(all.filter(c => c.flagged.length === 1)),
    take(all.filter(c => c.flagged.length > 1).sort((a, b) => b.flagged.length - a.flagged.length)),
    take(all.filter(c => !c.flagged.length)),
  ].filter(Boolean);
}

function svgTag(x, y, text, kind, fs) {
  const h = fs * 1.45, w = fs * (text.length * .62 + 1);
  return sv('g', { class: `stag ${kind}` }, sv('rect', { x, y, width: w, height: h, rx: fs * .22 }),
    svText({ x: x + w / 2, y: y + h * .7, 'font-size': fs, 'text-anchor': 'middle' }, text));
}

// zones drawn on a frame in its own pixels; --k scales strokes tuned on a 960 px wide frame
function storySvg(img, zones, { hot = [], boxes = [], scanX = -1 } = {}) {
  const { w, h } = img, k = w / 960, fs = 26 * k;
  const svg = sv('svg', { viewBox: `0 0 ${w} ${h}`, 'aria-hidden': 'true', style: `--k:${k}` });
  for (const z of zones) {
    const pts = z.polygon.map(([x, y]) => [x * w, y * h]);
    const x0 = Math.min(...pts.map(p => p[0])), y0 = Math.min(...pts.map(p => p[1]));
    const isHot = hot.includes(z.zone_id);
    svg.append(sv('polygon', { class: isHot ? 'szone hot' : 'szone faint', points: pts.map(p => p.map(v => v.toFixed(1)).join(',')).join(' ') }));
    svg.append(svgTag(x0 + 8 * k, y0 + 8 * k, z.zone_id, isHot ? 'flag' : 'plain', fs));
  }
  for (const b of boxes) svg.append(sv('rect', { class: 'sbox', x: b[0], y: b[1], width: b[2] - b[0], height: b[3] - b[1], rx: 4 * k }));
  if (scanX >= 0) {
    const band = 110 * k;
    svg.append(sv('rect', { class: 'scan-band', x: Math.max(0, scanX - band), y: 0, width: Math.min(band, scanX), height: h }),
      sv('rect', { class: 'scan-line', x: scanX - 3 * k, y: 0, width: 6 * k, height: h }));
  }
  return svg;
}

// a square crop of the frame around the model's box, drawn with CSS from the same display image
function cropThumb(img, box, size = 56) {
  const [x0, y0, x1, y1] = box;
  const side = Math.min(Math.max(x1 - x0, y1 - y0, 40) * 2.4, img.w, img.h), k = size / side;
  const clamp = (v, max) => Math.min(Math.max(v, side / 2), max - side / 2);
  const left = clamp((x0 + x1) / 2, img.w) - side / 2, top = clamp((y0 + y1) / 2, img.h) - side / 2;
  return el('span', {
    class: 'crop-thumb', 'aria-hidden': 'true',
    style: `background-image:url("${img.url}");background-size:${img.w * k}px ${img.h * k}px;background-position:${-left * k}px ${-top * k}px`,
  }, el('span', { class: 'crop-thumb-box', style: `left:${(x0 - left) * k}px;top:${(y0 - top) * k}px;width:${(x1 - x0) * k}px;height:${(y1 - y0) * k}px` }));
}

function storyPhone(chapters) {
  const time = iso => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const alerts = chapters.flatMap(c => c.flagged.map(z => ({ c, z, zone: c.lead.zones.find(x => x.zone_id === z) })));
  const quiet = chapters.filter(c => !c.flagged.length);
  const newest = chapters.map(c => c.run.created).sort().at(-1);
  return [
    el('div', { class: 'phone', role: 'img', 'aria-label': `Alert preview: ${plural(alerts.length, 'alert')} from saved results` },
      el('div', { class: 'phone-screen' },
        el('div', { class: 'phone-status mono' }, el('span', {}, newest ? time(newest) : ''), el('span', { class: 'phone-notch' }), el('span', {})),
        el('div', { class: 'phone-head' }, el('span', { class: 'brand-mark' }),
          el('div', {}, el('strong', {}, 'Shelf Watch'), el('span', {}, 'Store alerts'))),
        el('ol', { class: 'alerts', role: 'list' }, alerts.map(({ c, z, zone }) => el('li', { class: 'alert-card' },
          cropThumb(c.s, zone.box),
          el('div', { class: 'alert-body' },
            el('div', { class: 'alert-top' }, el('span', { class: 'tag flag' }, z), el('span', { class: 'alert-cam' }, c.cam.name),
              el('span', { class: 'alert-time mono' }, time(c.run.created))),
            el('p', {}, sentence(zone.reason) || 'Foreign item'),
            el('span', { class: 'alert-meta' }, `${c.lead.label} · ${scenarioName(c.cam, c.s)}`))))),
        quiet.map(c => el('p', { class: 'alert-quiet' }, glyph('ok', 'Clear'),
          `${c.cam.name} checked · ${plural(c.zones.length, 'zone')} · no alert`)))),
    el('figcaption', {}, 'A small preview: the same alerts can go to a phone, a laptop or any screen'),
  ];
}

function storyChapter(c, i) {
  const { cam, s, flagged, lead, zones } = c, n = flagged.length;
  const aspect = `aspect-ratio:${cam.baseline.w} / ${cam.baseline.h}`;
  const later = el('div', { class: 'photo', style: aspect }, el('img', { src: s.url, alt: `${cam.name}, ${scenarioName(cam, s)}`, loading: 'lazy' }), storySvg(s, zones));
  const verdict = el('span', { class: 'ch-verdict pending' + (n ? ' alert' : ''), 'aria-live': 'polite' },
    n ? el('span', { class: 'dot flag' }) : glyph('ok', 'Clear'), n ? `${listText(flagged)} · foreign item` : `All ${zones.length} zones clear`);
  const node = el('article', { class: 'chapter', 'aria-label': `Saved check ${i + 1}, ${cam.name}` },
    el('div', { class: 'ch-head' }, el('span', { class: 'ch-n mono' }, String(i + 1).padStart(2, '0')), verdict),
    el('div', { class: 'ch-frames' },
      el('figure', {}, el('div', { class: 'photo', style: aspect }, el('img', { src: cam.baseline.url, alt: `${cam.name}, approved shelf`, loading: 'lazy' }), storySvg(cam.baseline, zones)),
        el('figcaption', {}, 'Approved shelf')),
      el('figure', {}, later, el('figcaption', {}, `Later frame · ${scenarioName(cam, s)}`))));

  // replays the saved result each time the check scrolls into view: no model is called
  const boxes = flagged.map(z => lead.zones.find(x => x.zone_id === z).box);
  let ticket = 0;
  const draw = opts => later.querySelector('svg').replaceWith(storySvg(s, zones, opts));
  node.replay = () => {
    const mine = ++ticket, t0 = performance.now(), dur = reduceMotion() ? 1 : 1400;
    verdict.classList.add('pending');
    const frame = now => {
      if (mine !== ticket) return;
      const p = Math.min(1, (now - t0) / dur);
      if (p < 1) { draw({ scanX: p * s.w }); return requestAnimationFrame(frame); }
      draw({ hot: flagged, boxes });
      verdict.classList.remove('pending');
    };
    requestAnimationFrame(frame);
  };
  node.reset = () => { ticket++; draw({}); verdict.classList.add('pending'); };
  return node;
}

// the round button steps through the saved checks, then on to the console
function stepTargets() { return [...document.querySelectorAll('#chapter-list .chapter'), $('#console')]; }
function stepDown() {
  const mid = innerHeight / 2;
  const next = stepTargets().find(t => { const r = t.getBoundingClientRect(); return r.top + Math.min(r.height, innerHeight) / 2 > mid + 40; });
  if (!next) return;
  if (next.id === 'console') return goto('console');
  next.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'center' });
}

function renderOverview() {
  const how = [
    ['camera', 'Set up once', 'Save a photo of the correctly stocked shelf and outline each product zone'],
    ['scan', 'Check each new frame', 'A vision model compares every zone with the approved shelf'],
    ['flag', 'Alert on foreign items only', 'Empty gaps, restocks, rearranged stock and lighting changes stay quiet'],
  ];
  $('#how-steps').replaceChildren(...how.map(([symbol, title, text]) => el('li', {},
    el('span', { class: 'how-icon' }, icon(symbol, 18)), el('div', {}, el('h3', {}, title), el('p', {}, text)))));

  const chapters = storyChapters();
  if (!chapters.length) {
    $('#phone').replaceChildren();
    $('#chapter-list').replaceChildren(el('p', { class: 'muted' }, 'No saved checks yet. Analyze a few frames in the console to tell the story'));
    return;
  }
  $('#phone').replaceChildren(...storyPhone(chapters));
  const nodes = chapters.map(storyChapter);
  $('#chapter-list').replaceChildren(...nodes);
  const io = new IntersectionObserver(entries => entries.forEach(e => {
    if (e.isIntersecting) e.target.replay(); else e.target.reset();
  }), { threshold: 0.6 });
  nodes.forEach(n => io.observe(n));

  const down = $('#step-down');
  down.hidden = false;
  down.addEventListener('click', stepDown);
  const update = () => {                              // shown while page 1 is on screen, with the next step named
    const r = $('#overview').getBoundingClientRect();
    down.classList.toggle('off', r.bottom < innerHeight * .6);
    const last = nodes.at(-1).getBoundingClientRect();
    down.setAttribute('aria-label', last.top + last.height / 2 <= innerHeight / 2 + 40 ? 'Open console' : 'Next saved check');
  };
  addEventListener('scroll', update, { passive: true });
  update();
}

// ---------------------------------------------------------------- state
const PREFERRED = ['jev', 'gemini'];
const DEMO_CAMERAS = 4;                               // the first cameras in the order are the demo set
const state = {
  config: null, cameras: [], prefs: {}, history: {},   // history: "camera/scenario" -> analyses, newest first
  focus: null, pinned: null, detailsOpen: false, menuOpen: false,
  polling: new Set(), starting: new Set(),
};
const keyOf = (cam, scen) => `${cam}/${scen}`;
const camById = id => state.cameras.find(c => c.id === id);
const currentCam = () => camById(state.prefs.camera) || state.cameras[0];
const modelLabel = key => state.config.models.find(x => x.key === key)?.label || key;
const STATIC = document.documentElement.dataset.appMode === 'static';   // set by `python -m webapp static`
const live = () => !STATIC && !state.config.dry_run;
const scenarioZones = (cam, s) => s?.zones || cam.zones;
// models shown (and run): chosen in the model menu; Jev and Gemini by default
function shownKeys() {
  const all = state.config.models.map(m => m.key);
  const chosen = (state.prefs.models_shown || PREFERRED).filter(k => all.includes(k));
  return chosen.length ? all.filter(k => chosen.includes(k)) : all;
}
const shownModels = () => state.config.models.filter(m => shownKeys().includes(m.key));
function selModel() {
  const keys = shownKeys();
  if (keys.includes(state.prefs.model)) return state.prefs.model;
  return PREFERRED.findLast(k => keys.includes(k)) || keys[0];
}
const showZones = () => state.prefs.show_zones !== false;
function selectedRun(key) {
  const list = state.history[key] || [];
  const selected = state.prefs.runs?.[key];
  return selected === '' ? null : list.find(a => a.id === selected) || list.find(a => !a.image_changed) || list[0] || null;
}
function currentScenario(cam) {
  const v = state.prefs.view?.[cam.id];
  const hit = cam.scenarios.find(s => s.id === v);
  if (hit) return hit;
  return cam.scenarios.find(s => flagCount(selectedRun(keyOf(cam.id, s.id))) > 0) || cam.scenarios[0] || null;
}

let prefSync = Promise.resolve();
function savePrefs(patch) {
  Object.assign(state.prefs, patch);
  if (STATIC) {                                        // the static site keeps choices in this browser
    localStorage.setItem('shelfwatch-static-prefs', JSON.stringify({ ...state.prefs, _published: state.published }));
    return Promise.resolve();
  }
  prefSync = prefSync.then(() => api('/api/prefs', patch)).catch(e => toast(`Could not save preferences: ${e.message}`, true));
  return prefSync;
}

// ---------------------------------------------------------------- run status (shown models only)
const runModels = run => run ? run.models.filter(m => shownKeys().includes(m.key)) : [];
const answeredModels = run => runModels(run).filter(m => m.status === 'done' && m.zones.some(z => z.foreign_item != null));
const flagCount = run => answeredModels(run).filter(m => m.alert).length;
// The reference answer (data/labels.json, checked by the project owner) for a run on the image it was made on.
// A model's answer is right when it flags exactly those zones; a single-zone run is judged on that zone only.
// Only a run on the image and the zones the label was judged on is graded.
function referenceFor(key, run) {
  const ref = state.config.reference?.[key];
  if (!ref || !run || run.image_changed) return null;
  if (run.zones && JSON.stringify(run.zones) !== JSON.stringify(ref.zones)) return null;
  return run.zone_id ? ref.foreign.filter(z => z === run.zone_id) : ref.foreign;
}
function grade(m, ref) {
  const flagged = m.flagged || [];
  const falseAlarms = flagged.filter(z => !ref.includes(z)), missed = ref.filter(z => !flagged.includes(z));
  return { ok: !falseAlarms.length && !missed.length, falseAlarms, missed };
}
const wrongModels = (key, run) => {
  const ref = referenceFor(key, run);
  return ref ? answeredModels(run).filter(m => !grade(m, ref).ok) : [];
};
function runStatus(run) {
  const ms = runModels(run);
  if (!run || !ms.length) return { st: 'none', text: 'Not analysed' };
  const n = flagCount(run);
  if (n) return { st: 'flag', text: `Flagged ${n}/${ms.length}`, long: `Flagged by ${n} of ${ms.length} models` };
  if (run.status === 'running') return { st: 'running', text: 'Analyzing' };
  return answeredModels(run).length ? { st: 'ok', text: 'Clear' } : { st: 'error', text: 'No answer' };
}
// a status glyph that reads without colour: check, filled dot, "!", spinner, hollow ring
function glyph(st, label) {
  if (st === 'running') return el('span', { class: 'spinner dark', role: 'img', 'aria-label': label || 'Working' });
  const s = document.createElementNS(SVGNS, 'svg');
  for (const [k, v] of Object.entries({ viewBox: '0 0 12 12', width: 12, height: 12, class: `glyph ${st}`, role: 'img', 'aria-label': label || st })) s.setAttribute(k, v);
  s.innerHTML = {
    flag: '<circle cx="6" cy="6" r="4.5"/>',
    ok: '<path d="M2.5 6.2 5 8.6l4.6-5" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    error: '<circle cx="6" cy="6" r="5"/><path class="glyph-mark" d="M6 3.4v3.3M6 8.4v.1" stroke-width="1.5" stroke-linecap="round"/>',
    none: '<circle cx="6" cy="6" r="4" fill="none" stroke-width="1.4"/>',
  }[st] || '';
  return s;
}

// ---------------------------------------------------------------- sidebar: demo set first, the rest behind "More cameras"
// wrong answers of the shown models, per scenario of a camera: [{ name: 'Scenario 1', n }]
function wrongByScenario(cam) {
  return cam.scenarios.map((s, i) => {
    const key = keyOf(cam.id, s.id);
    return { name: `Scenario ${i + 1}`, n: wrongModels(key, selectedRun(key)).length };
  }).filter(x => x.n);
}
const wrongText = wrong => {
  const n = wrong.reduce((sum, x) => sum + x.n, 0);
  return `${n} wrong · ${wrong.length > 1 ? `Scenarios ${wrong.map(x => x.name.split(' ')[1]).join(', ')}` : wrong[0].name}`;
};
function camStatus(cam) {
  if (!cam.scenarios.length) return { st: 'none', text: 'Baseline only' };
  const sts = cam.scenarios.map(s => runStatus(selectedRun(keyOf(cam.id, s.id))));
  const n = sts.filter(x => x.st === 'flag').length;
  const wrong = wrongByScenario(cam);
  const out = n ? { st: 'flag', text: cam.scenarios.length > 1 ? `${n} of ${cam.scenarios.length} scenarios flagged` : 'Flagged' }
    : ['running', 'error', 'ok'].map(st => sts.find(x => x.st === st)).find(Boolean) || { st: 'none', text: 'Not analysed' };
  return { ...out, wrong };
}
function renderSidebar() {
  const list = $('#cameras'), cur = currentCam(), rest = state.cameras.length - DEMO_CAMERAS;
  // the open camera always stays visible, even when it sits in the hidden part
  const open = !!state.prefs.cameras_open;
  const items = state.cameras.map((cam, i) => {
    const { st, text, wrong } = camStatus(cam);
    const hidden = i >= DEMO_CAMERAS && !open && cam !== cur;
    const li = el('li', { class: 'cam' + (cam === cur ? ' cur' : ''), hidden, draggable: true, tabindex: 0, 'data-id': cam.id,
      'aria-current': cam === cur ? 'true' : null, title: 'Drag to reorder, or use Alt and an arrow key',
      onclick: () => selectCamera(cam.id), onkeydown: e => cameraKeys(e, cam, i) },
      el('img', { src: cam.thumbnail || cam.baseline.url, alt: '', loading: 'lazy', draggable: false }),
      el('div', { class: 'cam-text' }, el('span', { class: 'cam-name' }, cam.name), el('span', { class: 'cam-meta' }, glyph(st, text), text),
        wrong.length ? el('span', { class: 'cam-meta cam-wrong', title: 'Answers of the shown models that differ from the reference answer' },
          glyph('error', 'Wrong'), wrongText(wrong)) : null));
    dragList(li, list, '.cam', 'y', orderCameras);
    return li;
  });
  if (rest > 0) {
    items.splice(DEMO_CAMERAS, 0, el('li', { class: 'cam-more' + (open ? ' open' : '') },
      el('button', { class: 'link', 'aria-expanded': String(open), onclick: () => { savePrefs({ cameras_open: !open }); renderSidebar(); } },
        icon('chevron', 14), el('span', {}, open ? 'Fewer cameras' : 'More cameras'), el('span', { class: 'count mono' }, String(rest)))));
  }
  list.replaceChildren(...items);
}

function orderCameras(ids) {
  state.cameras = ids.map(camById);
  savePrefs({ camera_order: ids });
  renderSidebar();
}

function cameraKeys(e, cam, index) {
  if (e.key === 'Enter') return selectCamera(cam.id);
  if (!e.altKey || !['ArrowUp', 'ArrowDown'].includes(e.key)) return;
  e.preventDefault();
  const next = index + (e.key === 'ArrowUp' ? -1 : 1);
  if (next < 0 || next >= state.cameras.length) return;
  const ids = state.cameras.map(c => c.id);
  [ids[index], ids[next]] = [ids[next], ids[index]];
  orderCameras(ids);
  document.querySelector(`.cam[data-id="${cam.id}"]:not([hidden])`)?.focus();
}

// drag to reorder within a container (items carry data-id)
let dragged = null;
function dragList(item, container, selector, axis, onDone) {
  item.addEventListener('dragstart', e => { dragged = item; item.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', item.dataset.id); });
  item.addEventListener('dragend', () => { item.classList.remove('dragging'); container.querySelectorAll(selector).forEach(x => x.classList.remove('drop-before', 'drop-after')); dragged = null; });
  item.addEventListener('dragover', e => {
    if (!dragged || dragged === item || dragged.parentElement !== container) return;
    e.preventDefault();
    const r = item.getBoundingClientRect();
    const after = axis === 'x' ? e.clientX > r.left + r.width / 2 : e.clientY > r.top + r.height / 2;
    container.querySelectorAll(selector).forEach(x => x.classList.remove('drop-before', 'drop-after'));
    item.classList.add(after ? 'drop-after' : 'drop-before');
    item.dataset.after = after ? '1' : '';
  });
  item.addEventListener('drop', e => {
    if (!dragged || dragged === item || dragged.parentElement !== container) return;
    e.preventDefault();
    const ids = [...container.querySelectorAll(selector)].map(x => x.dataset.id).filter(id => id !== dragged.dataset.id);
    ids.splice(ids.indexOf(item.dataset.id) + (item.dataset.after ? 1 : 0), 0, dragged.dataset.id);
    onDone(ids);
  });
}

function selectCamera(id) {
  const saved = savePrefs({ camera: id });
  state.focus = state.pinned = null;
  renderSidebar(); renderMain();
  $('#main').scrollTop = 0;
  return saved;
}
function selectScenario(cam, id) {
  const saved = savePrefs({ view: { ...(state.prefs.view || {}), [cam.id]: id } });
  state.focus = state.pinned = null;
  renderMain();
  return saved;
}

// ---------------------------------------------------------------- image + overlay
// opts: flagged (selected model), others (zone -> count of other models), plain (no "foreign item" words), boxes, focus
function overlay(img, zones, opts = {}) {
  const { w, h } = img;
  const shown = document.querySelector('.pair .figure img');                 // tags ~12px on screen
  const scale = opts.scale || (shown?.clientWidth ? shown.clientWidth / w : Math.min(1, 420 / w, 360 / h));
  const fs = 12 / scale;
  const svg = sv('svg', { viewBox: `0 0 ${w} ${h}`, 'aria-hidden': 'true' });
  const pts = z => z.polygon.map(([x, y]) => `${(x * w).toFixed(1)},${(y * h).toFixed(1)}`).join(' ');
  const corner = z => { const xs = z.polygon.map(p => p[0] * w), ys = z.polygon.map(p => p[1] * h); return [Math.min(...xs), Math.min(...ys)]; };
  const flagged = opts.flagged || new Set(), others = opts.others || new Map();
  const ns = { 'vector-effect': 'non-scaling-stroke' };
  for (const z of zones) {
    const hot = flagged.has(z.zone_id), other = !hot && others.has(z.zone_id), focus = opts.focus === z.zone_id;
    if (!showZones() && !hot && !other && !focus) continue;
    svg.append(sv('polygon', { ...ns, class: focus ? 'zone focus' : hot ? 'zone flag' : other ? 'zone other' : 'zone', points: pts(z) }));
    const [x, y] = corner(z);
    const label = hot ? `${z.zone_id} · foreign item` : other && !opts.plain ? `${z.zone_id} · ${plural(others.get(z.zone_id), 'other model')}` : z.zone_id;
    const tw = fs * (label.length * 0.62 + 1), th = fs * 1.5;
    svg.append(sv('g', { class: `ztag-img ${hot ? 'flag' : other ? 'other' : ''}` },
      sv('rect', { x: x + fs * .4, y: y + fs * .4, width: tw, height: th, rx: fs * .25 }),
      svText({ x: x + fs * .4 + tw / 2, y: y + fs * .4 + th * .7, 'font-size': fs, 'text-anchor': 'middle' }, label)));
  }
  for (const b of opts.boxes || []) {
    svg.append(sv('rect', { ...ns, class: 'box', x: b[0], y: b[1], width: b[2] - b[0], height: b[3] - b[1], rx: 3 }));
  }
  return svg;
}
function overlayOptions(run) {
  const mk = selModel(), m = run?.models.find(x => x.key === mk && shownKeys().includes(x.key));
  const others = new Map();
  answeredModels(run).filter(x => x.key !== mk).forEach(x => x.flagged.forEach(z => others.set(z, (others.get(z) || 0) + 1)));
  const focus = state.pinned || state.focus;
  return { flagged: new Set(m?.status === 'done' ? m.flagged : []), others, focus,
    boxes: m?.status === 'done' ? m.zones.filter(z => z.foreign_item && z.box).map(z => z.box) : [] };
}
function displayedZones(cam, s, run) {
  return run ? run.zones || cam.original_zones || cam.zones : scenarioZones(cam, s);
}
function overlays(cam, s, run) {
  const zones = displayedZones(cam, s, run), opts = overlayOptions(run);
  return { baseline: overlay(cam.baseline, zones, { focus: opts.focus }), scenario: s ? overlay(s, zones, opts) : null };
}

// ---------------------------------------------------------------- main
function renderMain() {
  const main = $('#main'), cam = currentCam();
  if (!cam) { main.replaceChildren(el('p', { class: 'empty' }, 'Add a shelf to get started')); return; }
  const s = currentScenario(cam);
  const flagged = cam.scenarios.filter(x => flagCount(selectedRun(keyOf(cam.id, x.id)))).length;
  const head = el('header', { class: 'cam-head' },
    el('h1', {}, cam.name),
    el('span', { class: 'meta mono' }, [plural(scenarioZones(cam, s).length, 'zone'), plural(cam.scenarios.length, 'scenario'),
      flagged ? `${flagged} of ${cam.scenarios.length} flagged` : null].filter(Boolean).join(' · ')),
    wrongByScenario(cam).length ? el('span', { class: 'meta cam-wrong' }, glyph('error', 'Wrong'), wrongText(wrongByScenario(cam))) : null,
    el('button', { class: 'btn btn-ghost btn-sm add-scenario', onclick: () => openShelfForm(cam) }, icon('plus'), 'Add scenario'));
  main.replaceChildren(...[head, s ? filmstrip(cam, s) : null, scenarioView(cam, s)].filter(Boolean));
  const strip = main.querySelector('.strip-scen'), sel = strip?.querySelector('.thumb.sel');   // keep the selection in view, strip only
  if (sel && (sel.offsetLeft + sel.offsetWidth > strip.scrollLeft + strip.clientWidth || sel.offsetLeft < strip.scrollLeft)) {
    strip.scrollLeft = sel.offsetLeft - 8;
  }
  // the tag size depends on the drawn image size: redraw overlays once the images have their size
  main.querySelectorAll('.pair img').forEach(img => { if (!img.complete) img.addEventListener('load', () => refreshOverlays(), { once: true }); });
  if (main.querySelector('.pair img')?.complete) requestAnimationFrame(refreshOverlays);
}

function filmstrip(cam, cur) {
  const strip = el('nav', { class: 'strip', 'aria-label': 'Scenarios' });
  const scen = el('div', { class: 'strip-scen', role: 'tablist', 'aria-label': 'Scenarios' });
  cam.scenarios.forEach((s, i) => {
    const key = keyOf(cam.id, s.id), run = selectedRun(key), { st, text, long } = runStatus(run), wrong = wrongModels(key, run).length;
    const t = el('button', { class: `thumb scen${s === cur ? ' sel' : ''}`, role: 'tab', 'aria-selected': s === cur, 'data-id': s.id,
      tabindex: s === cur ? 0 : -1, draggable: true, title: 'Drag to reorder (Alt + arrow keys)',
      onclick: () => selectScenario(cam, s.id), onkeydown: e => stripKeys(e, cam, s.id) },
      el('span', { class: 'thumb-img' }, el('img', { src: s.url, alt: '', loading: 'lazy', draggable: false }), el('span', { class: 'grip', 'aria-hidden': 'true' })),
      el('span', { class: 'thumb-text' }, el('span', { class: 'thumb-label' }, `Scenario ${i + 1}`), el('span', { class: 'thumb-sub' }, glyph(st, long || text), text),
        wrong ? el('span', { class: 'thumb-sub cam-wrong' }, glyph('error', 'Wrong'), `${wrong} wrong`) : null));
    dragList(t, scen, '.thumb.scen', 'x', ids => {
      cam.scenarios = ids.map(id => cam.scenarios.find(x => x.id === id));
      savePrefs({ scenario_order: { ...(state.prefs.scenario_order || {}), [cam.id]: ids } });
      renderMain(); renderSidebar();
    });
    scen.append(t);
  });
  strip.append(scen);
  return strip;
}
function stripKeys(e, cam, id) {
  const ids = cam.scenarios.map(s => s.id), i = ids.indexOf(id);
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
  e.preventDefault();
  const k = i + (e.key === 'ArrowLeft' ? -1 : 1);
  if (k < 0 || k >= ids.length) return;
  if (e.altKey) {                                     // keyboard reorder
    [ids[i], ids[k]] = [ids[k], ids[i]];
    cam.scenarios = ids.map(x => cam.scenarios.find(s => s.id === x));
    savePrefs({ scenario_order: { ...(state.prefs.scenario_order || {}), [cam.id]: ids } });
    renderMain(); $(`.thumb[data-id="${id}"]`)?.focus(); return;
  }
  selectScenario(cam, ids[k]); $(`.thumb[data-id="${ids[k]}"]`)?.focus();
}

function zonesSwitch() {
  return el('label', { class: 'switch' },
    el('input', { type: 'checkbox', checked: showZones(), onchange: e => { savePrefs({ show_zones: e.target.checked }); renderMain(); } }),
    'Zones');
}

// Baseline and the picked scenario, side by side
function scenarioView(cam, s) {
  const key = s ? keyOf(cam.id, s.id) : null;
  const name = s ? `Scenario ${cam.scenarios.indexOf(s) + 1}` : 'Baseline';
  const run = key ? selectedRun(key) : null, ov = overlays(cam, s, run);
  const fig = (img, svg, label, sub, baseline) => {
    const alt = `${cam.name} ${label}`;
    const open = () => openImageViewer(cam, s, name, run, baseline);
    const expand = el('button', { class: 'icon-btn frame-expand', title: `Enlarge ${label} (or double-click the image)`,
      'aria-label': `Enlarge ${label}`, onclick: open }, icon('expand'));
    const toolbar = !baseline || !s;
    const edit = toolbar ? el('button', { class: 'link edit-zones', onclick: () => openImageViewer(cam, s, name, run, baseline, true) }, 'Edit zones') : null;
    return el('figure', { class: 'pane' },
      el('figcaption', {}, el('b', {}, label), el('span', { class: 'frame-time muted mono' }, sub),
        el('span', { class: 'grow' }), toolbar ? zonesSwitch() : null, edit, expand),
      el('div', { class: 'figure frame-preview' },
        el('img', { src: img.url, alt, width: img.w, height: img.h, draggable: false, ondblclick: open }), svg));
  };
  const pair = el('section', { class: 'pair', 'aria-label': s ? 'Baseline and scenario side by side' : 'Baseline photo' },
    fig(cam.baseline, ov.baseline, 'Baseline', 'Setup', true),
    s ? fig(s, ov.scenario, name, 'Later', false) : el('p', { class: 'no-later-frame muted' }, 'Add a later photo to compare with this baseline'));
  return el('div', { class: 'view' }, pair, s ? resultsBar(cam, s, name, key, run) : null);
}
function refreshOverlays() {
  const cam = currentCam(), s = cam && currentScenario(cam);
  if (!cam) return;
  const ov = overlays(cam, s, s ? selectedRun(keyOf(cam.id, s.id)) : null);
  const svgs = document.querySelectorAll('.pair .figure svg');
  svgs[0]?.replaceWith(ov.baseline);
  if (ov.scenario) svgs[1]?.replaceWith(ov.scenario);
}
function setFocus(zoneId) {
  if (state.focus === zoneId) return;
  state.focus = zoneId;
  refreshOverlays();
}

// ---------------------------------------------------------------- results bar (compact)
function resultsBar(cam, s, name, key, run) {
  const runs = state.history[key] || [];
  const running = state.starting.has(key) || runs.some(a => a.status === 'running');
  const mk = selModel(), m = run?.models.find(x => x.key === mk);

  let history;
  if (runs.length > 1 || (runs.length && (s.zones || !run))) {
    history = el('select', { class: 'runs', 'aria-label': 'Run history',
      onchange: e => { savePrefs({ runs: { ...(state.prefs.runs || {}), [key]: e.target.value } }); state.focus = state.pinned = null; renderMain(); renderSidebar(); } },
      el('option', { value: '', selected: !run }, 'Current zones'),
      runs.map((a, i) => el('option', { value: a.id, selected: run && a.id === run.id },
        `Run ${runs.length - i} · ${when(a.created)}${a.zone_id ? ` · ${a.zone_id} only` : ''}${a.image_changed ? ' · older image' : ''}`)));
  } else {
    history = el('span', { class: 'sub mono' }, run ? when(run.created) : 'Not analysed yet');
  }
  const analyzeBtn = live() ? el('button', { class: 'btn btn-sm analyze' + (runs.length && !running ? ' btn-ghost' : ''), disabled: running,
    onclick: () => analyze(cam, s).catch(e => toast(e.message, true)) },
    running ? el('span', { class: 'spinner' }) : icon(runs.length ? 'replay' : 'scan'), running ? 'Analyzing' : 'Analyze all zones') : null;

  const top = el('div', { class: 'rb-top' },
    el('div', { class: 'rb-title' }, el('h2', {}, name), history,
      run?.zone_id ? el('span', { class: 'sub mono' }, `${run.zone_id} only`) : null),
    el('div', { class: 'rb-actions' }, segmented(run, mk), modelMenu(), analyzeBtn));

  const bar = el('section', { class: 'results', 'aria-label': 'Results' }, top);
  if (!run) {
    if (live()) bar.append(el('p', { class: 'rb-empty muted' }, `Ready to check with ${listText(shownModels().map(x => x.label))}`));
    else if (STATIC) bar.append(el('p', { class: 'rb-empty muted' }, 'No saved result for this frame. Run the live app to analyze it.'));
    return bar;
  }
  const missing = shownKeys().filter(k => !run.models.some(x => x.key === k));
  const ref = referenceFor(key, run);
  bar.append(el('div', { class: 'rb-body' }, summary(run, ref), evidence(run, m, ref)));
  if (JSON.stringify(displayedZones(cam, s, run)) !== JSON.stringify(scenarioZones(cam, s))) {
    bar.append(el('p', { class: 'rb-note muted' }, 'This result shows the zone boundaries used at the time of analysis.'));
  }
  if (missing.length) bar.append(el('p', { class: 'rb-note muted' }, `${listText(missing.map(modelLabel))} not in this result`));
  bar.append(details(run, m));
  return bar;
}

// run-level verdict, across the shown models; each flagged zone can be pinned on the images
function summary(run, ref) {
  const ms = runModels(run), answered = answeredModels(run), total = ms.length, pending = run.status === 'running';
  const done = ms.filter(x => x.status === 'done' || x.status === 'error').length;
  const failed = ms.filter(x => x.status === 'error' || (x.status === 'done' && !answered.includes(x))).length;
  const count = {};
  answered.forEach(x => x.flagged.forEach(z => { count[z] = (count[z] || 0) + 1; }));
  const zs = Object.keys(count).sort((a, b) => count[b] - count[a] || a.localeCompare(b));
  const box = el('div', { class: 'summary' });
  if (!total) {
    box.append(el('h3', { class: 'verdict muted' }, 'No shown model in this run'));
    return box;
  }
  if (zs.length) {
    // name the models: "Foreign item" only when every model that answered agrees
    const flaggers = answered.filter(x => x.flagged.length), quiet = answered.filter(x => !x.flagged.length);
    const all = flaggers.length === answered.length && zs.every(z => count[z] === answered.length);
    const who = listText(flaggers.map(x => x.label || modelLabel(x.key)));
    box.classList.add('flag');
    box.append(...[el('h3', { class: 'verdict' }, all ? `Foreign item in ${listText(zs)}` : `${who} ${flaggers.length === 1 ? 'flags' : 'flag'} ${listText(zs)}`),
      quiet.length ? el('p', { class: 'sub' }, `${listText(quiet.map(x => x.label || modelLabel(x.key)))} found nothing`) : null,
      el('div', { class: 'votes' }, zs.map(z => {
        const pinned = state.pinned === z;
        return el('button', { class: 'vote' + (pinned ? ' pinned' : ''), 'aria-pressed': String(pinned), title: 'Show on the images',
          onmouseenter: () => setFocus(z), onmouseleave: () => setFocus(null),
          onclick: () => { state.pinned = pinned ? null : z; renderMain(); } },
          el('span', { class: 'tag mono flag' }, z), `${count[z]} of ${total}`);
      }))].filter(Boolean));
  } else if (answered.length) {
    box.classList.add('ok');
    box.append(el('h3', { class: 'verdict' }, glyph('ok', 'Clear'), pending ? 'Nothing found so far' : 'Nothing found'));
  } else if (pending) {
    box.append(el('h3', { class: 'verdict muted' }, 'Checking'));
  } else {
    box.classList.add('err');
    box.append(el('h3', { class: 'verdict' }, 'No answer'), el('p', { class: 'sub' }, 'No model returned an answer'));
  }
  const line = pending ? `${done} of ${total} models done` : answered.length && answered.length < total ? `${answered.length} of ${total} answered · ${failed} failed` : null;
  if (line) box.append(el('p', { class: 'sub' + (failed && !pending ? ' warn-text' : '') }, line));
  if (ref && answered.length) box.append(referenceCheck(answered, ref));
  return box;
}

// each shown model's answer against the reference: right, false alarm (flagged a zone that is fine) or missed
function referenceCheck(answered, ref) {
  return el('div', { class: 'refcheck' },
    el('p', { class: 'sub' }, 'Reference answer: ', el('b', {}, ref.length ? `foreign item in ${listText(ref)}` : 'nothing foreign')),
    el('div', { class: 'ref-chips' }, answered.map(m => {
      const g = grade(m, ref), name = m.label || modelLabel(m.key);
      const text = g.ok ? 'right' : [g.falseAlarms.length && `false alarm in ${listText(g.falseAlarms)}`,
        g.missed.length && `missed ${listText(g.missed)}`].filter(Boolean).join(', ');
      return el('span', { class: 'ref-chip ' + (g.ok ? 'ok' : 'bad'), title: g.ok ? 'Matches the reference'
        : g.falseAlarms.length ? 'False positive: flagged a zone with no foreign item' : 'False negative: missed a foreign item' },
        glyph(g.ok ? 'ok' : 'error', g.ok ? 'Right' : 'Wrong'), el('b', {}, name), ` ${text}`);
    })));
}

function modelStatus(r) {
  if (!r) return ['none', 'Not in this run'];
  if (r.status === 'pending' || r.status === 'running') return ['running', 'Working'];
  if (r.status === 'error' || r.zones.every(z => z.foreign_item == null)) return ['error', r.status === 'error' ? 'Error' : 'No answer'];
  return r.alert ? ['flag', `${plural(r.flagged.length, 'zone')} flagged`] : ['ok', 'Clear'];
}
function segmented(run, mk) {
  const ms = shownModels();
  return el('div', { class: 'seg', role: 'tablist', 'aria-label': 'Model' }, ms.map(md => {
    const [st, text] = run ? modelStatus(run.models.find(x => x.key === md.key)) : [null, ''];
    return el('button', { class: 'seg-btn' + (md.key === mk ? ' sel' : ''), role: 'tab', 'aria-selected': md.key === mk, title: run ? `${md.label}: ${text}` : md.label,
      onclick: () => { savePrefs({ model: md.key }); state.focus = state.pinned = null; renderMain(); } },
      st ? glyph(st, `${md.label}: ${text}`) : null, md.label);
  }));
}

// the model menu: which models are shown and run, each with its cost relative to the cheapest
function modelMenu() {
  const rc = state.config.relative_cost;
  const wrap = el('div', { class: 'menu-wrap' });
  const btn = el('button', { class: 'icon-btn', 'aria-haspopup': 'dialog', 'aria-expanded': 'false', title: 'Choose models', 'aria-label': 'Choose models',
    onclick: e => { e.stopPropagation(); toggle(); } }, icon('sliders'));
  const rows = state.config.models.map(md => {
    const on = shownKeys().includes(md.key), info = rc?.models?.[md.key];
    return el('label', { class: 'menu-row' },
      el('input', { type: 'checkbox', checked: on, onchange: e => setShown(md.key, e.target.checked) }),
      el('span', { class: 'menu-name' }, md.label, el('small', {}, md.engine === 'vlm' ? 'Vision model · marks the item' : 'Decision model · per zone')),
      info ? el('span', { class: 'menu-cost mono', title: `Per frame: ${times(info.per_frame_ratio.min)} to ${times(info.per_frame_ratio.max)}, median ${times(info.per_frame_ratio.median)}` }, times(info.relative)) : null);
  });
  const pop = el('div', { class: 'menu', role: 'dialog', 'aria-label': 'Models', hidden: true },
    el('div', { class: 'menu-head' }, el('b', {}, 'Models'), rc ? el('span', { class: 'muted' }, `Cost vs ${modelLabel(rc.base)}`) : null),
    ...rows, rc ? costCheck(rc) : null);
  // a redraw replaces the menu: the old menu's listeners then remove themselves instead of closing the new one
  const gone = () => {
    if (wrap.isConnected) return false;
    document.removeEventListener('click', outside); document.removeEventListener('keydown', esc);
    return true;
  };
  const outside = e => { if (!gone() && !wrap.contains(e.target)) toggle(false); };
  const esc = e => { if (!gone() && e.key === 'Escape') { toggle(false); btn.focus(); } };
  function toggle(force) {
    const open = force ?? pop.hidden;
    state.menuOpen = open;
    pop.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    if (open) { setTimeout(() => document.addEventListener('click', outside), 0); document.addEventListener('keydown', esc); }
    else { document.removeEventListener('click', outside); document.removeEventListener('keydown', esc); }
  }
  wrap.append(btn, pop);
  if (state.menuOpen) toggle(true);
  return wrap;
}
// does the ratio hold? the two halves of the saved scenario frames
function costCheck(rc) {
  const keys = state.config.models.map(m => m.key).filter(k => rc.models[k] && k !== rc.base);
  const half = Math.floor(rc.frames / 2);                // as summarize() splits them
  const cols = [[`Frames 1–${half}`, k => rc.models[k].halves[0]], [`${half + 1}–${rc.frames}`, k => rc.models[k].halves.at(-1)]];
  return el('details', { class: 'menu-foot' },
    el('summary', {}, icon('chevron', 14), 'Does it hold?'),
    el('table', { class: 'ct' },
      el('thead', {}, el('tr', {}, el('th', {}, ''), cols.map(([h]) => el('th', { class: 'num' }, h)))),
      el('tbody', {}, keys.map(k => el('tr', {}, el('td', {}, modelLabel(k)), cols.map(([, f]) => el('td', { class: 'num mono' }, times(f(k)))))))),
    el('p', { class: 'muted small' }, `Billed cost of real runs on the ${rc.frames} scenario frames of these cameras. Gemini moves most, as its cost follows how much it writes.`));
}
function setShown(key, on) {
  const keys = new Set(shownKeys());
  if (on) keys.add(key); else keys.delete(key);
  if (!keys.size) { toast('Keep at least one model'); renderMain(); return; }
  savePrefs({ models_shown: state.config.models.map(m => m.key).filter(k => keys.has(k)) });
  renderMain(); renderSidebar();
}

// the selected model's own answer
function evidence(run, m, ref) {
  const label = modelLabel(selModel());
  const box = el('div', { class: 'evidence', 'aria-label': `${label} answer` });
  const line = (cls, text) => box.append(el('p', { class: `model-line ${cls}` }, el('b', {}, label), ` · ${text}`));
  if (!m) { line('muted', 'not in this run'); return box; }
  if (m.status === 'pending' || m.status === 'running') { line('muted', 'still checking'); return box; }
  if (m.status === 'error') { line('warn-text', 'failed, see details'); return box; }
  if (m.zones.every(z => z.foreign_item == null)) { line('warn-text', 'no answer'); return box; }
  const hot = m.zones.filter(z => z.foreign_item);
  const missed = ref && m.status === 'done' ? grade(m, ref).missed : [];
  if (!hot.length) {
    line('muted', `no flags in ${plural(m.zones.length, 'zone')}`);
    if (missed.length) box.append(el('p', { class: 'model-line miss' }, `Missed: the reference has a foreign item in ${listText(missed)}`));
    return box;
  }
  line('', `${plural(hot.length, 'zone')} flagged`);
  for (const z of hot) {
    const pinned = state.pinned === z.zone_id;
    box.append(el('button', { class: 'finding' + (pinned ? ' pinned' : ''), 'aria-pressed': String(pinned), title: 'Show on the images',
      onmouseenter: () => setFocus(z.zone_id), onmouseleave: () => setFocus(null),
      onclick: () => { state.pinned = pinned ? null : z.zone_id; renderMain(); } },
      el('span', { class: 'tag mono flag' }, z.zone_id),
      el('span', { class: 'finding-text' }, ref && !ref.includes(z.zone_id) ? el('span', { class: 'false-alarm', title: 'False positive: the reference has no foreign item here' }, 'False alarm') : null,
        z.reason || 'An item that is not this zone\'s product'),
      el('span', { class: 'score mono', title: 'Chance of a foreign item' }, pct(z.score))));
  }
  if (missed.length) box.append(el('p', { class: 'model-line miss' }, `Also missed: ${listText(missed)}`));
  return box;
}

function details(run, m) {
  const label = modelLabel(selModel());
  const d = el('details', { class: 'details', open: state.detailsOpen || null, ontoggle: e => { state.detailsOpen = e.target.open; } },
    el('summary', {}, icon('chevron', 14), 'Details'));
  if (m?.status === 'error') d.append(el('pre', { class: 'errtext' }, m.error));
  if (m?.status === 'done') {
    d.append(el('table', { class: 'zt' },
      el('thead', {}, el('tr', {}, el('th', {}, 'Zone'), el('th', {}, label), el('th', { class: 'num' }, 'Score'))),
      el('tbody', {}, m.zones.map(z => el('tr', { class: z.foreign_item ? 'hot' : '', onmouseenter: () => setFocus(z.zone_id), onmouseleave: () => setFocus(null) },
        el('td', { class: 'mono' }, z.zone_id),
        el('td', {}, z.error ? 'Error' : z.foreign_item == null ? 'No answer' : z.foreign_item ? 'Foreign item' : 'Nothing found'),
        el('td', { class: 'num mono' }, pct(z.score)))))));
    const errs = m.zones.filter(z => z.error);
    if (errs.length) d.append(el('p', { class: 'warn-text small' }, `${plural(errs.length, 'zone')} not answered: ${errs[0].error}`));
    d.append(el('p', { class: 'muted small' }, m.zones[0]?.score_type === 'probability'
      ? 'Score: probability of a foreign item' : 'Score: the model\'s own estimate of the chance of a foreign item'));
  }
  const rows = [
    m && ['Model id', m.model],
    m?.latency_ms != null && ['Time', secs(m.latency_ms)],
    run.settings && ['Settings', `${run.settings.mode === 'whole' ? 'Whole image' : 'Per zone'} · threshold ${run.settings.threshold}`],
  ].filter(Boolean);
  d.append(el('dl', { class: 'kv' }, rows.flatMap(([k, v]) => [el('dt', {}, k), el('dd', { class: 'mono' }, v)])));
  for (const w of m?.warnings || []) d.append(el('p', { class: 'muted small' }, w));
  if (run.image_changed) d.append(el('p', { class: 'warn-text small' }, 'This run was made on an earlier version of this image'));
  return d;
}

// ---------------------------------------------------------------- analyze + polling
async function analyze(cam, s, zoneId) {
  const key = keyOf(cam.id, s.id);
  if (!live() || state.starting.has(key) || state.history[key]?.some(a => a.status === 'running')) {
    throw new Error('Analysis is already running or unavailable');
  }
  state.starting.add(key);
  refresh(cam);
  let rec;
  try {
    rec = await api('/api/analyze', { camera: cam.id, scenario: s.id, models: shownKeys(), zone_id: zoneId });
    rec.image_changed = false;
    state.history[key] = [rec, ...(state.history[key] || [])];
    savePrefs({ runs: { ...(state.prefs.runs || {}), [key]: rec.id } });
  } finally {
    state.starting.delete(key);
    refresh(cam);
  }
  poll(cam, s, rec.id);
}
function refresh(cam) {
  if (currentCam() === cam) renderMain();
  renderSidebar();
}

function poll(cam, s, id) {
  if (state.polling.has(id)) return;
  state.polling.add(id);
  const key = keyOf(cam.id, s.id);
  const tick = async () => {
    try {
      const rec = await api(`/api/analysis/${id}`);
      delete rec.budget;
      const list = state.history[key] || [];
      const i = list.findIndex(a => a.id === id);
      rec.image_changed = i >= 0 ? list[i].image_changed : false;
      if (i >= 0) list[i] = rec;
      if (selectedRun(key)?.id === id || rec.status !== 'running') refresh(cam);
      if (rec.status === 'running') return setTimeout(tick, 1000);
      state.polling.delete(id);
      // the results bar already shows it when this scenario is open; otherwise say where it finished
      if (currentCam() !== cam || currentScenario(cam) !== s) toast(`${cam.name} · Scenario ${cam.scenarios.indexOf(s) + 1}: ${runStatus(rec).text}`);
    } catch (e) { state.polling.delete(id); toast(`Lost track of the analysis: ${e.message}`, true); }
  };
  tick();
}

// ---------------------------------------------------------------- present mode
// Full screen, one part of the page at a time: the opening, how it works, each saved check, the console and the
// results. Arrow keys, Page Up/Down or Space move; Esc or Exit leaves. The page itself stays live and clickable.
const present = {
  on: false, i: 0,
  slides() {
    return [
      ['The idea', $('#overview'), 'start'], ['How it works', $('.how'), 'center'],
      ...[...document.querySelectorAll('#chapter-list .chapter')].map((c, n) => [`Saved check ${n + 1}`, c, 'center']),
      ['Console', $('#console'), 'start'], ['Original results', $('#original-results'), 'start'],
    ].filter(([, node]) => node);
  },
  async start() {
    this.on = true;
    document.documentElement.classList.add('presenting');
    $('#present-bar').hidden = false;
    try { await document.documentElement.requestFullscreen?.(); } catch { /* full screen refused: present in the window */ }
    this.show(0);
  },
  stop() {
    if (!this.on) return;
    this.on = false;
    document.documentElement.classList.remove('presenting');
    $('#present-bar').hidden = true;
    if (document.fullscreenElement) document.exitFullscreen?.();
  },
  show(i) {
    const slides = this.slides();
    this.i = Math.max(0, Math.min(i, slides.length - 1));
    const [name, node, block] = slides[this.i];
    if (node.id === 'original-results') renderOriginalResults();
    if (node.id === 'console' || node.id === 'original-results') savePrefs({ page: node.id });
    node.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block });
    $('#present-where').textContent = `${this.i + 1} / ${slides.length} · ${name}`;
    $('#present-prev').disabled = this.i === 0;
    $('#present-next').disabled = this.i === slides.length - 1;
  },
  keys(e) {
    if (!present.on || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.target.closest?.('input, select, textarea, [role="tablist"], [role="dialog"], .viewer')) return;
    const step = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, ' ': 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1 }[e.key];
    if (e.key === 'Escape') present.stop();
    else if (step) { e.preventDefault(); present.show(present.i + step); }
  },
};
document.addEventListener('keydown', present.keys);
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) present.stop(); });
$('#present-prev').addEventListener('click', () => present.show(present.i - 1));
$('#present-next').addEventListener('click', () => present.show(present.i + 1));
$('#present-exit').addEventListener('click', () => present.stop());

// ---------------------------------------------------------------- pages
function goto(page) {
  savePrefs({ page });
  if (page === 'original-results') {
    history.replaceState(null, '', '#original-results');
    renderOriginalResults();
  } else if (location.hash === '#original-results') history.replaceState(null, '', location.pathname + location.search);
  document.getElementById(page).scrollIntoView({ behavior: 'smooth', block: 'start' });
  if (page === 'console') setTimeout(() => $('#main').focus({ preventScroll: true }), 500);
}

// ---------------------------------------------------------------- start
// The static site reads the snapshot that `python -m webapp static` wrote from the live app's store.
async function staticData() {
  const read = async name => {
    const r = await fetch(`snapshot/${name}.json`);
    if (!r.ok) throw new Error(`Could not load the saved ${name}`);
    return r.json();
  };
  const [config, cameras, prefs, history] = await Promise.all(['config', 'cameras', 'prefs', 'history'].map(read));
  // a visitor's own choices apply until a new version is published with different defaults
  state.published = JSON.stringify(prefs);
  try {
    const { _published, ...mine } = JSON.parse(localStorage.getItem('shelfwatch-static-prefs') || '{}');
    if (_published === state.published) Object.assign(prefs, mine);
    else localStorage.removeItem('shelfwatch-static-prefs');
  } catch { /* use the published defaults */ }
  await loadStaticLibrary(cameras);                     // shelves, photos and zone edits added in this browser
  const ordered = (items, ids = []) => {
    const rank = new Map(ids.map((id, i) => [id, i]));
    return items.sort((a, b) => (rank.get(a.id) ?? ids.length) - (rank.get(b.id) ?? ids.length));
  };
  for (const cam of cameras) ordered(cam.scenarios, prefs.scenario_order?.[cam.id]);
  return [config, ordered(cameras, prefs.camera_order), prefs, history];
}

async function start() {
  const [config, cameras, prefs, history] = STATIC
    ? await staticData() : await Promise.all([api('/api/config'), api('/api/cameras'), api('/api/prefs'), api('/api/history')]);
  Object.assign(state, { config, cameras, prefs });
  for (const a of history) if (!a.settings?.dry_run) (state.history[keyOf(a.camera, a.scenario)] ||= []).push(a);

  applyTheme(localStorage.getItem('shelfwatch-theme') || prefs.theme || 'system');
  document.querySelectorAll('.theme-btn').forEach(b => b.addEventListener('click', toggleTheme));
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => applyTheme(document.documentElement.dataset.theme));

  renderOverview();
  $('#live-status').hidden = !live();
  const saved = $('#saved-status');
  saved.hidden = !STATIC;
  if (STATIC && config.exported) saved.lastChild.textContent = `Saved results · ${new Date(config.exported).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })}`;
  renderSidebar(); renderMain();
  addEventListener('resize', () => { clearTimeout(start.rz); start.rz = setTimeout(refreshOverlays, 150); });

  $('#present').addEventListener('click', () => present.start());
  $('#to-story').addEventListener('click', () => $('#chapter-list .chapter')?.scrollIntoView({ behavior: 'smooth', block: 'center' }));
  $('#add-shelf').addEventListener('click', () => openShelfForm());
  $('#to-overview').addEventListener('click', () => goto('overview'));
  $('#report-to-console').addEventListener('click', () => goto('console'));
  document.querySelectorAll('.open-report').forEach(button => button.addEventListener('click', () => goto('original-results')));
  const initialPage = location.hash === '#original-results' ? 'original-results' : prefs.page;
  if (initialPage === 'original-results') renderOriginalResults();
  if (['console', 'original-results'].includes(initialPage)) {
    document.getElementById(initialPage).scrollIntoView({ behavior: 'instant', block: 'start' });
  }
  // remember which page is in view when scrolling by hand
  const io = new IntersectionObserver(es => es.forEach(e => {
    if (e.isIntersecting && state.prefs.page !== e.target.id) {
      savePrefs({ page: e.target.id });
      if (e.target.id === 'original-results') renderOriginalResults();
    }
  }), { threshold: 0.6 });
  io.observe($('#console')); io.observe($('#overview')); io.observe($('#original-results'));

  // resume watching analyses that are still running (e.g. after a refresh)
  for (const cam of cameras) for (const s of cam.scenarios) {
    for (const a of state.history[keyOf(cam.id, s.id)] || []) if (a.status === 'running') poll(cam, s, a.id);
  }
}
start().catch(e => { document.body.prepend(el('p', { class: 'errbox' }, `Could not start: ${e.message}`)); });
