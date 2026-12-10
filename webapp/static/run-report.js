'use strict';

// "Original results": the 30-case benchmark and the latest saved verdict per scenario, from the same stored runs as
// the console (live: /api/report, static: snapshot/report.json). Nothing here is estimated.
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

async function renderOriginalResults() {
  const content = $('#report-content');
  if (content.childNodes.length) return;
  content.append(el('p', { class: 'muted' }, 'Loading saved results'));
  try {
    const { benchmark, showcase, models } = await loadReport();
    const label = key => models.find(m => m.key === key)?.label || key;
    const sections = [];

    if (benchmark.length) {
      const cases = benchmark[0].cases, alerts = benchmark[0].alerts;
      const comparison = reportTable('Benchmark results', ['Model', 'Mode', 'Fully correct', 'Caught', 'Right zone', 'False alerts', 'Cost per run', 'Time per case']);
      comparison.body.replaceChildren(...benchmark.map(row => el('tr', {},
        el('th', { scope: 'row' }, label(row.model)), el('td', {}, row.mode === 'whole' ? 'Whole image' : 'Per zone'),
        [`${row.fully_correct}/${row.cases}`, `${row.detected}/${row.alerts}`, `${row.right_zone}/${row.alerts}`,
          `${row.false_alerts}/${row.cases - row.alerts}`, `$${row.cost_usd.toFixed(3)}`, `${row.mean_seconds.toFixed(1)} s`]
          .map(value => el('td', { class: 'mono' }, value)))));
      sections.push(el('section', { class: 'report-card' }, el('h2', {}, `${cases}-case benchmark`),
        el('p', { class: 'muted' }, `A separate labelled set: ${alerts} cases with a foreign item, ${cases - alerts} without. `
          + 'A fully correct alert flags exactly the expected zone; a fully correct clear case flags nothing.'),
        comparison.region));
    }

    const saved = reportTable('Saved verdicts', ['Camera', 'Scenario', ...models.map(m => m.label)]);
    const cameras = [...new Map(showcase.map(run => [run.camera, run.camera_name]))];
    const picker = el('select', { 'aria-label': 'Filter by camera', onchange: () => {
      savePrefs({ report_camera: picker.value });
      showRuns();
    } }, el('option', { value: 'all' }, 'All cameras'), cameras.map(([id, name]) => el('option', { value: id }, name)));
    if (cameras.some(([id]) => id === state.prefs.report_camera)) picker.value = state.prefs.report_camera;
    showRuns();
    sections.push(el('section', { class: 'report-card' }, el('div', { class: 'report-card-head' },
      el('h2', {}, `${plural(showcase.length, 'saved scenario')}`), picker),
      el('p', { class: 'muted' }, 'The latest saved run for each camera and scenario, as the console shows it. Select a row to open it.'),
      saved.region));
    content.replaceChildren(...sections);

    function showRuns() {
      const selected = picker.value === 'all' ? showcase : showcase.filter(run => run.camera === picker.value);
      saved.body.replaceChildren(...selected.map(run => el('tr', { class: 'report-row', tabindex: 0, title: 'Open in the console',
        onclick: () => openRun(run), onkeydown: e => { if (e.key === 'Enter') openRun(run); } },
        el('th', { scope: 'row' }, run.camera_name), el('td', {}, run.scenario_name),
        models.map(({ key }) => {
          const model = run.models[key];
          if (!model) return el('td', { class: 'muted' }, 'Not run');
          const text = model.status === 'flagged' ? model.zones.join(', ') || 'Flagged' : model.status === 'clear' ? 'Clear' : 'No answer';
          return el('td', { class: model.status === 'flagged' ? 'report-flag mono' : 'muted' }, text);
        }))));
    }
  } catch (error) {
    content.replaceChildren(el('p', { class: 'warn-text', role: 'alert' }, error.message));
  }
}

function openRun(run) {
  if (!camById(run.camera)) return toast('That camera is not in this console', true);
  savePrefs({ camera: run.camera, view: { ...(state.prefs.view || {}), [run.camera]: run.scenario },
    runs: { ...(state.prefs.runs || {}), [keyOf(run.camera, run.scenario)]: run.run } });
  renderSidebar(); renderMain(); goto('console');
}
