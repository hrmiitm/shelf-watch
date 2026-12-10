'use strict';

function openImageViewer(cam, scenario, name, run, baseline, editing = false) {
  const dialog = el('dialog', { class: 'image-viewer', 'aria-labelledby': 'viewer-title' });
  const title = el('h2', { id: 'viewer-title' });
  const img = el('img', { draggable: false });
  const figure = el('div', { class: 'figure viewer-figure' }, img);
  const stage = el('div', { class: 'viewer-stage', tabindex: 0, 'aria-label': 'Image viewport' },
    el('div', { class: 'viewer-canvas' }, figure));
  const canAnalyze = live() && Boolean(scenario);
  const zonePicker = el('select', { 'aria-label': 'Zone to edit' });
  let draft, originalZones;
  const notice = el('p', { class: 'viewer-notice', role: 'alert' });
  const zoomLevels = [1, 1.5, 2, 3, 4];
  let busy = false, zoomIndex = 0, pan = null;

  const frameButton = (text, isBaseline) => el('button', { class: 'seg-btn', onclick: () => showFrame(isBaseline) }, text);
  const baselineButton = frameButton('Baseline', true), scenarioButton = scenario ? frameButton(name, false) : null;
  const close = el('button', { class: 'icon-btn', 'aria-label': 'Close image viewer', onclick: () => dialog.close() }, icon('close'));
  const reset = el('button', { class: 'link', onclick: resetZone }, 'Reset zone');
  const add = el('button', { class: 'link', onclick: addZone }, icon('plus', 14), 'Add zone');
  const remove = el('button', { class: 'link', onclick: removeZone }, 'Remove zone');
  const tools = el('div', { class: 'viewer-tools' }, el('label', {}, 'Zone', zonePicker), add, remove, reset,
    el('p', { class: 'muted' }, 'Drag the outline or its corners to adjust the zone.'));
  const save = el('button', { class: 'btn btn-ghost btn-sm', onclick: () => commit(false) }, 'Save zones');
  const check = el('button', { class: 'btn btn-sm', onclick: () => commit(true) }, 'Analyze selected zone');
  const original = el('a', { class: 'link', target: '_blank', rel: 'noopener' }, 'Open original');
  const edit = el('button', { class: 'btn btn-ghost btn-sm', onclick: () => {
    enableEditing();
    zonePicker.focus({ preventScroll: true });
  } }, 'Edit zones');
  const zoomButton = (label, step, symbol) => el('button', { class: 'icon-btn', 'aria-label': label,
    onclick: () => setZoom(zoomIndex + step) }, icon(symbol));
  const zoomOut = zoomButton('Zoom out', -1, 'minus'), zoomIn = zoomButton('Zoom in', 1, 'plus');
  const fit = el('button', { class: 'link zoom-fit mono', 'aria-label': 'Fit image', title: 'Fit image',
    onclick: () => setZoom(0) }, '100%');

  dialog.append(
    el('header', { class: 'viewer-header' }, title, el('span', { class: 'grow' }),
      el('div', { class: 'seg', role: 'group', 'aria-label': 'Frame' }, baselineButton, scenarioButton), close),
    tools, stage,
    el('footer', { class: 'viewer-footer' }, el('div', { class: 'zoom-controls', role: 'group', 'aria-label': 'Zoom' },
      zoomOut, fit, zoomIn), el('span', { class: 'grow' }), notice, original, edit, save, check),
  );
  img.addEventListener('load', draw);
  zonePicker.addEventListener('change', draw);
  dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
  const resize = new ResizeObserver(entries => {
    if (entries.some(entry => entry.target === stage)) sizeFrame();
    draw();
  });
  dialog.addEventListener('close', () => { resize.disconnect(); dialog.remove(); }, { once: true });
  document.body.append(dialog);
  if (editing) enableEditing();
  else { editing = false; updateMode(); }
  showFrame(baseline);
  dialog.showModal();
  setZoom(0);
  resize.observe(stage);
  resize.observe(img);

  stage.addEventListener('pointerdown', e => {
    if (!zoomIndex || e.pointerType !== 'mouse' || e.button !== 0 || !figure.contains(e.target)
        || e.target.closest('.zone-point, .editor-overlay .zone.focus')) return;
    pan = { id: e.pointerId, x: e.clientX, y: e.clientY, left: stage.scrollLeft, top: stage.scrollTop };
    stage.setPointerCapture(e.pointerId);
    stage.classList.add('panning');
  });
  stage.addEventListener('pointermove', e => {
    if (pan?.id === e.pointerId) stage.scrollTo(pan.left + pan.x - e.clientX, pan.top + pan.y - e.clientY);
  });
  stage.addEventListener('lostpointercapture', () => { pan = null; stage.classList.remove('panning'); });

  function enableEditing() {
    draft = structuredClone(scenarioZones(cam, scenario));
    originalZones = new Map(draft.map(z => [z.zone_id, structuredClone(z.polygon)]));
    const focused = state.pinned || state.focus;
    updatePicker(focused);
    editing = true;
    updateMode();
    draw();
  }

  function updateMode() {
    title.textContent = editing ? `Edit zones · ${name}` : `${cam.name} · ${baseline ? 'Baseline' : name}`;
    tools.hidden = save.hidden = !editing;
    check.hidden = !editing || !canAnalyze;
    original.hidden = edit.hidden = editing;
  }

  function updatePicker(selected) {
    zonePicker.replaceChildren(...draft.map(z => el('option', { value: z.zone_id }, z.zone_id)));
    if (draft.some(zone => zone.zone_id === selected)) zonePicker.value = selected;
    remove.disabled = draft.length <= 1;
    add.disabled = draft.length >= 64;
  }

  function sizeFrame() {
    const frame = baseline ? cam.baseline : scenario;
    const padding = 16;
    const fitWidth = Math.min(stage.clientWidth - padding,
      (parseFloat(getComputedStyle(stage).maxHeight) - padding) * frame.w / frame.h);
    if (fitWidth > 0) figure.style.width = `${fitWidth * zoomLevels[zoomIndex]}px`;
  }

  function setZoom(index) {
    const viewport = stage.getBoundingClientRect(), before = figure.getBoundingClientRect();
    const centerX = (viewport.left + viewport.right) / 2, centerY = (viewport.top + viewport.bottom) / 2;
    const relativeX = before.width ? (centerX - before.left) / before.width : .5;
    const relativeY = before.height ? (centerY - before.top) / before.height : .5;
    zoomIndex = index;
    zoomOut.disabled = index === 0;
    zoomIn.disabled = index === zoomLevels.length - 1;
    stage.classList.toggle('zoomed', index > 0);
    fit.textContent = `${zoomLevels[index] * 100}%`;
    sizeFrame();
    requestAnimationFrame(() => {
      if (!dialog.open || index !== zoomIndex) return;
      const nextViewport = stage.getBoundingClientRect(), after = figure.getBoundingClientRect();
      if (index) stage.scrollBy(after.left + relativeX * after.width - (nextViewport.left + nextViewport.right) / 2,
        after.top + relativeY * after.height - (nextViewport.top + nextViewport.bottom) / 2);
      else stage.scrollTo(0, 0);
    });
  }

  function showFrame(isBaseline) {
    baseline = isBaseline;
    const frame = baseline ? cam.baseline : scenario;
    updateMode();
    img.alt = `${cam.name} ${baseline ? 'baseline' : name}`;
    img.width = frame.w;
    img.height = frame.h;
    img.src = frame.url;
    original.href = frame.url;
    for (const [button, selected] of [[baselineButton, baseline], [scenarioButton, !baseline]]) {
      if (!button) continue;
      button.classList.toggle('sel', selected);
      button.setAttribute('aria-pressed', String(selected));
    }
    sizeFrame();
    draw();
  }

  function draw() {
    const frame = baseline ? cam.baseline : scenario;
    if (!img.complete || !img.clientWidth) return;
    const scale = img.clientWidth / frame.w;
    const opts = baseline ? {} : overlayOptions(run);
    const svg = editing ? editorOverlay(frame, scale) : overlay(frame, displayedZones(cam, scenario, run), { ...opts, scale });
    figure.querySelector('svg')?.remove();
    figure.append(svg);
  }

  function editorOverlay({ w, h }, scale) {
    const svg = sv('svg', { class: 'editor-overlay', viewBox: `0 0 ${w} ${h}`, role: 'group', 'aria-label': 'Zone boundary editor' });
    const active = draft.find(z => z.zone_id === zonePicker.value);
    const points = zone => zone.polygon.map(([x, y]) => `${x * w},${y * h}`).join(' ');
    for (const zone of draft) {
      if (zone !== active) svg.append(sv('polygon', { class: 'zone', points: points(zone), 'vector-effect': 'non-scaling-stroke' }));
    }
    const outline = sv('polygon', { class: 'zone focus', points: points(active), 'vector-effect': 'non-scaling-stroke' });
    svg.append(outline);
    const clamp = n => Math.max(0, Math.min(1, n));
    const handles = active.polygon.map(([x, y], i) => {
      const point = sv('circle', { class: 'zone-point', cx: x * w, cy: y * h, r: 7 / scale, tabindex: 0,
        'aria-label': `${active.zone_id} point ${i + 1}`, 'vector-effect': 'non-scaling-stroke' });
      const update = (nx, ny) => {
        active.polygon[i] = [clamp(nx), clamp(ny)];
        point.setAttribute('cx', active.polygon[i][0] * w);
        point.setAttribute('cy', active.polygon[i][1] * h);
        outline.setAttribute('points', points(active));
      };
      point.addEventListener('pointerdown', e => { if (!busy) point.setPointerCapture(e.pointerId); });
      point.addEventListener('pointermove', e => {
        if (busy || !point.hasPointerCapture(e.pointerId)) return;
        const rect = svg.getBoundingClientRect();
        update((e.clientX - rect.left) / rect.width, (e.clientY - rect.top) / rect.height);
      });
      point.addEventListener('keydown', e => {
        const dirs = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        const dir = dirs[e.key];
        if (busy || !dir) return;
        e.preventDefault();
        const [ox, oy] = active.polygon[i], step = e.shiftKey ? 0.02 : 0.002;
        update(ox + dir[0] * step, oy + dir[1] * step);
      });
      svg.append(point);
      return point;
    });
    let drag;
    outline.addEventListener('pointerdown', e => {
      if (busy || e.button !== 0) return;
      drag = { x: e.clientX, y: e.clientY, start: structuredClone(active.polygon) };
      outline.setPointerCapture(e.pointerId);
    });
    outline.addEventListener('pointermove', e => {
      if (busy || !outline.hasPointerCapture(e.pointerId)) return;
      const rect = svg.getBoundingClientRect();
      const [dx, dy] = [(e.clientX - drag.x) / rect.width, (e.clientY - drag.y) / rect.height];
      const xs = drag.start.map(p => p[0]), ys = drag.start.map(p => p[1]);
      const boundedX = Math.max(-Math.min(...xs), Math.min(1 - Math.max(...xs), dx));
      const boundedY = Math.max(-Math.min(...ys), Math.min(1 - Math.max(...ys), dy));
      active.polygon = drag.start.map(([x, y]) => [x + boundedX, y + boundedY]);
      outline.setAttribute('points', points(active));
      handles.forEach((point, i) => {
        point.setAttribute('cx', active.polygon[i][0] * w);
        point.setAttribute('cy', active.polygon[i][1] * h);
      });
    });
    return svg;
  }

  function addZone() {
    const used = new Set([...originalZones.keys(), ...draft.map(z => z.zone_id)]);
    let index = 1;
    while (used.has(zid(index - 1))) index++;
    const id = zid(index - 1);
    const view = stage.getBoundingClientRect(), image = img.getBoundingClientRect();
    const center = (edge, length, start, size) => size ? Math.min(.88, Math.max(.12, (edge + length / 2 - start) / size)) : .5;
    const x = center(view.left, view.width, image.left, image.width), y = center(view.top, view.height, image.top, image.height);
    const polygon = [[x - .1, y - .1], [x + .1, y - .1], [x + .1, y + .1], [x - .1, y + .1]];
    draft.push({ zone_id: id, polygon });
    originalZones.set(id, structuredClone(polygon));
    updatePicker(id);
    draw();
  }

  function removeZone() {
    const selected = draft.findIndex(z => z.zone_id === zonePicker.value);
    draft.splice(selected, 1);
    updatePicker(draft[Math.min(selected, draft.length - 1)].zone_id);
    draw();
  }

  function resetZone() {
    const zone = draft.find(z => z.zone_id === zonePicker.value);
    const baselineZones = scenario ? cam.zones : cam.original_zones || cam.zones;
    zone.polygon = structuredClone(baselineZones.find(z => z.zone_id === zone.zone_id)?.polygon || originalZones.get(zone.zone_id));
    draw();
  }

  async function commit(analyzeZone) {
    const zoneId = zonePicker.value;
    const controls = [zonePicker, reset, save, check, close, add, remove];
    busy = true;
    for (const control of controls) control.disabled = true;
    notice.textContent = '';
    try {
      if (JSON.stringify(draft) !== JSON.stringify(scenarioZones(cam, scenario))) {
        for (const { zone_id, polygon } of draft) {
          const area = polygon.reduce((sum, [x, y], i) => {
            const [nx, ny] = polygon[(i + 1) % polygon.length];
            return sum + x * ny - nx * y;
          }, 0);
          if (Math.abs(area) < .000002 || new Set(polygon.map(p => p.join(','))).size !== polygon.length) {
            throw new Error(`${zone_id} must outline an area without overlapping points`);
          }
        }
        const { zones } = await storeZoneGeometry(cam, scenario, draft);
        if (scenario) {
          scenario.zones = zones;
          const key = keyOf(cam.id, scenario.id);
          await savePrefs({ runs: { ...(state.prefs.runs || {}), [key]: '' },
            view: { ...(state.prefs.view || {}), [cam.id]: scenario.id } });
        } else {
          cam.original_zones ??= cam.zones;
          cam.zones = zones;
        }
        state.focus = state.pinned = null;
        refresh(cam);
      }
      if (analyzeZone) await analyze(cam, scenario, zoneId);
      dialog.close();
      $('.edit-zones')?.focus();
      if (!analyzeZone) toast(scenario ? 'Zones saved for this scenario' : 'Baseline zones saved');
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      for (const control of controls) control.disabled = false;
      remove.disabled = draft.length <= 1;
      add.disabled = draft.length >= 64;
    }
  }
}
