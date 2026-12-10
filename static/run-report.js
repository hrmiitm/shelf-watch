'use strict';

function reportTable(label, columns) {
  const body = el('tbody');
  const table = el('table', { 'aria-label': label },
    el('thead', {}, el('tr', {}, columns.map(column => el('th', { scope: 'col' }, column)))), body);
  return { body, region: el('div', { class: 'report-table', tabindex: 0, 'aria-label': label }, table) };
}

async function renderOriginalResults() {
  const content = $('#report-content');
  if (content.childNodes.length) return;
  content.append(el('p', { class: 'muted' }, 'Loading original results'));
  try {
    const response = await fetch(demoImage('original-results.json'));
    if (!response.ok) throw new Error('The saved results could not be loaded');
    const { benchmark, showcase, model_labels: models } = await response.json();
    const comparison = reportTable('Benchmark results', ['Model', 'Mode', 'Fully correct', 'Caught', 'Right zone', 'False alerts', 'Cost', 'Time per case']);
    comparison.body.replaceChildren(...benchmark.map(row => el('tr', {},
      el('th', { scope: 'row' }, row.model), el('td', {}, row.mode === 'whole' ? 'Whole image' : 'Per zone'),
      [row.fully_correct + '/' + row.cases, row.detected + '/' + row.alerts, row.right_zone + '/' + row.alerts,
        row.false_alerts + '/' + (row.cases - row.alerts), '$' + row.cost_usd.toFixed(3), row.mean_seconds.toFixed(1) + ' s']
        .map(value => el('td', { class: 'mono' }, value)))));

    const labels = Object.entries(models);
    const saved = reportTable('Saved showcase verdicts', ['Camera', 'Scenario', ...labels.map(([, name]) => name)]);
    const cameras = [...new Set(showcase.map(run => run.camera))];
    const picker = el('select', { 'aria-label': 'Filter original camera', onchange: () => {
      savePrefs({ report_camera: picker.value });
      showRuns();
    } }, el('option', { value: 'all' }, 'All cameras'), cameras.map(n => el('option', { value: String(n) }, `Camera ${String(n).padStart(2, '0')}`)));
    if (cameras.map(String).includes(state.prefs.report_camera)) picker.value = state.prefs.report_camera;
    showRuns();

    content.replaceChildren(
      el('section', { class: 'report-card' }, el('h2', {}, '30-case benchmark'),
        el('p', { class: 'muted' }, 'A fully correct alert flags exactly the expected zone. A fully correct clear case has zero flags.'),
        comparison.region),
      el('section', { class: 'report-card' }, el('div', { class: 'report-card-head' },
        el('h2', {}, `${showcase.length} original showcase scenarios`), picker),
        el('p', { class: 'muted' }, 'Latest saved whole-image analysis for each original camera and scenario.'), saved.region),
    );

    function showRuns() {
      const selected = picker.value === 'all' ? showcase : showcase.filter(run => String(run.camera) === picker.value);
      saved.body.replaceChildren(...selected.map(run => el('tr', {},
        el('th', { scope: 'row' }, String(run.camera).padStart(2, '0')), el('td', {}, `Scenario ${run.scenario}`),
        labels.map(([key]) => {
          const model = run.models[key];
          if (!model) return el('td', { class: 'muted' }, 'Unavailable');
          const label = model.status === 'flagged' ? model.zones.join(', ') || 'Flagged' : model.status === 'clear' ? 'Clear' : 'No answer';
          return el('td', { class: model.status === 'flagged' ? 'report-flag mono' : 'muted' },
            label, model.errors ? ` · ${plural(model.errors, 'error')}` : '');
        }))));
    }
  } catch (error) {
    content.replaceChildren(el('p', { class: 'warn-text', role: 'alert' }, error.message));
  }
}
