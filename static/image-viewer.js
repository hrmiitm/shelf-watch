'use strict';

function openImageViewer(cam, scenario, name, run, baseline, editing = false) {
  const dialog = el('dialog', { class: 'image-viewer', 'aria-labelledby': 'viewer-title' });
  const title = el('h2', { id: 'viewer-title' });
  const img = el('img', { draggable: false });
  const figure = el('div', { class: 'figure viewer-figure' }, img);
  const stage = el('div', { class: 'viewer-stage', tabindex: 0, 'aria-label': 'Image viewport' },
    el('div', { class: 'viewer-canvas' }, figure));
  const editable = live();
  const zonePicker = el('select', { 'aria-label': 'Zone to edit' });
  let draft;
  const notice = el('p', { class: 'viewer-notice', role: 'alert' });
  const zoomLevels = [1, 1.5, 2, 3, 4];
  let busy = false, zoomIndex = 0, pan = null;

  const frameButton = (text, isBaseline) => el('button', { class: 'seg-btn', onclick: () => showFrame(isBaseline) }, text);
  const baselineButton = frameButton('Baseline', true), scenarioButton = frameButton(name, false);
  const close = el('button', { class: 'icon-btn', 'aria-label': 'Close image viewer', onclick: () => dialog.close() }, icon('close'));
  const reset = el('button', { class: 'link', onclick: resetZone }, 'Reset zone');
  const tools = el('div', { class: 'viewer-tools' }, el('label', {}, 'Zone', zonePicker), reset,
    el('p', { class: 'muted' }, 'Drag the points or move a focused point with the arrow keys. The same outline applies to both frames.'));
  const save = el('button', { class: 'btn btn-ghost btn-sm', onclick: () => commit(false) }, 'Save zones');
  const check = el('button', { class: 'btn btn-sm', onclick: () => commit(true) }, 'Analyze selected zone');
  const original = el('a', { class: 'link', target: '_blank', rel: 'noopener' }, 'Open original');
  const edit = editable ? el('button', { class: 'btn btn-ghost btn-sm', onclick: () => {
    enableEditing();
    zonePicker.focus({ preventScroll: true });
  } }, 'Edit zones') : null;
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
  if (editing && editable) enableEditing();
  else { editing = false; updateMode(); }
  showFrame(baseline);
  dialog.showModal();
  setZoom(0);
  resize.observe(stage);
  resize.observe(img);

  stage.addEventListener('pointerdown', e => {
    if (!zoomIndex || e.pointerType !== 'mouse' || e.button !== 0 || !figure.contains(e.target)
        || e.target.closest('.zone-point')) return;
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
    zonePicker.replaceChildren(...draft.map(z => el('option', { value: z.zone_id }, z.zone_id)));
    const focused = state.pinned || state.focus;
    if (draft.some(z => z.zone_id === focused)) zonePicker.value = focused;
    editing = true;
    updateMode();
    draw();
  }

  function updateMode() {
    title.textContent = editing ? `Edit zones · ${name}` : `${cam.name} · ${baseline ? 'Baseline' : name}`;
    tools.hidden = save.hidden = check.hidden = !editing;
    original.hidden = editing;
    if (edit) edit.hidden = editing;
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
    active.polygon.forEach(([x, y], i) => {
      const point = sv('circle', { class: 'zone-point', cx: x * w, cy: y * h, r: 7 / scale, tabindex: 0,
        'aria-label': `${active.zone_id} point ${i + 1}`, 'vector-effect': 'non-scaling-stroke' });
      const update = (nx, ny) => {
        const clamp = n => Math.max(0, Math.min(1, n));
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
    });
    return svg;
  }

  function resetZone() {
    const zone = draft.find(z => z.zone_id === zonePicker.value);
    zone.polygon = structuredClone(cam.zones.find(z => z.zone_id === zone.zone_id).polygon);
    draw();
  }

  async function commit(analyzeZone) {
    const zoneId = zonePicker.value;
    const key = keyOf(cam.id, scenario.id);
    busy = true;
    for (const control of [zonePicker, reset, save, check, close]) control.disabled = true;
    notice.textContent = '';
    try {
      if (JSON.stringify(draft) !== JSON.stringify(scenarioZones(cam, scenario))) {
        const result = await api('/api/zones', { camera: cam.id, scenario: scenario.id, zones: draft });
        scenario.zones = result.zones;
        state.focus = state.pinned = null;
        savePrefs({ runs: { ...(state.prefs.runs || {}), [key]: '' },
          view: { ...(state.prefs.view || {}), [cam.id]: scenario.id } });
        refresh(cam);
      }
      if (analyzeZone) await analyze(cam, scenario, zoneId);
      dialog.close();
      $('.edit-zones')?.focus();
      if (!analyzeZone) toast('Zones saved for this scenario');
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      for (const control of [zonePicker, reset, save, check, close]) control.disabled = false;
    }
  }
}
