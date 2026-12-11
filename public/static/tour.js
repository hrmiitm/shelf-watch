'use strict';
// ---------------------------------------------------------------- guided tour
// A narrated walk through the page in under three minutes, told as a story: the problem, the idea, three real
// checks, the console for technical viewers, and which model to choose. The voice-over (static/tour/, rendered by
// `python -m webapp.tour_audio`) plays cue by cue while the page scrolls, a pointer moves and clicks, a glass
// spotlight frames what is said (blue to explain, red for a foreign item, green for all clear), phrases are marked,
// captions light up word by word and chapter titles mark each part. It reads the saved results already on the page
// and never calls a model. The Guided tour button opens a menu: the length, then Play (voice-over only) or Play
// with each person who has both a lip-synced presenter (avatars.json, from `python -m webapp.tour_avatar`) and a
// cloned voice (voices.json, from `python -m webapp.tour_voices`) under the same id; cloned voices keep each cue's
// timing, so face and voice stay in sync. Space pauses, the arrow keys move between parts, Esc leaves. The
// visitor's own choices (camera, scenario, model) are put back afterwards.
// Uses the page's helpers and state from app.js and run-report.js.

const TOUR_DIR = 'static/tour/';
const CANCEL = Symbol('tour cancelled');
const PARTS = { problem: 'The problem', idea: 'The idea', how: 'How it works', check1: 'Check 1 · Camouflage',
  check2: 'Check 2 · Two intruders', check3: 'Check 3 · All clear', console: 'Under the hood', results: 'Which model?',
  outro: 'Thank you' };
const QUICK_PARTS = { problem: 'The problem', solution: 'The solution', gemini: 'Gemini', jev: 'Jev', cost: 'The cost',
  end: 'Questions' };
const CLIENT_PARTS = { aisle: 'From an aisle walk to a shelf', checks: 'Three real checks', needs: 'What your store needs',
  cost: 'What it costs', start: 'How to start' };
const BRIEF_PARTS = { poc: 'What the proof of concept does', built: 'What we built', pilot: 'What the pilot needs',
  cost: 'What accuracy costs', decision: 'The pilot decision' };
// the tours: the one-minute story (files under quick/), the three-minute walk, and two pitches from the presenter
// scripts: one for a client, one for an internal management briefing. Scenes are filled in below.
const TOURS = { quick: { dir: `${TOUR_DIR}quick/`, parts: QUICK_PARTS, end: 'Any questions?' },
  full: { dir: TOUR_DIR, parts: PARTS, end: 'Thanks for watching' },
  client: { dir: `${TOUR_DIR}client/`, parts: CLIENT_PARTS, end: 'Questions?' },
  brief: { dir: `${TOUR_DIR}brief/`, parts: BRIEF_PARTS, end: 'Thanks for listening' } };
const partOf = id => id.split('-')[0];
const tourDir = () => TOURS[tour.kind].dir;

const tour = {
  on: false, paused: false, i: 0, token: 0, cues: [], clips: {}, voices: {}, marks: [], restore: null,
  now: 0, last: 0,                          // the tour's own clock, in ms: it stands still while paused
  voice: null, spotFor: null, cursorFor: null, frame: 0, ui: null, avatar: null,
  voiceDir: TOUR_DIR, menus: { avatars: {}, voices: {} }, part: null, lensFor: null, words: [], kind: 'quick',
};

// -- clock and waiting: everything waits on the tour clock, so pausing freezes the pointer, the voice and the timeline
function tick(t) {
  if (!tour.on) return;
  if (!tour.paused) tour.now += Math.min(100, t - (tour.last || t));
  tour.last = t;
  follow();
  syncPresenter();
  sayWords();
  progress();
  tour.frame = requestAnimationFrame(tick);
}
function until(pred, token, limit = Infinity) {
  const end = tour.now + limit;
  return new Promise((resolve, reject) => {
    const check = () => {
      if (token !== tour.token) return reject(CANCEL);
      const v = pred();
      if (v || tour.now >= end) return resolve(v);
      requestAnimationFrame(check);
    };
    check();
  });
}

// -- one spoken cue: plays its clip; without audio it keeps time from the clip's length so the tour still runs
function voiceFor(cue) {
  const clip = tour.clips[cue.id] || {};
  const seconds = clip.seconds || Math.max(2, cue.text.split(/\s+/).length / 2.6);
  let audio = tour.voices[cue.id];
  if (!audio && clip.v) {
    audio = tour.voices[cue.id] = new Audio(`${tour.voiceDir}audio/${cue.id}.mp3?v=${clip.v}`);
    audio.preload = 'auto';
  }
  const v = { cue, seconds, audio, started: null, failed: !audio, ended: false };
  if (audio) {
    audio.currentTime = 0;
    audio.onended = () => { v.ended = true; };
    audio.onerror = () => { v.failed = true; };
  }
  v.time = () => {
    if (v.started === null) return 0;
    const own = (tour.now - v.started) / 1000;
    if (v.failed || !v.audio) return own;
    if (v.audio.currentTime === 0 && own > 2) v.failed = true;    // the clip never started: keep time without it
    return v.audio.currentTime;
  };
  v.done = () => v.ended || (v.started !== null && (v.failed ? v.time() >= seconds : v.time() >= seconds + 1.5));
  v.start = () => {
    if (v.started !== null) return;
    v.started = tour.now;
    if (v.audio && !tour.paused) v.audio.play().catch(() => { v.failed = true; });
    presenterSay(cue);
  };
  return v;
}

// -- the overlay: spotlight, callout, pointer, captions bar
function buildUi() {
  const button = (label, path, onclick) => el('button', { class: 'icon-btn', 'aria-label': label, title: label, onclick },
    svgIcon(path));
  const play = button('Pause (Space)', PAUSE, () => togglePause());
  const ui = {
    spot: el('div', { class: 'tour-spot', 'aria-hidden': 'true' }),
    callout: el('div', { class: 'tour-callout tour-glass', 'aria-hidden': 'true' }),
    cursor: el('div', { class: 'tour-cursor', 'aria-hidden': 'true', innerHTML: CURSOR }),
    fill: el('span'),
    caption: el('p', { class: 'tour-caption', 'aria-live': 'polite' }),
    where: el('span', { class: 'tour-where mono' }),
    play,
    face: el('video', { muted: true, playsInline: true, preload: 'auto', disablePictureInPicture: true }),
    idle: el('video', { class: 'tour-idle', muted: true, playsInline: true, loop: true, preload: 'auto',
      disablePictureInPicture: true }),
    chapter: el('div', { class: 'tour-chapter tour-glass', 'aria-hidden': 'true' }),
    lens: el('div', { class: 'tour-lens', 'aria-hidden': 'true' }),
    ticks: el('div', { class: 'tour-ticks', 'aria-hidden': 'true' }),
    end: el('div', { class: 'tour-end tour-glass', role: 'dialog', 'aria-label': 'Tour finished', hidden: true }),
  };
  ui.face.muted = ui.idle.muted = true;                       // the voice comes from the audio clip, never the video
  ui.presenter = el('figure', { class: 'tour-presenter tour-glass resting', 'aria-hidden': 'true' },
    ui.idle, ui.face);
  ui.bar = el('nav', { class: 'tour-bar tour-glass', 'aria-label': 'Guided tour' },
    el('div', { class: 'tour-progress', 'aria-hidden': 'true' }, ui.fill, ui.ticks),
    ui.caption,
    el('div', { class: 'tour-controls' },
      button('Previous part (Left arrow)', PREV, () => jump(-1)), play, button('Next part (Right arrow)', NEXT, () => jump(1)),
      ui.where, el('span', { class: 'grow' }),
      el('button', { class: 'btn btn-ghost btn-sm', onclick: () => stopTour() }, 'Exit', el('kbd', {}, 'Esc'))));
  document.body.append(ui.spot, ui.lens, ui.callout, ui.chapter, ui.presenter, ui.cursor, ui.bar, ui.end);
  return ui;
}
const PAUSE = '<path d="M9 5v14M15 5v14"/>', PLAY = '<path d="M7 4.5v15l12-7.5z"/>';
const PREV = '<path d="m15 6-6 6 6 6"/>', NEXT = '<path d="m9 6 6 6-6 6"/>';
const CURSOR = '<svg viewBox="0 0 24 24" width="26" height="26"><path d="M5 3.2 19.2 12l-6.3 1.5 3.6 6.6-2.6 1.4-3.6-6.6L5.6 19z"/></svg>';
function svgIcon(path) {
  const s = sv('svg', { viewBox: '0 0 24 24', width: 16, height: 16, 'aria-hidden': 'true' });
  s.innerHTML = path;
  return s;
}

// a target is a node, a function giving a node (or several), so it survives re-renders; rects are unioned
const nodesOf = t => { const v = typeof t === 'function' ? t() : t; return (Array.isArray(v) ? v : [v]).filter(n => n?.isConnected); };
function rectOf(t) {
  const rs = nodesOf(t).map(n => n.getBoundingClientRect()).filter(r => r.width || r.height);
  if (!rs.length) return null;
  const left = Math.min(...rs.map(r => r.left)), top = Math.min(...rs.map(r => r.top));
  const right = Math.max(...rs.map(r => r.right)), bottom = Math.max(...rs.map(r => r.bottom));
  return { left, top, right, bottom, width: right - left, height: bottom - top };
}

// every frame: keep the spotlight, its callout and the pointer on their targets while the page moves
function follow() {
  const { ui } = tour;
  const s = tour.spotFor && rectOf(tour.spotFor.target);
  if (s) {
    const pad = tour.spotFor.pad;
    Object.assign(ui.spot.style, { left: `${s.left - pad}px`, top: `${s.top - pad}px`, width: `${s.width + pad * 2}px`, height: `${s.height + pad * 2}px` });
  }
  ui.spot.classList.toggle('on', !!s);
  const l = placeLens();
  const near = s && l ? { left: Math.min(s.left, l.left), top: Math.min(s.top, l.top), right: Math.max(s.right, l.right),
    bottom: Math.max(s.bottom, l.bottom) } : s || l;
  if (ui.callout.classList.contains('on')) placeCallout(near && { left: near.left - 14, top: near.top - 14, right: near.right + 14, bottom: near.bottom + 14 });
  const c = tour.cursorFor && rectOf(tour.cursorFor.target);
  if (c) {
    const [fx, fy] = tour.cursorFor.at;
    ui.cursor.style.transform = `translate(${c.left + c.width * fx}px, ${c.top + c.height * fy}px)`;
  }
}

// -- the presenter: one clip per cue, rendered from that cue's voice-over, so it is as long as the audio; the audio
// keeps time and the video follows it
function presenterSay(cue) {
  const clip = tour.avatar?.clips[cue.id], v = tour.ui.face;
  if (!clip) return;
  const src = `${tourDir()}avatars/${tour.avatar.id}/${cue.id}.mp4?v=${clip.v}`;
  if (!v.src.endsWith(src)) v.src = src;
  v.onloadedmetadata = () => { v.style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`; };   // the card takes the clip's shape
  v.currentTime = 0;
  tour.ui.presenter.classList.add('on');
  if (!tour.paused) v.play().catch(() => {});
}
function syncPresenter() {
  const { face, presenter } = tour.ui, voice = tour.voice;
  if (!tour.avatar || !presenter.classList.contains('on')) return;
  // between lines (scrolling, clicks, a pause after a punchline) the idle loop shows instead of a frozen frame: it
  // starts from the pose the line ended on, and the next line fades in over it
  const clip = voice && tour.avatar.clips[voice.cue.id], idle = tour.ui.idle;
  const speaking = !!clip && voice.started != null && !voice.ended && !face.ended && face.readyState >= 2;
  if (tour.avatar.idle) {
    presenter.classList.toggle('resting', !speaking);
    if (speaking) { if (!idle.paused && face.currentTime > 0.4) idle.pause(); }
    else {
      if (clip && (voice.ended || face.ended) && tour.idleFrom !== voice.cue.id) {
        tour.idleFrom = voice.cue.id;
        idle.currentTime = ((clip.start || 0) / 25 + clip.seconds) % tour.avatar.idle.seconds;
      }
      if (tour.paused) idle.pause(); else if (idle.paused) idle.play().catch(() => {});
    }
  }
  if (voice?.started != null && !voice.ended && !tour.paused && clip) {
    const t = voice.time(), behind = t - face.currentTime;
    // a large gap is jumped; a small one is closed by playing a little faster or slower, which the eye does not see
    if (t < face.duration - 0.05 && Math.abs(behind) > 0.25) face.currentTime = t;
    else face.playbackRate = Math.abs(behind) > 0.02 ? 1 + Math.max(-0.12, Math.min(0.12, behind * 2)) : 1;
    if (face.paused && t < face.duration - 0.05) face.play().catch(() => {});
  }
}
// the presenter stays at one fixed place, bottom right (app.css); scrolling, callouts and the lens keep clear of it
// the presenter's box while it is on screen, padded, or null
function presenterBox(pad = 12) {
  const p = tour.ui?.presenter;
  if (!tour.avatar || !p?.classList.contains('on')) return null;
  const r = p.getBoundingClientRect();
  return { left: r.left - pad, top: r.top - pad, right: innerWidth, bottom: innerHeight };
}
// move a box of size w x h at (x, y) off the presenter: above it if there is room, else to its left
function clearOfPresenter(x, y, w, h) {
  const p = presenterBox();
  if (!p || x + w <= p.left || y + h <= p.top) return [x, y];
  return p.top - h >= 16 ? [x, p.top - h] : [Math.max(16, p.left - w), y];
}

function placeCallout(r) {
  const box = tour.ui.callout, w = box.offsetWidth, h = box.offsetHeight, gap = 14;
  const W = innerWidth, H = innerHeight - (tour.ui.bar.offsetHeight + 40), m = 16;
  let x, y;
  if (!r) { x = (W - w) / 2; y = (H - h) / 2; }
  else if (r.right + gap + w < W - m) { x = r.right + gap; y = r.top + Math.min(24, r.bottom - r.top - h); }
  else if (r.left - gap - w > m) { x = r.left - gap - w; y = r.top + Math.min(24, r.bottom - r.top - h); }
  else if (r.bottom + gap + h < H) { x = r.left; y = r.bottom + gap; }
  else if (r.top - gap - h > m) { x = r.left; y = r.top - gap - h; }
  else { x = r.right - w - gap; y = r.top + gap; }                  // a large target: inside its top-right corner
  x = Math.max(m, Math.min(x, W - w - m)); y = Math.max(m, Math.min(y, H - h));
  [x, y] = clearOfPresenter(x, y, w, h);
  box.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

function scroller(node) {
  for (let p = node.parentElement; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY;
    if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight + 4) return p;
  }
  return null;
}
function spot(target, { pad = 10, flag = false, ok = false } = {}) {
  if (target && !tour.spotFor) {                                     // appear in place instead of sliding over
    tour.ui.spot.classList.add('jump');
    requestAnimationFrame(() => requestAnimationFrame(() => tour.ui.spot.classList.remove('jump')));
  }
  tour.spotFor = target ? { target, pad } : null;
  tour.ui.spot.classList.toggle('flag', flag);
  tour.ui.spot.classList.toggle('ok', ok);
}
function callout(c) {
  const box = tour.ui.callout;
  if (!c) { box.classList.remove('on'); return; }
  const tone = c.flag ? ' flag' : c.ok ? ' ok' : '';
  const stat = c.count && el('strong', { class: 'tour-stat' + tone });
  box.replaceChildren(...[c.eyebrow && el('span', { class: 'tour-eyebrow mono' + tone }, c.eyebrow), stat,
    el('b', {}, c.title), c.body && el('p', {}, c.body)].filter(Boolean));
  if (stat) countUp(stat, c.count);
  box.classList.remove('on');
  void box.offsetWidth;                                              // restart the entrance
  box.classList.add('on');
}
// a number that counts up in a callout: { to, of, suffix }
function countUp(node, { to, of, suffix = '' }) {
  const t0 = performance.now(), ms = reduceMotion() ? 0 : 900, dec = Number.isInteger(to) ? 0 : 1;
  const show = v => { node.textContent = `${v.toFixed(dec)}${suffix}${of ? ` of ${of}` : ''}`; };
  const step = t => {
    const k = ms ? Math.min(1, (t - t0) / ms) : 1;
    show(to * (1 - (1 - k) ** 3));
    if (k < 1 && node.isConnected) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// a magnifying lens beside an item, so a small find is easy to see: the photo under it, enlarged
function lens(img, box, zoom = 2.6) {
  tour.lensFor = img ? { img, box, zoom } : null;
  tour.ui.lens.classList.toggle('on', !!img);
}
function placeLens() {
  const l = tour.lensFor, node = l && nodesOf(l.img)[0], b = l && rectOf(l.box);
  if (!node || !b) { tour.ui.lens.classList.remove('on'); return null; }
  const r = node.getBoundingClientRect(), size = tour.ui.lens.offsetWidth || 200;
  const cx = b.left + b.width / 2 - r.left, cy = b.top + b.height / 2 - r.top;
  let x = b.right + 28, y = b.top - size * 0.6;                       // up and to the right of the item, if it fits
  if (x + size > innerWidth - 16) x = b.left - size - 28;
  y = Math.max(16, Math.min(y, innerHeight - tour.ui.bar.offsetHeight - size - 40));
  [x, y] = clearOfPresenter(x, y, size, size);
  Object.assign(tour.ui.lens.style, {
    transform: `translate(${Math.round(x)}px, ${Math.round(y)}px)`, backgroundImage: `url("${node.currentSrc || node.src}")`,
    backgroundSize: `${r.width * l.zoom}px ${r.height * l.zoom}px`,
    backgroundPosition: `${size / 2 - cx * l.zoom}px ${size / 2 - cy * l.zoom}px`,
  });
  return { left: x, top: y, right: x + size, bottom: y + size };
}

// chapter titles between parts: number and name, for a moment
function chapterCard(n, title) {
  const card = tour.ui.chapter;
  card.replaceChildren(el('span', { class: 'mono' }, String(n).padStart(2, '0')), el('b', {}, title));
  card.classList.remove('on'); void card.offsetWidth; card.classList.add('on');
  clearTimeout(card.timer);
  card.timer = setTimeout(() => card.classList.remove('on'), 2400);
}

// captions light up word by word, spread over the clip by length
function caption(text) {
  const words = text.split(/(\s+)/).filter(Boolean);
  let total = 0;
  tour.words = words.filter(w => w.trim()).map(w => { const span = el('span', {}, w); total += w.length + 1; return { span, at: total }; });
  for (const w of tour.words) w.at /= total;
  let k = 0;
  tour.ui.caption.replaceChildren(...words.map(w => (w.trim() ? tour.words[k++].span : w)));
}
function sayWords() {
  const v = tour.voice;
  if (!v || !tour.words.length) return;
  const f = v.started === null ? 0 : Math.min(1, (v.time() + 0.15) / Math.max(0.5, v.seconds));
  for (const w of tour.words) w.span.classList.toggle('said', w.at <= f + 0.02);
}

function pointTo(target, at = [0.5, 0.5]) {
  tour.cursorFor = target ? { target, at } : null;
  tour.ui.cursor.classList.toggle('on', !!target);
}

// highlight a phrase where it is written, with a marker sweep; undone when the part ends
function mark(root, phrase, tone = false) {
  const node = nodesOf(root)[0];
  if (!node || !phrase) return;
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let t; (t = walk.nextNode());) {
    const k = t.data.indexOf(phrase);
    if (k < 0) continue;
    const range = document.createRange();
    range.setStart(t, k); range.setEnd(t, k + phrase.length);
    const m = el('mark', { class: 'tour-mark' + (tone === true || tone === 'flag' ? ' flag' : tone === 'ok' ? ' ok' : '') });
    range.surroundContents(m);
    tour.marks.push(m);
    requestAnimationFrame(() => m.classList.add('on'));
    return;
  }
}
function unmark() {
  for (const m of tour.marks) {
    if (!m.isConnected) continue;
    const parent = m.parentNode;
    parent.replaceChild(document.createTextNode(m.textContent), m);
    parent.normalize();
  }
  tour.marks = [];
}

// -- what each cue does while it is spoken; c.at(seconds) waits for that point of the clip
const q = sel => () => document.querySelector(sel);
const qa = sel => () => [...document.querySelectorAll(sel)];
const chapter = n => () => document.querySelectorAll('#chapter-list .chapter')[n];
const frame = (n, k) => () => chapter(n)()?.querySelectorAll('.ch-frames figure')[k];
const story = n => storyChapters()[n];
// the zones a saved check flagged, as drawn on its later frame, in zone order
const hotZones = n => {
  const svg = frame(n, 1)()?.querySelector('svg');
  return svg ? [...svg.querySelectorAll('polygon.hot')].map(p => ({ p, id: p.nextElementSibling?.textContent || '' }))
    .sort((a, b) => a.id.localeCompare(b.id)) : [];
};
const hot = (n, k) => () => hotZones(n)[k]?.p;
const reasonOf = (n, k) => { const c = story(n), z = c?.flagged[k]; return sentence(c?.lead.zones.find(x => x.zone_id === z)?.reason || ''); };
const lastText = root => {
  const node = nodesOf(root)[0];
  if (!node) return '';
  const texts = [];
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let t; (t = walk.nextNode());) if (t.data.trim()) texts.push(t.data.trim());
  return texts.at(-1) || '';
};
const verdictOf = n => () => chapter(n)()?.querySelector('.ch-verdict');
// a check replays when it scrolls into view; on a short screen it may not, so replay it by hand
const replayed = async (c, n) => { if (!hot(n, 0)()) chapter(n)()?.replay?.(); await c.until(hot(n, 0), 3000); };
const tourCam = () => story(0)?.cam || state.cameras[0];
const tourScenario = () => { const cam = tourCam(), first = story(0)?.s; return cam.scenarios.find(s => s !== first) || first; };
const segBtn = label => () => [...document.querySelectorAll('.rb-actions .seg-btn')].find(b => b.textContent.trim() === label);
const modelText = key => state.config.models.find(m => m.key === key)?.label || key;
const rowsOf = () => [...document.querySelectorAll('.report-table tbody tr')];

// the item box drawn inside a flagged zone of a saved check, for the lens
const boxIn = (n, k) => () => {
  const z = hot(n, k)(), r = z?.getBoundingClientRect();
  return r && [...(frame(n, 1)()?.querySelectorAll('rect.sbox') || [])].find(b => {
    const q = b.getBoundingClientRect(), x = q.left + q.width / 2, y = q.top + q.height / 2;
    return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  });
};
const photoOf = n => () => frame(n, 1)()?.querySelector('img');
// a model's row in the results table: frames right and cost per frame, as shown on the page
const rowOf = label => rowsOf().find(r => r.querySelector('th')?.textContent.trim() === label);
const rightOf = label => { const m = rowOf(label)?.textContent.match(/(\d+) of (\d+)/); return m ? { to: +m[1], of: +m[2] } : null; };
const timesOf = label => parseFloat(rowOf(label)?.querySelector('.cost-bar b')?.textContent) || null;

const CUES = {
  // -- the problem: a title card, then the everyday story
  'problem-1': async c => {
    await c.scroll(q('#overview'), 'start');
    spot(q('.hero h1'), { pad: 14 }); pointTo(q('.hero h1'), [0.95, 0.9]);
    callout({ eyebrow: 'A three-minute tour', title: 'Shelf Watch', body: 'Cameras that notice when an item is in the wrong place' });
  },
  'problem-2': async c => {
    callout(null); unmark();
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.62, 0.18]);
    c.start(); await c.at(0.6); mark(q('.hero-text p'), 'Shoppers pick things up and put them back somewhere else.');
  },
  'problem-3': async c => {
    callout({ eyebrow: 'Today', title: 'Found on foot', body: 'Someone walks every aisle to spot what moved' });
  },

  // -- the idea
  'idea-1': async c => {
    callout(null); unmark();
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.75, 0.42]);
    await c.at(1.2); mark(q('.hero-text p'), 'each new frame from a shelf camera');
  },
  'idea-2': async c => {
    await c.at(2.2); mark(q('.hero-text p'), 'zone by zone');
    spot(q('.hero h1'), { pad: 14 }); pointTo(q('.hero h1'), [0.9, 0.85]);
    mark(q('.hero h1'), 'wrong shelf zone', 'flag');
  },
  'idea-3': async c => {
    spot(q('#phone .phone'), { pad: 8 }); pointTo(q('#phone .phone'), [0.2, 0.15]);
    callout({ eyebrow: 'Store alerts', title: 'Straight to the manager', body: 'On a phone, a laptop or any screen' });
  },
  'idea-4': async c => {
    const card = q('#phone .alert-card');
    spot(card, { pad: 6, flag: true }); pointTo(card, [0.55, 0.6]); callout(null);
    const tag = card()?.querySelector('.tag')?.textContent, cam = card()?.querySelector('.alert-cam')?.textContent;
    await c.at(0.5);
    callout({ eyebrow: [tag, cam].filter(Boolean).join(' · '), title: 'Which camera, which zone, what', body: card()?.querySelector('p')?.textContent, flag: true });
  },

  // -- how it works
  'how-2': async c => {
    unmark(); callout(null);
    await c.scroll(q('#how-steps'), 'center');
    await step(c, 0, 'Step 1 · once', 'One photo per camera', 'Zones drawn once, reused for every check');
  },
  'how-3': c => step(c, 1, 'Step 2 · every frame', 'Zone by zone', 'The same zone, in the approved photo and the new frame'),
  'how-4': async c => {
    await step(c, 2, 'Step 3 · alert', 'Foreign items only', 'Anything from another zone, or from anywhere else', true);
    await c.at(c.seconds * 0.45);
    callout({ eyebrow: 'Stays quiet', title: 'Gaps, restocks, lighting', body: 'Not foreign, so no alert', ok: true });
  },

  // -- check 1: a zucchini in camouflage, under a magnifying lens
  'check1-1': async c => {
    unmark(); callout(null); c.start();
    await c.scroll(chapter(0), 'center');
    spot(frame(0, 0)); pointTo(frame(0, 0), [0.5, 0.5]);
    callout({ eyebrow: 'Before', title: 'Approved shelf', body: 'Saved once, at setup' });
    await c.at(c.seconds * 0.55);
    spot(frame(0, 1)); pointTo(frame(0, 1), [0.3, 0.6]);
    callout({ eyebrow: 'After', title: 'Later frame', body: 'A new photo from the same camera' });
  },
  'check1-2': async c => {
    await replayed(c, 0);
    spot(hot(0, 0), { pad: 6, flag: true }); pointTo(hot(0, 0), [0.7, 0.35]);
    callout({ eyebrow: hotZones(0)[0]?.id, title: 'Something here does not belong', flag: true });
    mark(verdictOf(0), lastText(verdictOf(0)), 'flag');
    await c.at(c.seconds * 0.42);
    callout(null);
    const box = () => boxIn(0, 0)() || frame(0, 1)()?.querySelector('rect.sbox');
    spot(box, { pad: 10, flag: true }); pointTo(box, [0.95, 0.95]);
    lens(photoOf(0), box);
  },
  'check1-3': async c => {
    callout({ eyebrow: 'Found', title: reasonOf(0, 0) || 'Foreign item', body: 'Red outline: the zone. White box: the item.', flag: true });
  },

  // -- check 2: two intruders among fourteen zones
  'check2-1': async c => {
    unmark(); callout(null); lens(null); c.start();
    await c.scroll(chapter(1), 'center');
    await replayed(c, 1);
    spot(frame(1, 1)); pointTo(frame(1, 1), [0.5, 0.45]);
    const n = story(1);
    callout({ eyebrow: plural(n?.zones.length || 0, 'zone'), count: { to: n?.flagged.length || 0, suffix: ' flagged' }, title: 'Two intruders', flag: true });
  },
  'check2-2': c => zone(c, 1, 0),
  'check2-3': async c => {
    await zone(c, 1, 1);
    await c.at(c.seconds * 0.5);
    lens(null);
    spot(frame(1, 1), { ok: true }); pointTo(frame(1, 1), [0.5, 0.75]);
    const n = story(1), quiet = (n?.zones.length || 0) - (n?.flagged.length || 0);
    callout({ eyebrow: 'Everything else', title: `${quiet} zones stay quiet`, body: 'The manager knows exactly where to look', ok: true });
    mark(verdictOf(1), lastText(verdictOf(1)), 'flag');
  },

  // -- check 3: nothing to report, the hardest job
  'check3-1': async c => {
    unmark(); callout(null); lens(null); c.start();
    await c.scroll(chapter(2), 'center');
    spot(() => chapter(2)()?.querySelector('.ch-frames')); pointTo(frame(2, 1), [0.4, 0.4]);
    callout({ eyebrow: 'Check 3', title: plural(story(2)?.zones.length || 0, 'zone'), body: 'Rows of canned goods' });
  },
  'check3-2': async c => {
    await c.at(1.0);
    const head = () => chapter(2)()?.querySelector('.ch-head');
    spot(head, { pad: 10, ok: true }); pointTo(head, [0.6, 0.5]);
    mark(verdictOf(2), lastText(verdictOf(2)), 'ok');
    callout({ eyebrow: 'All clear', title: 'No alert sent', body: 'Every zone matches the approved shelf', ok: true });
  },
  'check3-3': async c => {
    callout({ eyebrow: 'Why it matters', title: 'Alerts people trust', body: 'Quiet when all is well, so every alert counts', ok: true });
  },

  // -- under the hood: the working console
  'console-1': async c => {
    unmark(); callout(null); spot(null);
    // start from another camera, so the pointer's click on the demo camera shows the change
    const other = state.cameras.find(x => x !== tourCam());
    if (other) selectCamera(other.id);
    c.start();
    await c.scroll(q('#console'), 'start');
    spot(q('#main'), { pad: -4 }); pointTo(q('#main h1'), [1, 1]);
    callout({ eyebrow: 'Under the hood', title: 'The working console', body: 'Cameras, photos and model answers in one place' });
  },
  'console-2': async c => {
    callout(null);
    spot(q('.sidebar'), { pad: -2 }); pointTo(q('.sidebar .cam'), [0.5, 0.5]);
    const more = q('.cam-more:not(.open) button');
    if (more()) { await c.at(0.6); await c.click(more); }
    const total = state.cameras.reduce((n, cam) => n + cam.scenarios.length, 0);
    callout({ eyebrow: 'Cameras', count: { to: state.cameras.length, suffix: ' cameras' }, title: `${total} scenarios`, body: 'Each camera fixed on one shelf' });
  },
  'console-3': async c => {
    callout(null); c.start();
    await c.click(() => document.querySelector(`.sidebar .cam[data-id="${tourCam().id}"]`));
    const base = q('.pair .pane:first-child');
    spot(base, { pad: 6 }); pointTo(base, [0.5, 0.55]);
    callout({ eyebrow: 'Setup, once', title: 'Baseline photo', body: 'With the zones marked' });
  },
  'console-4': async c => {
    callout(null); c.start();
    await c.click(() => document.querySelector(`.thumb.scen[data-id="${tourScenario().id}"]`));
    const later = q('.pair .pane:last-child');
    spot(later, { pad: 6 }); pointTo(later, [0.4, 0.55]);
    callout({ eyebrow: 'Each check', title: 'Only this frame is sent', body: 'With the zone numbers, nothing else' });
    await c.at(c.seconds * 0.7);
    spot(q('.pair'), { pad: 6 });
    callout({ eyebrow: 'On demand', title: 'No video, no tracking', body: 'A check runs only when asked' });
  },
  'console-5': async c => {
    callout(null); c.start();
    await c.scroll(q('.results'), 'center');
    await c.click(segBtn(modelText('jev')));
    spot(q('.results .rb-body'), { pad: 8 }); pointTo(q('.evidence'), [0.3, 0.4]);
    callout({ eyebrow: modelText('jev'), title: 'Yes or no per zone', body: 'A small decision model' });
  },
  'console-6': async c => {
    callout(null); c.start();
    await c.click(segBtn(modelText('gemini')));
    spot(q('.evidence'), { pad: 8 });
    callout({ eyebrow: modelText('gemini'), title: 'Box, name, confidence', body: 'A vision model that marks the item' });
    await c.at(c.seconds * 0.5);
    if (!document.querySelector('.evidence .finding.pinned')) await c.click(q('.evidence .finding'));
  },
  'console-7': async c => {
    callout(null); c.start();
    await c.scroll(q('.pair'), 'start');
    const later = q('.pair .pane:last-child .figure');
    spot(later, { pad: 4, flag: true }); pointTo(later, [0.5, 0.5]);
    await c.at(c.seconds * 0.4);
    await c.scroll(q('.results'), 'center');
    const finding = q('.evidence .finding');
    spot(finding, { pad: 8, flag: true }); pointTo(() => finding()?.querySelector('.score'), [0.5, 0.5]);
    mark(() => finding()?.querySelector('.finding-text'), finding()?.querySelector('.finding-text')?.textContent.trim(), 'flag');
    const score = parseFloat(finding()?.querySelector('.score')?.textContent);
    if (score) callout({ eyebrow: 'Confidence', count: { to: score, suffix: '%' }, title: 'The opposite case', flag: true });
  },
  'console-8': async c => {
    callout(null);
    spot(q('.refcheck'), { pad: 8, ok: true }); pointTo(q('.ref-chips'), [0.3, 0.5]);
    callout({ eyebrow: 'Scored', title: 'Against a hand-checked answer', body: 'Models see images and zone numbers only', ok: true });
  },

  // -- which model: accuracy, then cost, then the month's bill
  'results-1': async c => {
    unmark(); callout(null); spot(null); c.start();
    await renderOriginalResults();
    await c.until(q('.tradeoff-wrap'), 4000);
    await c.scroll(q('#original-results'), 'start');
    spot(q('.tradeoff-wrap'), { pad: 6 }); pointTo(q('.tradeoff-wrap'), [0.3, 0.3]);
    callout({ eyebrow: 'The trade-off', title: 'Higher is more accurate', body: 'Further left is cheaper' });
  },
  'results-2': async c => {
    callout(null);
    const dot = label => () => [...document.querySelectorAll('.tradeoff circle.hit')].find(h => h.getAttribute('aria-label').startsWith(`${label}:`));
    const hover = (label, on) => dot(label)()?.dispatchEvent(new Event(on ? 'mouseenter' : 'mouseleave'));
    const g = modelText('gemini'), j = modelText('jev'), w = modelText('qwen');
    spot(dot(g), { pad: 30, ok: true }); pointTo(dot(g), [0.6, 0.6]);
    await c.wait(500); hover(g, true);
    if (rightOf(g)) callout({ eyebrow: g, count: rightOf(g), title: 'frames exactly right', ok: true });
    await c.at(c.seconds * 0.55);
    hover(g, false);
    spot(() => [dot(j)(), dot(w)()], { pad: 30 }); pointTo(dot(j), [0.6, 0.6]);
    await c.wait(300); hover(j, true);
    if (rightOf(j)) callout({ eyebrow: `${j} and ${w}`, count: rightOf(j), title: 'frames exactly right' });
    await c.until(() => c.done(), Infinity); hover(j, false);
  },
  'results-3': async c => {
    callout(null); c.start();
    await c.scroll(q('.report-table'), 'center');
    const bars = qa('.report-table .cost-bar');
    spot(bars, { pad: 10, flag: true }); pointTo(() => bars().at(-1), [0.9, 0.5]);
    const g = modelText('gemini'), times = timesOf(g);
    callout({ eyebrow: 'Cost per frame', count: times ? { to: Math.round(times), suffix: '×' } : null, title: `${g} vs ${modelText('jev')}`, flag: true });
  },
  'results-4': async c => {
    callout(null);
    spot(q('.estimate-inputs'), { pad: 10 }); pointTo(q('.estimate-inputs input'), [0.5, 0.5]);
    await c.at(c.seconds * 0.3);
    const months = qa('.report-table .estimate-month');
    spot(months, { pad: 8 });
    const rows = rowsOf();
    for (let k = 0; k < rows.length; k++) {
      await c.at(c.seconds * (0.3 + 0.7 * k / rows.length));
      pointTo(() => months()[k], [0.6, 0.6]);
    }
    callout({ eyebrow: q('.est-group')()?.textContent.replace(/^Estimate · /, '') || 'Per month', title: rows.map(r => `${r.querySelector('th').textContent} ${r.querySelector('.estimate-month')?.textContent}`).join(' · '), body: 'Model fees per month' });
  },
  'results-5': async c => {
    spot(q('.report-table'), { pad: 10 }); pointTo(q('.report-table'), [0.5, 0.5]);
    callout({ eyebrow: 'Your call', title: 'Accuracy, or savings', body: 'Both fit a store budget' });
  },

  'outro-1': async c => {
    callout(null); spot(null); pointTo(null); c.start();
    await c.scroll(q('#overview'), 'start');
    spot(q('#phone .phone'), { pad: 8 }); pointTo(q('#phone .phone'), [0.3, 0.2]);
    callout({ eyebrow: 'Shelf Watch', title: 'Every zone watched', body: 'An alert only when something does not belong' });
  },
};

// -- the one-minute tour: the problem, the solution on a real shelf, what Gemini and Jev each answer, and the cost
const demoFrame = () => { selectCamera(tourCam().id); selectScenario(tourCam(), tourScenario().id); };
const finding = q('.evidence .finding');
const QUICK = {
  'problem-1': async c => {
    await c.scroll(q('#overview'), 'start');
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.62, 0.18]);
    await c.at(0.4); mark(q('.hero-text p'), 'Shoppers pick things up and put them back somewhere else.');
  },
  'problem-2': async c => {
    callout({ eyebrow: 'Today', title: 'Found on foot', body: 'Someone walks every aisle to spot what moved' });
  },
  'solution-1': async c => {
    unmark(); callout(null); c.start();
    await c.scroll(q('#how-steps'), 'center');
    const li = () => document.querySelectorAll('#how-steps li')[1];
    spot(li, { pad: 10 }); pointTo(() => li()?.querySelector('.how-icon'), [0.5, 0.5]);
    callout({ eyebrow: 'The solution', title: 'A vision model checks the shelf', body: 'From the cameras the store already has' });
  },
  'solution-2': async c => {
    callout(null); c.start();
    await c.scroll(chapter(0), 'center');
    spot(frame(0, 0)); pointTo(frame(0, 0), [0.5, 0.5]);
    callout({ eyebrow: 'Set once', title: 'How the shelf should look' });
    await c.at(c.seconds * 0.5);
    spot(frame(0, 1)); pointTo(frame(0, 1), [0.3, 0.6]);
    callout({ eyebrow: 'Each check', title: 'A new frame, zone by zone' });
  },
  'solution-3': async c => {
    callout(null);
    await replayed(c, 0);
    const box = () => boxIn(0, 0)() || frame(0, 1)()?.querySelector('rect.sbox');
    spot(box, { pad: 10, flag: true }); pointTo(box, [0.95, 0.95]);
    lens(photoOf(0), box);
    callout({ eyebrow: `Found · ${hotZones(0)[0]?.id || ''}`, title: reasonOf(0, 0) || 'Foreign item', flag: true });
  },
  'gemini-1': async c => {
    callout(null); lens(null); spot(null); c.start();
    demoFrame();
    await c.scroll(q('#console'), 'start');
    await c.click(segBtn(modelText('gemini')));
    if (!document.querySelector('.evidence .finding.pinned')) q('.evidence .finding')()?.click();
    await c.scroll(q('.pair'), 'start');
    const later = q('.pair .pane:last-child .figure');
    spot(later, { pad: 4, flag: true }); pointTo(later, [0.5, 0.5]);
    callout({ eyebrow: modelText('gemini'), title: 'Box, name, confidence', body: 'A vision model that explains itself', flag: true });
  },
  'gemini-2': async c => {
    callout(null); c.start();
    await c.scroll(q('.results'), 'center');                        // the answer row, clear of the presenter
    spot(finding, { pad: 8, flag: true }); pointTo(() => finding()?.querySelector('.score'), [0.5, 0.5]);
    await c.at(1.0);
    mark(() => finding()?.querySelector('.finding-text'), finding()?.querySelector('.finding-text')?.textContent.trim(), 'flag');
    const score = parseFloat(finding()?.querySelector('.score')?.textContent);
    callout({ eyebrow: modelText('gemini'), count: score ? { to: score, suffix: '%' } : null, title: finding()?.querySelector('.finding-text')?.textContent.trim() || 'Foreign item', flag: true });
  },
  'jev-1': async c => {
    unmark(); callout(null); c.start();
    await c.click(segBtn(modelText('jev')));
    spot(q('.results .rb-body'), { pad: 8 }); pointTo(q('.evidence'), [0.3, 0.4]);
    callout({ eyebrow: modelText('jev'), title: 'One number per zone', body: 'The probability that something does not belong' });
  },
  'jev-2': async c => {
    callout(null);
    spot(finding, { pad: 8, flag: true }); pointTo(() => finding()?.querySelector('.score'), [0.5, 0.5]);
    const score = parseFloat(finding()?.querySelector('.score')?.textContent);
    callout({ eyebrow: `${modelText('jev')} · ${finding()?.querySelector('.tag, .zone-tag')?.textContent || 'this zone'}`, count: score ? { to: score, suffix: '%' } : null, title: 'probability of a foreign item', flag: true });
  },
  'cost-1': async c => {
    unmark(); callout(null); spot(null); c.start();
    await renderOriginalResults();
    await c.until(q('.report-table'), 4000);
    await c.scroll(q('.report-table'), 'center');
    const row = label => () => rowOf(label);
    const g = modelText('gemini'), j = modelText('jev');
    spot(row(g), { pad: 6, ok: true }); pointTo(row(g), [0.32, 0.5]);
    if (rightOf(g)) callout({ eyebrow: g, count: rightOf(g), title: 'frames exactly right', ok: true });
    await c.at(c.seconds * 0.62);
    spot(row(j), { pad: 6 }); pointTo(row(j), [0.32, 0.5]);
    if (rightOf(j)) callout({ eyebrow: j, count: rightOf(j), title: 'frames exactly right' });
  },
  'cost-2': async c => {
    callout(null);
    const bars = qa('.report-table .cost-bar'), g = modelText('gemini'), j = modelText('jev'), times = timesOf(g);
    spot(bars, { pad: 10, flag: true }); pointTo(() => bars().at(-1), [0.9, 0.5]);
    callout({ eyebrow: 'Cost per frame', count: times ? { to: Math.round(times), suffix: '×' } : null, title: `${g} vs ${j}`, flag: true });
    await c.at(c.seconds * 0.4);
    const months = qa('.report-table .estimate-month');
    spot(months, { pad: 8 }); pointTo(() => months().at(-1), [0.6, 0.6]);
    const month = label => rowOf(label)?.querySelector('.estimate-month')?.textContent;
    callout({ eyebrow: q('.est-group')()?.textContent.replace(/^Estimate · /, '') || 'Per month', title: `${g} ${month(g)} · ${j} ${month(j)}`, body: 'Model fees per month' });
  },
  'end-1': async c => {
    callout(null); spot(null); pointTo(null); c.start();
    await c.scroll(q('#overview'), 'start');
    callout({ eyebrow: 'Shelf Watch', title: "That's all", body: 'Any questions?' });
  },
};

// -- the two pitches: the words are the presenter scripts; the scenes follow their screen notes
const monthOf = label => rowOf(label)?.querySelector('.estimate-month')?.textContent;
const perMonth = () => q('.est-group')()?.textContent.replace(/^Estimate · /, '') || 'Per month';
const checksAMonth = () => {
  const [cams, times] = [...document.querySelectorAll('.estimate-inputs input')].map(i => +i.value || 0);
  return cams && times ? cams * times * 30 : 0;
};
async function originalResults(c, target = q('.report-table')) {
  unmark(); callout(null); spot(null); lens(null); c.start();
  await renderOriginalResults();
  await c.until(q('.report-table'), 4000);
  await c.scroll(target, 'center');
}
async function toConsole(c) {
  unmark(); callout(null); spot(null); lens(null); c.start();
  demoFrame();
  await c.scroll(q('#console'), 'start');
}
const box0 = () => boxIn(0, 0)() || frame(0, 1)()?.querySelector('rect.sbox');

const CLIENT = {
  'aisle-1': async c => {
    await c.scroll(q('#overview'), 'start');
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.62, 0.18]);
    await c.at(0.4); mark(q('.hero-text p'), 'Shoppers pick things up and put them back somewhere else.');
  },
  'aisle-2': async c => {
    callout({ eyebrow: 'Today', title: 'Found on the next aisle walk', body: 'If someone happens to notice it' });
  },
  'aisle-3': async c => {
    unmark(); callout(null);
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.75, 0.42]);
    await c.at(1.0); mark(q('.hero-text p'), 'each new frame from a shelf camera');
    callout({ eyebrow: 'Shelf Watch', title: 'Your existing cameras', body: 'Telling staff where to look' });
  },
  'aisle-4': async c => {
    unmark(); callout(null);
    const card = q('#phone .alert-card');
    spot(card, { pad: 6, flag: true }); pointTo(card, [0.55, 0.6]);
    const tag = card()?.querySelector('.tag')?.textContent, cam = card()?.querySelector('.alert-cam')?.textContent;
    callout({ eyebrow: [tag, cam].filter(Boolean).join(' · '), title: 'Camera, section, item', body: card()?.querySelector('p')?.textContent, flag: true });
  },
  'aisle-5': async c => {
    callout(null); c.start();
    await c.scroll(q('#how-steps'), 'center');
    await step(c, 0, 'Setup, once', 'A photo of the stocked shelf', 'Product sections marked once');
  },
  'aisle-6': c => step(c, 1, 'Each check', 'New snapshot vs that photo', 'A vision model, section by section'),
  'checks-1': async c => {
    unmark(); callout(null); c.start();
    await c.scroll(chapter(0), 'center');
    spot(frame(0, 0), { ok: true }); pointTo(frame(0, 0), [0.5, 0.5]);
    callout({ eyebrow: 'On the left', title: 'Stocked correctly', ok: true });
  },
  'checks-2': async c => {
    callout(null);
    await replayed(c, 0);
    spot(frame(0, 1), { flag: true }); pointTo(frame(0, 1), [0.3, 0.6]);
    callout({ eyebrow: 'On the right', title: reasonOf(0, 0) || 'Something blends in', flag: true });
  },
  'checks-3': async c => {
    callout(null);
    spot(hot(0, 0), { pad: 6, flag: true }); pointTo(hot(0, 0), [0.7, 0.35]);
    callout({ eyebrow: hotZones(0)[0]?.id, title: 'Red outline: where to go', flag: true });
    await c.at(c.seconds * 0.5);
    callout(null);
    spot(box0, { pad: 10, flag: true }); pointTo(box0, [0.95, 0.95]);
    lens(photoOf(0), box0);
    callout({ eyebrow: 'White box', title: 'What to pick up', flag: true });
  },
  'checks-4': async c => {
    unmark(); callout(null); lens(null); c.start();
    await c.scroll(chapter(1), 'center');
    await replayed(c, 1);
    spot(frame(1, 1), { flag: true }); pointTo(hot(1, 0), [0.75, 0.4]);
    const n = story(1);
    callout({ eyebrow: plural(n?.zones.length || 0, 'section'), count: { to: n?.flagged.length || 0, suffix: ' flagged' }, title: 'Two items out of place', flag: true });
    mark(verdictOf(1), lastText(verdictOf(1)), 'flag');
  },
  'checks-5': async c => {
    unmark(); callout(null); c.start();
    await c.scroll(chapter(2), 'center');
    const head = () => chapter(2)()?.querySelector('.ch-head');
    spot(() => chapter(2)()?.querySelector('.ch-frames'), { ok: true }); pointTo(frame(2, 1), [0.4, 0.4]);
    mark(verdictOf(2), lastText(verdictOf(2)), 'ok');
    callout({ eyebrow: 'Canned goods', title: 'All clear', body: 'No alert sent', ok: true });
    await c.at(c.seconds * 0.6); spot(head, { pad: 10, ok: true });
  },
  'checks-6': async c => {
    callout({ eyebrow: 'Not an alert', title: 'Empty spots after a sale', body: 'Ordinary shelf activity', ok: true });
  },
  'checks-7': async c => {
    callout({ eyebrow: 'Alerts only for', title: 'Items that belong somewhere else', flag: true });
  },
  'needs-1': async c => {
    await toConsole(c);
    spot(q('.pair'), { pad: 6 }); pointTo(q('.pair .pane:last-child'), [0.4, 0.55]);
    callout({ eyebrow: 'For a pilot · 1', title: 'Clear, steady snapshots', body: 'Two frames from the same camera' });
  },
  'needs-2': async c => {
    callout({ eyebrow: 'For a pilot · 2', title: 'When to check', body: 'Scheduled rounds, or when staff ask' });
    await c.at(c.seconds * 0.6);
    callout({ eyebrow: 'For a pilot · 3', title: 'Where alerts appear', body: 'A phone, a laptop or any screen' });
  },
  'needs-3': async c => {
    callout({ eyebrow: 'In the cloud', title: 'No hardware in the store', body: 'The vision model runs remotely', ok: true });
  },
  'cost-1': async c => {
    await originalResults(c, q('.estimate-inputs'));
    spot(q('.estimate-inputs'), { pad: 10 }); pointTo(q('.estimate-inputs input'), [0.5, 0.5]);
    const n = checksAMonth();
    callout({ eyebrow: perMonth(), count: n ? { to: n, suffix: ' checks' } : null, title: 'a month' });
  },
  'cost-2': async c => {
    callout(null);
    const g = modelText('gemini'), cell = () => rowOf(g)?.querySelector('.estimate-month');
    spot(cell, { pad: 8 }); pointTo(cell, [0.6, 0.6]);
    callout({ eyebrow: perMonth(), title: `${g} ${monthOf(g)}`, body: 'Model processing per month' });
  },
  'cost-3': async c => {
    callout(null);
    const g = modelText('gemini'), row = () => rowOf(g);
    spot(row, { pad: 6, ok: true }); pointTo(row, [0.32, 0.5]);
    if (rightOf(g)) callout({ eyebrow: g, count: rightOf(g), title: 'test frames exactly right', body: 'And a box around the item', ok: true });
  },
  'cost-4': async c => {
    spot(q('.estimate-inputs'), { pad: 10 }); pointTo(q('.estimate-inputs input'), [0.5, 0.5]);
    callout({ eyebrow: 'Your store', title: 'Your cost will differ', body: 'Cameras, checks a day, your setup' });
  },
  'start-1': async c => {
    callout(null); spot(null); c.start();
    await c.scroll(q('#overview'), 'start');
    spot(q('#phone .phone'), { pad: 8 }); pointTo(q('#phone .phone'), [0.3, 0.2]);
    callout({ eyebrow: 'Start small', title: 'One aisle' });
  },
  'start-2': async c => {
    callout({ eyebrow: 'Over to you', title: 'Which shelf takes longest to check?' });
  },
};

const BRIEF = {
  'poc-1': async c => {
    await c.scroll(q('#overview'), 'start');
    const card = q('#phone .alert-card');
    spot(card, { pad: 6, flag: true }); pointTo(card, [0.55, 0.6]);
    callout({ eyebrow: 'Management briefing', title: 'A snapshot becomes a task', body: 'Something a store associate can act on', flag: true });
  },
  'poc-2': async c => {
    callout(null);
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.75, 0.42]);
    await c.at(1.0); mark(q('.hero-text p'), 'zone by zone');
    callout({ eyebrow: 'Each check', title: 'Stocked shelf vs later frame', body: 'Zones with something out of place are flagged' });
  },
  'poc-3': async c => {
    unmark(); callout(null); c.start();
    await c.scroll(chapter(0), 'center');
    await replayed(c, 0);
    spot(box0, { pad: 10, flag: true }); pointTo(box0, [0.95, 0.95]);
    lens(photoOf(0), box0);
    callout({ eyebrow: `Saved check 1 · ${hotZones(0)[0]?.id || ''}`, title: reasonOf(0, 0) || 'Foreign item', flag: true });
  },
  'poc-4': async c => {
    await toConsole(c);
    spot(q('#main'), { pad: -4 }); pointTo(q('#main h1'), [1, 1]);
    callout({ eyebrow: 'Today', title: 'The console runs these checks' });
  },
  'poc-5': async c => {
    callout(null); spot(null); c.start();
    await c.scroll(q('#overview'), 'start');
    spot(q('#phone .phone'), { pad: 8 }); pointTo(q('#phone .phone'), [0.3, 0.2]);
    callout({ eyebrow: 'Next', title: 'Results on staff phones', body: 'How an alert could reach the store' });
  },
  'built-1': async c => {
    await toConsole(c);
    const base = q('.pair .pane:first-child');
    spot(base, { pad: 6 }); pointTo(base, [0.5, 0.55]);
    callout({ eyebrow: 'Per camera', title: 'Approved frame and zones' });
  },
  'built-2': async c => {
    spot(q('.pair'), { pad: 6 }); pointTo(q('.pair .pane:last-child'), [0.4, 0.55]);
    callout({ eyebrow: 'One request per model', title: 'Two images and zone IDs', body: 'A whole-frame check' });
  },
  'built-3': async c => {
    callout(null); c.start();
    await c.scroll(q('.results'), 'center');
    await c.click(segBtn(modelText('jev')));
    spot(finding, { pad: 8, flag: true }); pointTo(() => finding()?.querySelector('.score'), [0.5, 0.5]);
    const score = parseFloat(finding()?.querySelector('.score')?.textContent);
    callout({ eyebrow: modelText('jev'), count: score ? { to: score, suffix: '%' } : null, title: 'One probability per zone', flag: true });
  },
  'built-4': async c => {
    callout(null); c.start();
    await c.click(segBtn(modelText('gemini')));
    if (!document.querySelector('.evidence .finding.pinned')) q('.evidence .finding')()?.click();
    spot(q('.evidence'), { pad: 8, flag: true }); pointTo(() => finding()?.querySelector('.finding-text'), [0.3, 0.5]);
    mark(() => finding()?.querySelector('.finding-text'), finding()?.querySelector('.finding-text')?.textContent.trim(), 'flag');
    callout({ eyebrow: modelText('gemini'), title: 'A box and a short explanation', flag: true });
  },
  'built-5': async c => {
    unmark();
    spot(q('.results'), { pad: 8 }); pointTo(q('.results'), [0.5, 0.2]);
    callout({ eyebrow: 'Same workflow', title: 'Verdict, latency, billed cost', body: 'Recorded for every run' });
  },
  'pilot-1': async c => {
    callout(null); c.start();
    await c.scroll(q('.pair'), 'start');
    spot(q('.pair'), { pad: 6 }); pointTo(q('.pair .pane:last-child'), [0.5, 0.5]);
    callout({ eyebrow: 'Pilot engineering', title: 'Reliable snapshots', body: 'And scheduled checks' });
  },
  'pilot-2': async c => {
    callout({ eyebrow: 'Pilot engineering', title: 'Fresh baselines, existing alerts', body: 'New photo when the layout changes' });
  },
  'cost-1': async c => {
    await originalResults(c);
    const g = modelText('gemini'), row = () => rowOf(g);
    spot(row, { pad: 6, ok: true }); pointTo(row, [0.32, 0.5]);
    if (rightOf(g)) callout({ eyebrow: g, count: rightOf(g), title: 'frames exactly right', ok: true });
  },
  'cost-2': async c => {
    const j = modelText('jev'), w = modelText('qwen');
    spot(() => [rowOf(j), rowOf(w)], { pad: 6 }); pointTo(() => rowOf(j), [0.32, 0.5]);
    if (rightOf(j)) callout({ eyebrow: `${j} and ${w}`, count: rightOf(j), title: 'frames exactly right' });
  },
  'cost-3': async c => {
    spot(q('.report-table'), { pad: 10 });
    callout({ eyebrow: 'Strict scoring', title: 'Exactly the reference zones', body: 'Or the frame counts as wrong' });
  },
  'cost-4': async c => {
    callout(null);
    const bars = qa('.report-table .cost-bar'), g = modelText('gemini'), times = timesOf(g);
    spot(bars, { pad: 10, flag: true }); pointTo(() => bars().at(-1), [0.9, 0.5]);
    callout({ eyebrow: 'Cost per check', count: times ? { to: Math.round(times), suffix: '×' } : null, title: `${g} vs ${modelText('jev')}`, flag: true });
  },
  'cost-5': async c => {
    callout(null);
    const months = qa('.report-table .estimate-month');
    spot(months, { pad: 8 }); pointTo(() => months().at(-1), [0.6, 0.6]);
    const rows = rowsOf().map(r => r.querySelector('th')?.textContent.trim());
    callout({ eyebrow: perMonth(), title: rows.map(m => `${m} ${monthOf(m)}`).join(' · '), body: 'Model fees per month' });
  },
  'cost-6': async c => {
    callout({ eyebrow: 'Billed, not list price', title: 'What the provider charged', body: 'For model tokens' });
  },
  'cost-7': async c => {
    callout({ eyebrow: 'Not included', title: 'Hosting and integration', body: 'Estimated separately' });
  },
  'decision-1': async c => {
    callout(null); c.start();
    await c.scroll(q('#original-results'), 'start');
    spot(q('.tradeoff-wrap'), { pad: 6 }); pointTo(q('.tradeoff-wrap'), [0.3, 0.3]);
    callout({ eyebrow: 'The ask', title: 'A one-aisle pilot' });
  },
  'decision-2': async c => {
    callout({ eyebrow: 'Phase 1', title: `${modelText('jev')} on sample images`, body: 'A frame through the system, an alert delivered' });
  },
  'decision-3': async c => {
    callout({ eyebrow: 'Phase 2', title: `${modelText('jev')} and ${modelText('gemini')}, same frames`, body: 'Fresh, labelled by staff' });
  },
  'decision-4': async c => {
    callout({ eyebrow: 'Compare', title: 'Misses · false alarms', body: 'Turnaround time and cost per check' });
  },
  'decision-5': async c => {
    callout({ eyebrow: 'Then decide', title: 'What the store can act on', body: 'Reliably', ok: true });
  },
};

async function step(c, k, eyebrow, title, body, flag = false) {
  const li = () => document.querySelectorAll('#how-steps li')[k];
  spot(li, { pad: 10, flag }); pointTo(() => li()?.querySelector('.how-icon'), [0.5, 0.5]);
  mark(() => li()?.querySelector('h3'), li()?.querySelector('h3')?.textContent, flag && 'flag');
  callout({ eyebrow, title, body, flag });
}
async function zone(c, n, k) {
  await replayed(c, n);
  spot(hot(n, k), { pad: 6, flag: true }); pointTo(hot(n, k), [0.75, 0.4]);
  callout({ eyebrow: hotZones(n)[k]?.id, title: reasonOf(n, k) || 'Foreign item', flag: true });
  lens(boxIn(n, k)() ? photoOf(n) : null, boxIn(n, k));
}

// -- running the cues
function context(cue, voice, token) {
  const c = {
    seconds: voice.seconds,
    start: () => voice.start(),
    done: () => voice.done(),
    wait: ms => until(() => false, token, ms),
    until: (pred, limit = 4000) => until(pred, token, limit),
    at: seconds => { voice.start(); return until(() => voice.time() >= seconds || voice.done(), token); },
    async scroll(target, block = 'center') {
      const node = nodesOf(target)[0];
      if (!node) return;
      // scroll the nearest scrolling box (the console's main pane) or the page, keeping the target above the captions
      const box = scroller(node), behavior = reduceMotion() ? 'auto' : 'smooth';
      const r = node.getBoundingClientRect(), b = box ? box.getBoundingClientRect() : { top: 0, bottom: innerHeight };
      const bottom = Math.min(b.bottom, innerHeight - tour.ui.bar.offsetHeight - 36, (presenterBox()?.top ?? Infinity) - 12);
      const offset = block === 'start' ? 0 : Math.max(12, (bottom - b.top - r.height) / 2);
      const delta = r.top - b.top - offset;
      if (Math.abs(delta) < 4) return;
      if (Math.abs(delta) > 60) { spot(null); callout(null); tour.cursorFor = null; }  // fresh start after a long move
      if (box) box.scrollTo({ top: box.scrollTop + delta, behavior });
      else window.scrollTo({ top: scrollY + delta, behavior });
      let last = null, still = 0;                                     // wait until the page stops moving
      await until(() => {
        const r = node.getBoundingClientRect().top;
        still = last !== null && Math.abs(r - last) < 0.5 ? still + 1 : 0;
        last = r;
        return still > 6;
      }, token, 2200);
    },
    async click(target) {
      const node = nodesOf(target)[0];
      if (!node) return;
      pointTo(target, [0.5, 0.55]);
      await c.wait(reduceMotion() ? 50 : 850);
      const r = rectOf(target);
      if (r) {
        const ripple = el('span', { class: 'tour-ripple', style: `left:${r.left + r.width / 2}px;top:${r.top + r.height * 0.55}px` });
        document.body.append(ripple);
        setTimeout(() => ripple.remove(), 700);
      }
      tour.ui.cursor.classList.add('press');
      await c.wait(140);
      tour.ui.cursor.classList.remove('press');
      nodesOf(target)[0]?.click();
      await c.wait(250);
    },
  };
  return c;
}

async function runCue(i, token) {
  const cue = tour.cues[i];
  const part = partOf(cue.id), parts = [...new Set(tour.cues.map(x => partOf(x.id)))], names = TOURS[tour.kind].parts;
  tour.ui.where.textContent = `${parts.indexOf(part) + 1} / ${parts.length} · ${names[part] || part}`;
  if (part !== tour.part) {
    tour.part = part;
    if (i) chapterCard(parts.indexOf(part) + 1, names[part] || part);
  }
  caption(cue.text);
  const voice = tour.voice = voiceFor(cue);
  const c = context(cue, voice, token);
  const act = { quick: QUICK, full: CUES, client: CLIENT, brief: BRIEF }[tour.kind]?.[cue.id];
  // the cue's own preparation (scrolling, clicks) comes first; the voice starts when it calls c.at or c.start,
  // or once the preparation is done
  const acting = act ? Promise.resolve().then(() => act(c)) : Promise.resolve();
  acting.catch(() => {});
  await Promise.race([acting, until(() => voice.started !== null, token)]);
  voice.start();
  await until(() => voice.done(), token);
  await acting;
  const next = tour.cues[i + 1];
  const breath = !next ? 1200 : partOf(next.id) !== part ? 450 : 120;   // a breath between cues, longer after a punchline
  await until(() => false, token, breath + (cue.pause || 0));
}

async function runFrom(i) {
  const token = ++tour.token;
  tour.i = i;
  try {
    for (; tour.i < tour.cues.length; tour.i++) {
      await runCue(tour.i, token);
      progress();
    }
    await endCard(token);
  } catch (e) {
    if (e !== CANCEL) { console.error(e); stopTour(); }
  }
}

// the last word: replay, or stay and explore; the tour closes by itself after a while
async function endCard(token) {
  const end = tour.ui.end;
  let choice = null;
  end.replaceChildren(el('b', {}, TOURS[tour.kind].end),
    el('p', {}, 'Every result in this tour is a real, saved model run.'),
    el('div', { class: 'tour-end-actions' },
      el('button', { class: 'btn btn-sm', onclick: () => { choice = 'replay'; } }, 'Replay the tour'),
      el('button', { class: 'btn btn-ghost btn-sm', onclick: () => { choice = 'explore'; } }, 'Explore on my own')));
  end.hidden = false;
  callout(null); spot(null); pointTo(null);
  await until(() => choice, token, 20000);
  end.hidden = true;
  stopTour();
  if (choice === 'replay') startTour();
}

function progress() {
  const total = tour.cues.reduce((s, cue) => s + (tour.clips[cue.id]?.seconds || 3), 0);
  const done = tour.cues.slice(0, tour.i).reduce((s, cue) => s + (tour.clips[cue.id]?.seconds || 3), 0);
  const now = tour.voice ? Math.min(tour.voice.time(), tour.voice.seconds) : 0;
  tour.ui.fill.style.width = `${Math.min(100, (done + now) / total * 100)}%`;
}
function drawTicks() {
  const total = tour.cues.reduce((s, cue) => s + (tour.clips[cue.id]?.seconds || 3), 0);
  let at = 0;
  const ticks = [];
  tour.cues.forEach((cue, k) => {
    if (k && partOf(cue.id) !== partOf(tour.cues[k - 1].id)) ticks.push(el('i', { style: `left:${(at / total) * 100}%` }));
    at += tour.clips[cue.id]?.seconds || 3;
  });
  tour.ui.ticks.replaceChildren(...ticks);
}

function silence() {
  if (tour.voice?.audio) tour.voice.audio.pause();
  tour.ui?.face.pause();
  tour.idleFrom = null;
  tour.voice = null;
}

function jump(dir) {
  const firsts = [];
  tour.cues.forEach((cue, k) => { if (!k || partOf(tour.cues[k - 1].id) !== partOf(cue.id)) firsts.push(k); });
  const here = firsts.findLastIndex(k => k <= tour.i);
  // back: to the start of this part, or of the one before when this part has only just begun
  const target = dir > 0 ? firsts[here + 1] : firsts[tour.i > firsts[here] ? here : Math.max(0, here - 1)];
  if (target === undefined) return stopTour();
  silence(); unmark(); callout(null); lens(null);
  tour.ui.end.hidden = true; tour.ui.chapter.classList.remove('on');
  if (tour.paused) togglePause();
  runFrom(target);
}

function togglePause() {
  tour.paused = !tour.paused;
  const a = tour.voice?.audio;
  if (a && tour.voice.started !== null && !tour.voice.ended) { if (tour.paused) a.pause(); else a.play().catch(() => {}); }
  if (tour.paused) tour.ui.face.pause();                                  // syncPresenter starts it again
  tour.ui.play.replaceChildren(svgIcon(tour.paused ? PLAY : PAUSE));
  tour.ui.play.setAttribute('aria-label', tour.paused ? 'Play (Space)' : 'Pause (Space)');
  tour.ui.play.title = tour.ui.play.getAttribute('aria-label');
  document.documentElement.classList.toggle('tour-paused', tour.paused);
}

function tourKeys(e) {
  if (!tour.on || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.target.closest?.('input, select, textarea')) return;
  const act = { ' ': togglePause, k: togglePause, Escape: stopTour, ArrowRight: () => jump(1), ArrowLeft: () => jump(-1) }[e.key];
  if (act) { e.preventDefault(); e.stopPropagation(); act(); }
}

async function startTour() {
  if (tour.on) return;
  if (present.on) present.stop();
  tour.on = true;
  tour.paused = false; tour.now = 0; tour.last = 0;
  tour.ui ||= buildUi();
  tour.ui.bar.hidden = false;
  tour.ui.caption.textContent = 'Loading the voice-over';
  tour.ui.end.hidden = true;
  // the visitor's choices, put back when the tour ends
  const p = state.prefs;
  tour.restore = { camera: p.camera, view: p.view, model: p.model, models_shown: p.models_shown, cameras_open: p.cameras_open,
    show_zones: p.show_zones, runs: p.runs, pinned: state.pinned };
  savePrefs({ models_shown: [...new Set([...(p.models_shown || PREFERRED), 'jev', 'gemini'])], show_zones: true });
  document.documentElement.classList.add('presenting', 'touring');
  try { await document.documentElement.requestFullscreen?.(); } catch { /* full screen refused: tour in the window */ }
  tour.frame = requestAnimationFrame(tick);
  try {
    const { avatar, voice, kind } = tourChoice();
    tour.kind = kind;
    const read = async name => (await fetch(`${tourDir()}${name}.json`, { cache: 'no-cache' })).json();
    const voiceDir = voice === 'original' ? tourDir() : `${tourDir()}voices/${voice}/`;
    const [script, clips] = await Promise.all([read('narration'),
      read(voice === 'original' ? 'clips' : `voices/${voice}/clips`).catch(() => ({}))]);
    if (voiceDir !== tour.voiceDir) { tour.voices = {}; tour.voiceDir = voiceDir; }   // audio elements of another voice
    tour.cues = script.cues; tour.clips = clips;
    const a = tour.menus.avatars[avatar];
    tour.avatar = a?.clips ? { ...a, id: avatar } : null;
    const idle = tour.avatar?.idle;                 // between lines the presenter keeps moving, mouth closed
    if (idle) {
      const { idle: v, face } = tour.ui;
      v.onloadedmetadata = () => { face.style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`; };
      v.onloadeddata = () => { if (tour.on && tour.avatar) tour.ui.presenter.classList.add('on'); };   // no black card
      v.src = `${tourDir()}avatars/${avatar}/idle.mp4?v=${idle.v}`;
    }
    else tour.ui.idle.removeAttribute('src');
    tour.idleFrom = null;
    if (!idle) tour.ui.presenter.classList.remove('on');
    tour.part = null;
    drawTicks();
  } catch {
    toast('The guided tour could not load', true);
    return stopTour();
  }
  for (const cue of tour.cues) voiceFor(cue);                          // start fetching every clip now
  const first = tour.voices[tour.cues[0].id];
  if (first) await new Promise(r => { first.addEventListener('canplaythrough', r, { once: true }); setTimeout(r, 4000); });
  if (!tour.on) return;
  runFrom(0);
}

function stopTour() {
  if (!tour.on) return;
  tour.on = false; tour.token++;
  silence(); unmark(); callout(null); spot(null); pointTo(null); lens(null);
  tour.ui.end.hidden = true; tour.ui.chapter.classList.remove('on'); tour.words = [];
  cancelAnimationFrame(tour.frame);
  tour.ui.bar.hidden = true;
  tour.ui.spot.classList.remove('on');
  tour.ui.presenter.classList.remove('on');
  tour.ui.face.removeAttribute('src'); tour.ui.face.load();
  tour.ui.idle.pause(); tour.ui.idle.removeAttribute('src'); tour.ui.idle.load();
  document.documentElement.classList.remove('presenting', 'touring', 'tour-paused');
  if (tour.paused) togglePause();
  if (document.fullscreenElement) document.exitFullscreen?.();
  const { pinned, ...prefs } = tour.restore || {};
  if (tour.restore) {
    savePrefs(prefs);
    state.pinned = pinned; state.focus = null;
    renderSidebar(); renderMain();
  }
}

// -- the tour menu: the Guided tour button opens it; pick a length, then play with the voice-over alone or with an
// AI presenter. A presenter is offered only with their own cloned voice (avatars.json and voices.json share the id).
const MENU = $('#tour-menu'), MENU_BTN = $('#tour');
const PICK = { kind: 'quick', avatar: 'none', voice: 'original' };
function tourChoice() { return { ...PICK, kind: TOURS[PICK.kind] ? PICK.kind : 'full' }; }
// tours.json lists the tours offered, in order, each with its menu label and an optional group heading
let OFFERED = [];
async function loadOffered() {
  try { OFFERED = (await (await fetch(`${TOUR_DIR}tours.json`, { cache: 'no-cache' })).json()).tours || []; }
  catch { OFFERED = []; }
  OFFERED = OFFERED.filter(t => TOURS[t.id]);
  if (!OFFERED.length) OFFERED = [{ id: 'full', label: '3 minutes' }];
  const groups = [];
  for (const t of OFFERED) {
    if (!groups.length || groups.at(-1).name !== (t.group || '')) groups.push({ name: t.group || '', tours: [] });
    groups.at(-1).tours.push(t);
  }
  MENU?.querySelector('.tour-kinds')?.replaceChildren(...groups.flatMap(g => [
    g.name && el('span', { class: 'tour-group' }, g.name),
    el('div', { class: 'seg tour-len', role: 'group', 'aria-label': g.name || 'Tour' },
      ...g.tours.map(t => el('button', { class: 'seg-btn', 'data-kind': t.id, 'aria-pressed': 'false' }, t.label)))].filter(Boolean)));
}
function pickKind(kind) {
  PICK.kind = OFFERED.some(t => t.id === kind) ? kind : OFFERED[0]?.id || 'full';
  for (const b of MENU?.querySelectorAll('[data-kind]') || []) {
    const on = b.dataset.kind === PICK.kind;
    b.classList.toggle('sel', on); b.setAttribute('aria-pressed', String(on));
  }
  try { localStorage.setItem('tour-kind', PICK.kind); } catch { /* private mode */ }
  return loadMenus();
}
async function loadMenus() {
  const read = async name => (await fetch(`${tourDir()}${name}.json`, { cache: 'no-cache' })).json();
  const [avatars, voices] = await Promise.all([read('avatars').catch(() => ({})), read('voices').catch(() => ({}))]);
  tour.menus = { avatars: avatars.avatars || {}, voices: voices.voices || {} };
  const { avatars: faces, voices: clones } = tour.menus;
  const row = (presenter, voice, name, note) => el('button', { class: 'tour-play ai', 'data-presenter': presenter, 'data-voice': voice },
    el('span', { class: 'tour-play-icon', 'aria-hidden': 'true' }), el('span', { class: 'menu-name' }, name, el('small', {}, note)));
  // a person with a face and a voice plays as both; a cloned voice without a face plays as the voice alone
  const people = Object.entries(faces).filter(([id, a]) => a.clips && clones[id])
    .map(([id, a]) => row(id, id, `Play with ${a.label.split(' ')[0]} (AI)`, 'Cloned voice and lip-synced face'));
  const voiceOnly = Object.entries(clones).filter(([id]) => id !== 'original' && !faces[id]?.clips)
    .map(([id, v]) => row('none', id, `Play in ${v.label}'s voice (AI)`, 'Cloned voice, no presenter'));
  MENU?.querySelector('.tour-ai')?.replaceChildren(...people, ...voiceOnly);
}
function openMenu(open) {
  if (!MENU) return;
  MENU.hidden = !open; MENU_BTN?.setAttribute('aria-expanded', String(open));
  if (open) MENU.querySelector('.tour-len .sel')?.focus();
}
MENU_BTN?.addEventListener('click', e => { e.stopPropagation(); openMenu(MENU.hidden); });
MENU?.addEventListener('click', e => {
  e.stopPropagation();
  const len = e.target.closest('[data-kind]');
  if (len) return pickKind(len.dataset.kind);
  const play = e.target.closest('.tour-play');
  if (!play) return;
  PICK.avatar = play.dataset.presenter; PICK.voice = play.dataset.voice;
  openMenu(false);
  startTour();
});
document.addEventListener('click', () => openMenu(false));
document.addEventListener('keydown', e => { if (e.key === 'Escape' && MENU && !MENU.hidden) { openMenu(false); MENU_BTN?.focus(); } });
loadOffered().then(() => {
  let kind = new URLSearchParams(location.search).get('tour');
  if (!OFFERED.some(t => t.id === kind)) try { kind = localStorage.getItem('tour-kind'); } catch { /* private mode */ }
  pickKind(kind);
});

document.addEventListener('keydown', tourKeys, true);
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && tour.on) stopTour(); });
