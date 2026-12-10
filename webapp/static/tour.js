'use strict';
// ---------------------------------------------------------------- guided tour
// A narrated walk through the page, about three and a half minutes: the voice-over (static/tour/, rendered by
// `python -m webapp.tour_audio`) plays cue by cue while the page scrolls, a pointer moves and clicks, a glass
// spotlight frames what is being said and phrases are marked. It reads the saved results already on the page and
// never calls a model. Space pauses, the arrow keys move between parts, Esc leaves. The visitor's own choices
// (camera, scenario, model) are put back afterwards.
// Uses the page's helpers and state from app.js and run-report.js.

const TOUR_DIR = 'static/tour/';
const CANCEL = Symbol('tour cancelled');
const PARTS = { idea: 'The idea', how: 'How it works', check1: 'Saved check 1', check2: 'Saved check 2',
  check3: 'Saved check 3', console: 'Console', results: 'Original results', outro: 'Thank you' };
const partOf = id => id.split('-')[0];

const tour = {
  on: false, paused: false, i: 0, token: 0, cues: [], clips: {}, voices: {}, marks: [], restore: null,
  now: 0, last: 0,                          // the tour's own clock, in ms: it stands still while paused
  voice: null, spotFor: null, cursorFor: null, frame: 0, ui: null,
};

// -- clock and waiting: everything waits on the tour clock, so pausing freezes the pointer, the voice and the timeline
function tick(t) {
  if (!tour.on) return;
  if (!tour.paused) tour.now += Math.min(100, t - (tour.last || t));
  tour.last = t;
  follow();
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
    audio = tour.voices[cue.id] = new Audio(`${TOUR_DIR}audio/${cue.id}.mp3?v=${clip.v}`);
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
  };
  ui.bar = el('nav', { class: 'tour-bar tour-glass', 'aria-label': 'Guided tour' },
    el('div', { class: 'tour-progress', 'aria-hidden': 'true' }, ui.fill),
    ui.caption,
    el('div', { class: 'tour-controls' },
      button('Previous part (Left arrow)', PREV, () => jump(-1)), play, button('Next part (Right arrow)', NEXT, () => jump(1)),
      ui.where, el('span', { class: 'grow' }),
      el('button', { class: 'btn btn-ghost btn-sm', onclick: () => stopTour() }, 'Exit', el('kbd', {}, 'Esc'))));
  document.body.append(ui.spot, ui.callout, ui.cursor, ui.bar);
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
  if (ui.callout.classList.contains('on')) placeCallout(s && { left: s.left - 14, top: s.top - 14, right: s.right + 14, bottom: s.bottom + 14 });
  const c = tour.cursorFor && rectOf(tour.cursorFor.target);
  if (c) {
    const [fx, fy] = tour.cursorFor.at;
    ui.cursor.style.transform = `translate(${c.left + c.width * fx}px, ${c.top + c.height * fy}px)`;
  }
}

function placeCallout(r) {
  const box = tour.ui.callout, w = box.offsetWidth, h = box.offsetHeight, gap = 14;
  const W = innerWidth, H = innerHeight - (tour.ui.bar.offsetHeight + 40), m = 16;
  let x, y;
  if (!r || box.classList.contains('center')) { x = (W - w) / 2; y = (H - h) / 2; }
  else if (r.right + gap + w < W - m) { x = r.right + gap; y = r.top + Math.min(24, r.bottom - r.top - h); }
  else if (r.left - gap - w > m) { x = r.left - gap - w; y = r.top + Math.min(24, r.bottom - r.top - h); }
  else if (r.bottom + gap + h < H) { x = r.left; y = r.bottom + gap; }
  else if (r.top - gap - h > m) { x = r.left; y = r.top - gap - h; }
  else { x = r.right - w - gap; y = r.top + gap; }                  // a large target: inside its top-right corner
  x = Math.max(m, Math.min(x, W - w - m)); y = Math.max(m, Math.min(y, H - h));
  box.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

function scroller(node) {
  for (let p = node.parentElement; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p).overflowY;
    if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight + 4) return p;
  }
  return null;
}
function spot(target, { pad = 10, flag = false } = {}) {
  if (target && !tour.spotFor) {                                     // appear in place instead of sliding over
    tour.ui.spot.classList.add('jump');
    requestAnimationFrame(() => requestAnimationFrame(() => tour.ui.spot.classList.remove('jump')));
  }
  tour.spotFor = target ? { target, pad } : null;
  tour.ui.spot.classList.toggle('flag', flag);
}
function callout(c) {
  const box = tour.ui.callout;
  if (!c) { box.classList.remove('on'); return; }
  box.replaceChildren(...[c.eyebrow && el('span', { class: 'tour-eyebrow mono' + (c.flag ? ' flag' : '') }, c.eyebrow),
    el('b', {}, c.title), c.body && el('p', {}, c.body)].filter(Boolean));
  box.classList.toggle('center', !!c.center);
  box.classList.toggle('big', !!c.big);
  box.classList.remove('on');
  void box.offsetWidth;                                              // restart the entrance
  box.classList.add('on');
}
function pointTo(target, at = [0.5, 0.5]) {
  tour.cursorFor = target ? { target, at } : null;
  tour.ui.cursor.classList.toggle('on', !!target);
}

// highlight a phrase where it is written, with a marker sweep; undone when the part ends
function mark(root, phrase, flag = false) {
  const node = nodesOf(root)[0];
  if (!node || !phrase) return;
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let t; (t = walk.nextNode());) {
    const k = t.data.indexOf(phrase);
    if (k < 0) continue;
    const range = document.createRange();
    range.setStart(t, k); range.setEnd(t, k + phrase.length);
    const m = el('mark', { class: 'tour-mark' + (flag ? ' flag' : '') });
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

const CUES = {
  'idea-1': async c => {
    await c.scroll(q('#overview'), 'start');
    pointTo(q('.hero h1'), [0.92, 0.9]);
    spot(q('.hero h1'), { pad: 14 });
    await c.at(1.6); mark(q('.hero h1'), 'wrong shelf zone', true);
  },
  'idea-2': async c => {
    spot(q('.hero-text p'), { pad: 12 }); pointTo(q('.hero-text p'), [0.6, 0.2]);
    c.start(); mark(q('.hero-text p'), 'Shoppers pick things up and put them back somewhere else.');
  },
  'idea-3': async c => {
    spot(q('#phone .phone'), { pad: 8 }); pointTo(q('#phone .phone'), [0.2, 0.15]);
    callout({ eyebrow: 'Store alerts', title: 'Straight to the manager', body: 'On a phone, a laptop or any screen' });
  },
  'idea-4': async c => {
    const card = q('#phone .alert-card');
    spot(card, { pad: 6, flag: true }); pointTo(card, [0.55, 0.6]); callout(null);
    const tag = card()?.querySelector('.tag')?.textContent, cam = card()?.querySelector('.alert-cam')?.textContent;
    await c.at(0.8);
    callout({ eyebrow: [tag, cam].filter(Boolean).join(' · '), title: 'Foreign item', body: card()?.querySelector('p')?.textContent, flag: true });
  },
  'idea-5': async c => {
    callout(null); spot(q('.hero-text'), { pad: 16 }); pointTo(q('.hero-text p'), [0.5, 0.5]);
    await c.at(2.5); mark(q('.hero-text p'), 'zone by zone');
  },
  'how-1': async c => {
    unmark(); await c.scroll(q('#how-steps'), 'center'); spot(q('#how-steps'), { pad: 12 }); pointTo(q('#how-steps li'), [0.05, 0.3]);
  },
  'how-2': c => step(c, 0, 'Step 1 of 3', 'One photo per camera', 'Reused for every check after it'),
  'how-3': c => step(c, 1, 'Step 2 of 3', 'Zone by zone', 'The same zone, in the approved photo and the new frame'),
  'how-4': c => step(c, 2, 'Step 3 of 3', 'No false alarms', 'Gaps, restocks, rearranged stock and lighting stay quiet', true),

  'check1-1': async c => {
    unmark(); callout(null);
    await c.scroll(chapter(0), 'center');
    spot(frame(0, 0)); pointTo(frame(0, 0), [0.5, 0.5]);
    callout({ eyebrow: 'Saved check 1', title: 'Approved shelf', body: 'Saved once, at setup' });
    await c.at(c.seconds * 0.55);
    spot(frame(0, 1)); pointTo(frame(0, 1), [0.3, 0.6]);
    callout({ eyebrow: 'Saved check 1', title: 'Later frame', body: 'A new photo from the same camera' });
  },
  'check1-2': async c => {
    await replayed(c, 0);
    spot(hot(0, 0), { pad: 6, flag: true }); pointTo(hot(0, 0), [0.7, 0.35]);
    callout({ eyebrow: hotZones(0)[0]?.id, title: 'Does not belong here', body: 'Compared with the same zone in the approved photo', flag: true });
    mark(verdictOf(0), lastText(verdictOf(0)), true);
  },
  'check1-3': async c => {
    const box = () => frame(0, 1)()?.querySelector('rect.sbox');
    spot(box, { pad: 12, flag: true }); pointTo(box, [0.9, 0.9]);
    callout({ eyebrow: 'Pinpointed', title: reasonOf(0, 0) || 'Foreign item', body: 'Red outline: the zone. White box: the item.', flag: true });
  },

  'check2-1': async c => {
    unmark(); callout(null);
    await c.scroll(chapter(1), 'center');
    spot(frame(1, 1)); pointTo(frame(1, 1), [0.5, 0.45]);
    callout({ eyebrow: 'Saved check 2', title: plural(story(1)?.zones.length || 0, 'zone'), body: 'One camera, many products' });
  },
  'check2-2': c => zone(c, 1, 0),
  'check2-3': c => zone(c, 1, 1),
  'check2-4': async c => {
    spot(frame(1, 1)); pointTo(frame(1, 1), [0.5, 0.75]);
    const n = story(1), quiet = (n?.zones.length || 0) - (n?.flagged.length || 0);
    callout({ eyebrow: 'Everything else', title: `${quiet} zones stay quiet`, body: 'The manager knows exactly where to look' });
    mark(verdictOf(1), lastText(verdictOf(1)), true);
  },

  'check3-1': async c => {
    unmark(); callout(null);
    await c.scroll(chapter(2), 'center');
    spot(() => chapter(2)()?.querySelector('.ch-frames')); pointTo(frame(2, 1), [0.4, 0.4]);
    callout({ eyebrow: 'Saved check 3', title: plural(story(2)?.zones.length || 0, 'zone'), body: 'Canned goods' });
  },
  'check3-2': async c => {
    await c.at(1.5);
    const verdict = () => chapter(2)()?.querySelector('.ch-head');
    spot(verdict, { pad: 10 }); pointTo(verdict, [0.6, 0.5]);
    mark(verdictOf(2), lastText(verdictOf(2)));
    callout({ eyebrow: 'Clear', title: 'No alert sent', body: 'Every zone matches the approved shelf' });
  },
  'check3-3': async c => {
    callout({ eyebrow: 'Why it matters', title: 'Staff trust the alerts', body: 'An alert only when there is something to fix' });
  },

  'console-1': async c => {
    unmark(); callout(null); spot(null);
    // start from another camera, so the pointer's click on the demo camera shows the change
    const other = state.cameras.find(x => x !== tourCam());
    if (other) selectCamera(other.id);
    await c.scroll(q('#console'), 'start');
    spot(q('#main'), { pad: -4 }); pointTo(q('#main h1'), [1, 1]);
    callout({ eyebrow: 'Console', title: 'The working app', body: 'Cameras, photos and model answers in one place' });
  },
  'console-2': async c => {
    callout(null);
    spot(q('.sidebar'), { pad: -2 }); pointTo(q('.sidebar .cam'), [0.5, 0.5]);
    const more = q('.cam-more:not(.open) button');
    if (more()) { await c.at(1.2); await c.click(more); }
    const total = state.cameras.reduce((n, cam) => n + cam.scenarios.length, 0);
    callout({ eyebrow: 'Cameras', title: `${state.cameras.length} cameras · ${total} scenarios`, body: 'Each fixed on one shelf' });
    await c.at(c.seconds * 0.7);
    pointTo(() => { const cams = [...document.querySelectorAll('.sidebar .cam:not([hidden])')]; return cams[Math.min(5, cams.length - 1)]; }, [0.5, 0.5]);
  },
  'console-3': async c => {
    callout(null);
    await c.click(() => document.querySelector(`.sidebar .cam[data-id="${tourCam().id}"]`));
    const base = q('.pair .pane:first-child');
    spot(base, { pad: 6 }); pointTo(base, [0.5, 0.55]);
    callout({ eyebrow: 'Setup, once', title: 'Baseline photo', body: 'With the zones marked' });
  },
  'console-4': async c => {
    callout(null);
    await c.click(() => document.querySelector(`.thumb.scen[data-id="${tourScenario().id}"]`));
    const later = q('.pair .pane:last-child');
    spot(later, { pad: 6 }); pointTo(later, [0.4, 0.55]);
    callout({ eyebrow: 'Each check', title: 'Only this frame is sent', body: 'With the zone numbers, nothing else' });
  },
  'console-5': async c => {
    spot(q('.pair'), { pad: 6 }); pointTo(q('.pair'), [0.5, 0.5]);
    callout({ eyebrow: 'On demand', title: 'No video stream', body: 'A check runs only when asked. A closed store costs nothing.' });
  },
  'console-6': async c => {
    callout(null);
    await c.scroll(q('.results'), 'center');
    await c.click(segBtn(modelText('jev')));
    spot(q('.results .rb-body'), { pad: 8 }); pointTo(q('.evidence'), [0.3, 0.4]);
    callout({ eyebrow: modelText('jev'), title: 'Yes or no per zone', body: 'A small decision model' });
  },
  'console-7': async c => {
    callout(null);
    await c.click(segBtn(modelText('gemini')));
    spot(q('.evidence'), { pad: 8 });
    callout({ eyebrow: modelText('gemini'), title: 'Box, description, confidence', body: 'A vision model that marks the item' });
    await c.at(c.seconds * 0.4);
    if (!document.querySelector('.evidence .finding.pinned')) await c.click(q('.evidence .finding'));
    await c.scroll(q('.pair'), 'start');
    const later = q('.pair .pane:last-child .figure');
    spot(later, { pad: 4, flag: true }); pointTo(later, [0.5, 0.5]);
  },
  'console-8': async c => {
    await c.scroll(q('.results'), 'center');
    const finding = q('.evidence .finding');
    spot(finding, { pad: 8, flag: true }); pointTo(() => finding()?.querySelector('.score'), [0.5, 0.5]);
    callout(null);
    mark(() => finding()?.querySelector('.finding-text'), finding()?.querySelector('.finding-text')?.textContent.trim(), true);
  },
  'console-9': async c => {
    spot(q('.refcheck'), { pad: 8 }); pointTo(q('.ref-chips'), [0.3, 0.5]);
    callout({ eyebrow: 'Scored', title: 'Checked by hand', body: 'Right, false alarm, or miss' });
  },
  'console-10': async c => {
    const status = () => [...document.querySelectorAll('#saved-status, #live-status')].find(n => !n.hidden);
    spot(status, { pad: 8 }); pointTo(status, [0.3, 0.6]);
    callout({ eyebrow: 'Blind to labels', title: 'Images and zone numbers only', body: 'Every result shown is a real, saved model run' });
  },

  'results-1': async c => {
    unmark(); callout(null); spot(null);
    await renderOriginalResults();
    await c.until(q('.tradeoff-wrap'), 4000);
    await c.scroll(q('#original-results'), 'start');
    spot(q('.tradeoff-wrap'), { pad: 6 }); pointTo(q('.tradeoff-wrap'), [0.3, 0.3]);
  },
  'results-2': async c => {
    const head = q('.report-card-head p');
    spot(() => [head(), document.querySelector('.tradeoff-wrap')], { pad: 8 });
    mark(head, 'labelled scenarios');
    callout({ eyebrow: 'Scoring', title: 'Exact match only', body: 'The flagged zones must equal the reference' });
  },
  'results-3': async c => {
    callout(null);
    const dot = label => () => [...document.querySelectorAll('.tradeoff circle.hit')].find(h => h.getAttribute('aria-label').startsWith(`${label}:`));
    const hover = (label, on) => dot(label)()?.dispatchEvent(new Event(on ? 'mouseenter' : 'mouseleave'));
    spot(dot(modelText('gemini')), { pad: 30 }); pointTo(dot(modelText('gemini')), [0.6, 0.6]);
    await c.wait(700); hover(modelText('gemini'), true);
    await c.at(c.seconds * 0.45);
    hover(modelText('gemini'), false);
    spot(() => [dot(modelText('jev'))(), dot(modelText('qwen'))()], { pad: 30 }); pointTo(dot(modelText('jev')), [0.6, 0.6]);
    await c.wait(700); hover(modelText('jev'), true);
    await c.until(() => c.done(), Infinity); hover(modelText('jev'), false);
  },
  'results-4': async c => {
    await c.scroll(q('.report-table'), 'center');
    const bars = qa('.report-table .cost-bar');
    spot(bars, { pad: 10 }); pointTo(() => bars().at(-1), [0.9, 0.5]);
    const line = rowsOf().map(r => `${r.querySelector('th').textContent} ${r.querySelector('.cost-bar b')?.textContent}`).join(' · ');
    callout({ eyebrow: 'Cost per frame', title: line, body: `${modelText(state.config.relative_cost?.base || 'jev')} = 1×` });
  },
  'results-5': async c => {
    callout(null);
    await c.scroll(q('.estimate'), 'center');
    spot(q('.estimate-inputs'), { pad: 10 }); pointTo(q('.estimate-inputs input'), [0.5, 0.5]);
    await c.at(c.seconds * 0.55);
    pointTo(q('.estimate-total'), [0.5, 0.6]);
    callout({ eyebrow: 'Estimate', title: q('.estimate-total')()?.textContent, body: 'One check is one frame sent to one model' });
  },
  'results-6': async c => {
    callout(null);
    const months = qa('.report-table .estimate-month');
    spot(months, { pad: 8 });
    const rows = rowsOf();
    for (let k = 0; k < rows.length; k++) {
      await c.at(c.seconds * (k / rows.length));
      pointTo(() => months()[k], [0.6, 0.6]);
    }
    callout({ eyebrow: 'Per month', title: rows.map(r => `${r.querySelector('th').textContent} ${r.querySelector('.estimate-month')?.textContent}`).join(' · '), body: q('.est-group')()?.textContent.replace(/^Estimate · /, 'Model fees · ') });
  },
  'results-7': async c => {
    spot(q('.report-table'), { pad: 10 }); pointTo(q('.report-table'), [0.5, 0.5]);
    callout({ eyebrow: 'The choice', title: 'Lower cost, or higher accuracy', body: 'Both fit a store budget' });
  },

  'outro-1': async c => {
    callout(null); spot(null); pointTo(null);
    await c.scroll(q('#overview'), 'start');
    callout({ title: 'Shelf Watch', body: 'Watches every shelf zone, and speaks up only when something does not belong.', center: true, big: true });
  },
};

async function step(c, k, eyebrow, title, body, flag = false) {
  const li = () => document.querySelectorAll('#how-steps li')[k];
  spot(li, { pad: 10 }); pointTo(() => li()?.querySelector('.how-icon'), [0.5, 0.5]);
  mark(() => li()?.querySelector('h3'), li()?.querySelector('h3')?.textContent, flag);
  callout({ eyebrow, title, body, flag });
}
async function zone(c, n, k) {
  await replayed(c, n);
  spot(hot(n, k), { pad: 6, flag: true }); pointTo(hot(n, k), [0.75, 0.4]);
  callout({ eyebrow: hotZones(n)[k]?.id, title: reasonOf(n, k) || 'Foreign item', body: 'Flagged as a foreign item', flag: true });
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
      const bottom = Math.min(b.bottom, innerHeight - tour.ui.bar.offsetHeight - 36);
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
  const part = partOf(cue.id), parts = [...new Set(tour.cues.map(x => partOf(x.id)))];
  tour.ui.where.textContent = `${parts.indexOf(part) + 1} / ${parts.length} · ${PARTS[part] || part}`;
  tour.ui.caption.textContent = cue.text;
  const voice = tour.voice = voiceFor(cue);
  const c = context(cue, voice, token);
  const act = CUES[cue.id];
  // the cue's own preparation (scrolling, clicks) comes first; the voice starts when it calls c.at or c.start,
  // or once the preparation is done
  const acting = act ? Promise.resolve().then(() => act(c)) : Promise.resolve();
  acting.catch(() => {});
  await Promise.race([acting, until(() => voice.started !== null, token)]);
  voice.start();
  await until(() => voice.done(), token);
  await acting;
  const next = tour.cues[i + 1];
  await until(() => false, token, !next ? 2600 : partOf(next.id) !== part ? 700 : 280);   // a breath between cues
}

async function runFrom(i) {
  const token = ++tour.token;
  tour.i = i;
  try {
    for (; tour.i < tour.cues.length; tour.i++) {
      await runCue(tour.i, token);
      progress();
    }
    stopTour();
  } catch (e) {
    if (e !== CANCEL) { console.error(e); stopTour(); }
  }
}

function progress() {
  const total = tour.cues.reduce((s, cue) => s + (tour.clips[cue.id]?.seconds || 3), 0);
  const done = tour.cues.slice(0, tour.i).reduce((s, cue) => s + (tour.clips[cue.id]?.seconds || 3), 0);
  const now = tour.voice ? Math.min(tour.voice.time(), tour.voice.seconds) : 0;
  tour.ui.fill.style.width = `${Math.min(100, (done + now) / total * 100)}%`;
}

function silence() {
  if (tour.voice?.audio) tour.voice.audio.pause();
  tour.voice = null;
}

function jump(dir) {
  const firsts = [];
  tour.cues.forEach((cue, k) => { if (!k || partOf(tour.cues[k - 1].id) !== partOf(cue.id)) firsts.push(k); });
  const here = firsts.findLastIndex(k => k <= tour.i);
  // back: to the start of this part, or of the one before when this part has only just begun
  const target = dir > 0 ? firsts[here + 1] : firsts[tour.i > firsts[here] ? here : Math.max(0, here - 1)];
  if (target === undefined) return stopTour();
  silence(); unmark(); callout(null);
  if (tour.paused) togglePause();
  runFrom(target);
}

function togglePause() {
  tour.paused = !tour.paused;
  const a = tour.voice?.audio;
  if (a && tour.voice.started !== null && !tour.voice.ended) { if (tour.paused) a.pause(); else a.play().catch(() => {}); }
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
  // the visitor's choices, put back when the tour ends
  const p = state.prefs;
  tour.restore = { camera: p.camera, view: p.view, model: p.model, models_shown: p.models_shown, cameras_open: p.cameras_open,
    show_zones: p.show_zones, runs: p.runs, pinned: state.pinned };
  savePrefs({ models_shown: [...new Set([...(p.models_shown || PREFERRED), 'jev', 'gemini'])], show_zones: true });
  document.documentElement.classList.add('presenting', 'touring');
  try { await document.documentElement.requestFullscreen?.(); } catch { /* full screen refused: tour in the window */ }
  tour.frame = requestAnimationFrame(tick);
  try {
    const read = async name => (await fetch(`${TOUR_DIR}${name}.json`, { cache: 'no-cache' })).json();
    const [script, clips] = await Promise.all([read('narration'), read('clips').catch(() => ({}))]);
    tour.cues = script.cues; tour.clips = clips;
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
  silence(); unmark(); callout(null); spot(null); pointTo(null);
  cancelAnimationFrame(tour.frame);
  tour.ui.bar.hidden = true;
  tour.ui.spot.classList.remove('on');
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

document.addEventListener('keydown', tourKeys, true);
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && tour.on) stopTour(); });
$('#tour')?.addEventListener('click', startTour);
