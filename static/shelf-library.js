'use strict';

// The static demo keeps user photos and geometry in this browser's IndexedDB.
function demoLibrary(record) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('shelfwatch-demo-library', 1);
    open.onupgradeneeded = () => open.result.createObjectStore('items', { keyPath: 'key' });
    open.onerror = () => reject(open.error);
    open.onblocked = () => reject(new Error('Close other Shelf Watch tabs and try again'));
    open.onsuccess = () => {
      const db = open.result;
      const transaction = db.transaction('items', record ? 'readwrite' : 'readonly');
      const store = transaction.objectStore('items');
      const request = record ? store.put(record) : store.getAll();
      transaction.oncomplete = () => { db.close(); resolve(request.result); };
      transaction.onabort = () => { db.close(); reject(transaction.error); };
    };
  });
}

async function loadDemoLibrary(cameras) {
  let records;
  try { records = await demoLibrary(); }
  catch { toast('Saved shelves could not be loaded in this browser', true); return; }
  records.sort((a, b) => a.created - b.created);
  for (const record of records) if (record.type === 'shelf') cameras.push(record.value);
  for (const record of records.filter(item => item.type === 'scenario')) {
    const cam = cameras.find(camera => camera.id === record.camera);
    if (cam) cam.scenarios.push(record.value);
  }
  for (const record of records.filter(item => item.type === 'zones')) {
    const cam = cameras.find(camera => camera.id === record.camera);
    if (!cam) continue;
    if (record.scenario) {
      const scenario = cam.scenarios.find(item => item.id === record.scenario);
      if (scenario) scenario.zones = record.value;
    } else {
      cam.original_zones = cam.zones;
      cam.zones = record.value;
    }
  }
}

function storeZoneGeometry(cam, scenario, zones) {
  if (!state.config.demo) return api('/api/zones', { camera: cam.id, scenario: scenario?.id, zones });
  return demoLibrary({ key: `zones/${cam.id}/${scenario?.id || 'baseline'}`, type: 'zones', created: Date.now(),
    camera: cam.id, scenario: scenario?.id, value: zones }).then(() => ({ zones }));
}

async function prepareShelfPhoto(file) {
  if (!file) return null;
  if (file.type && !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    throw new Error('Choose a PNG, JPEG or WebP image');
  }
  const bitmap = await createImageBitmap(file).catch(() => { throw new Error('Could not open that image'); });
  try {
    const scale = Math.min(1, 2400 / Math.max(bitmap.width, bitmap.height));
    const canvas = el('canvas', { width: Math.max(1, Math.round(bitmap.width * scale)),
      height: Math.max(1, Math.round(bitmap.height * scale)) });
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return { url: canvas.toDataURL('image/jpeg', .92), w: canvas.width, h: canvas.height };
  } finally { bitmap.close(); }
}

function photoInput(label, optional = false) {
  let file = null;
  let hover = false;
  const upload = el('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', class: 'photo-upload-input' });
  const filename = el('span', { class: 'upload-selection' });
  const prompt = el('span', { class: 'muted' }, 'Choose or drop an image');
  const area = el('label', { class: 'photo-upload' },
    el('b', {}, label), optional ? el('span', { class: 'sub' }, 'Optional') : null, prompt, filename, upload);
  const update = selected => {
    file = selected || null;
    filename.textContent = file?.name || '';
    prompt.hidden = Boolean(file);
  };
  const dragging = on => {
    if (on !== hover) area.classList.toggle('upload-hover', on);
    hover = on;
  };
  upload.addEventListener('change', () => update(upload.files[0]));
  area.addEventListener('dragover', e => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; dragging(true); });
  area.addEventListener('dragleave', e => { if (!(e.relatedTarget instanceof Node) || !area.contains(e.relatedTarget)) dragging(false); });
  area.addEventListener('drop', e => { e.preventDefault(); dragging(false); update(e.dataTransfer.files[0]); });
  return { area, selected: () => file };
}

function openShelfForm(cam = null) {
  const title = cam ? 'Add scenario' : 'Add shelf';
  const dialog = el('dialog', { class: 'shelf-dialog', 'aria-labelledby': 'shelf-form-title' });
  const notice = el('p', { role: 'alert', class: 'import-notice' });
  const name = el('input', { type: 'text', required: true, maxLength: 70 });
  const baseline = photoInput('Baseline photo');
  const later = photoInput('Later photo', !cam);
  const submit = el('button', { class: 'btn btn-sm', type: 'submit' }, cam ? 'Add scenario' : 'Save shelf');
  const cancel = el('button', { class: 'link', type: 'button', onclick: () => dialog.close() }, 'Cancel');
  const form = el('form', { class: 'shelf-form' }, el('h2', { id: 'shelf-form-title' }, title),
    cam ? el('p', { class: 'muted' }, cam.name) : el('label', { class: 'shelf-name' }, 'Shelf name', name),
    cam ? null : baseline.area, later.area, notice,
    el('footer', {}, cancel, submit));
  dialog.append(form);
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  dialog.addEventListener('cancel', e => { if (submit.disabled) e.preventDefault(); });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    notice.textContent = '';
    if (!(cam ? later.selected() : baseline.selected())) {
      notice.textContent = cam ? 'Choose a later photo' : 'Choose a baseline photo';
      return;
    }
    submit.disabled = cancel.disabled = true;
    try {
      const [first, next] = await Promise.all([prepareShelfPhoto(baseline.selected()), prepareShelfPhoto(later.selected())]);
      if (cam) {
        const scenario = await addShelfScenario(cam, next);
        cam.scenarios.push(scenario);
        await selectScenario(cam, scenario.id);
        renderSidebar();
      } else {
        const shelf = await addShelfCamera(name.value.trim(), first, next);
        state.cameras.push(shelf);
        await selectCamera(shelf.id);
      }
      dialog.close();
      toast(cam ? 'Scenario added' : 'Shelf saved');
    } catch (error) {
      notice.textContent = error.message || 'Could not save these photos';
    } finally { submit.disabled = cancel.disabled = false; }
  });
  document.body.append(dialog);
  dialog.showModal();
}

const imagePayload = image => image?.url.split(',')[1];

async function addShelfCamera(name, baseline, later) {
  if (!name) throw new Error('Enter a shelf name');
  if (!state.config.demo) return api('/api/cameras', { name, baseline: imagePayload(baseline), later: imagePayload(later) });
  const id = `shelf-${crypto.randomUUID()}`;
  const camera = { id, name, baseline, zones: [{ zone_id: 'Z01', polygon: [[.08, .08], [.92, .08], [.92, .92], [.08, .92]] }],
    scenarios: later ? [{ id: 'current', ...later }] : [] };
  await demoLibrary({ key: `shelf/${id}`, type: 'shelf', created: Date.now(), value: camera });
  return camera;
}

async function addShelfScenario(cam, image) {
  if (!state.config.demo) return api('/api/scenarios', { camera: cam.id, image: imagePayload(image) });
  const scenario = { id: crypto.randomUUID(), ...image };
  await demoLibrary({ key: `scenario/${cam.id}/${scenario.id}`, type: 'scenario', created: Date.now(), camera: cam.id, value: scenario });
  return scenario;
}
