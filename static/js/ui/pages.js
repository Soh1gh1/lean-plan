import { icon, esc, fmt, dateText, dayCount, isManualCalories } from './format.js';
import { isPresent } from '../core/numbers.js';
import { apart, dateObj, shiftDate } from '../core/dates.js';

const chartDate = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
});

export function createViews(context) {
  function metric(label, value, unit = '', caption = '', tone = '', help = '') {
    const empty = value === 'No data';
    const size =
      String(value).length <= 7
        ? 26
        : String(value).length <= 10
          ? 20
          : String(value).length <= 12
            ? 16
            : 14;
    return `<article class="metric ${empty ? 'is-empty' : ''}" ${help ? `title="${esc(help)}"` : ''}><span>${label}</span><strong class="${tone}" style="--metric-size:${size}px" title="${esc(value)}${empty ? '' : ` ${esc(unit)}`}">${value}${!empty && unit ? `<small>${unit}</small>` : ''}</strong>${caption && !empty ? `<small>${caption}</small>` : ''}</article>`;
  }

  function balanceMetric(label, value, caption = '', help = '') {
    return metric(
      label,
      fmt(value == null ? null : Math.abs(value)),
      'kcal',
      value == null
        ? ''
        : `${value > 0 ? 'Deficit' : value < 0 ? 'Surplus' : 'Balanced'}${caption ? ` · ${caption}` : ''}`,
      value == null ? '' : value >= 0 ? 'deficit' : 'rose',
      help,
    );
  }

  function averageBalanceMetric(summary) {
    const value =
      summary.deficit_days > 0 && summary.total_deficit != null
        ? summary.total_deficit / summary.deficit_days
        : null;
    return balanceMetric('Avg deficit/surplus', value, dayCount(summary.deficit_days));
  }

  function summaryMarkup(insights = false) {
    const s = context.state.summary,
      t = context.state.today_stats;
    if (insights)
      return (
        metric(
          'Latest weight',
          fmt(s.latest_weight, 1),
          'kg',
          s.latest_weight_date ? dateText(s.latest_weight_date) : '',
        ) +
        metric(
          'Weight change',
          s.weight_change == null
            ? 'No data'
            : `${s.weight_change > 0 ? '+' : ''}${fmt(s.weight_change, 1)}`,
          'kg',
        ) +
        averageBalanceMetric(s) +
        metric(
          'Weekly change',
          s.trend_change == null
            ? 'No data'
            : `${s.trend_change > 0 ? '+' : ''}${fmt(s.trend_change, 2)}`,
          'kg',
          '7-day averages',
        ) +
        metric('Recorded days', fmt(s.entry_count), s.entry_count === 1 ? 'day' : 'days') +
        balanceMetric('Period balance', s.total_deficit, dayCount(s.deficit_days))
      );
    const help =
      t.bmr == null
        ? 'Needs weight, age, height and a selected sex coefficient.'
        : 'Estimated resting energy: Mifflin–St Jeor uses weight, height, age and sex.';
    return (
      metric('BMR', fmt(t.bmr), 'kcal', 'Mifflin–St Jeor', '', help) +
      metric(
        'Est. expenditure',
        fmt(t.tdee),
        'kcal',
        '',
        '',
        'Resting energy + estimated TEF + net training + entered active walking kcal. Unlogged activity is not included.',
      ) +
      averageBalanceMetric(s) +
      balanceMetric(
        'Today',
        t.deficit,
        '',
        'Full-day estimated expenditure minus logged calories. Before food is logged today, intake counts as 0. Updates as you log food.',
      ) +
      balanceMetric('Period balance', s.total_deficit, dayCount(s.deficit_days))
    );
  }

  function field(
    label,
    name,
    value,
    {
      unit = '',
      type = 'number',
      min = '',
      max = '',
      id = '',
      idPrefix = '',
      placeholder = '',
      options = null,
      kind = '',
      day = '',
      help = '',
    } = {},
  ) {
    const fieldId = id || `${idPrefix || kind || 'field'}-${name}`;
    const spec = (
      kind === 'settings' ? context.model.rules.settings_fields : context.model.rules.entry_fields
    )[name];
    if (spec) {
      min = spec.minimum;
      max = spec.maximum;
    }
    const attrs = `name="${name}" id="${fieldId}" aria-label="${esc(label)}" ${help ? `title="${esc(help)}"` : ''} ${kind ? `data-kind="${kind}"` : ''} ${day ? `data-date="${day}"` : ''}`;
    const control = options
      ? `<select ${attrs}>${options.map(([v, text]) => `<option value="${v}" ${v === value ? 'selected' : ''}>${text}</option>`).join('')}</select>`
      : type === 'textarea'
        ? `<textarea ${attrs} rows="2" maxlength="${2 * context.model.rules.text_limits.note}" placeholder="${esc(placeholder)}">${esc(value)}</textarea>`
        : `<input ${attrs} type="${type}" value="${esc(value ?? '')}" placeholder="${esc(placeholder)}" ${type === 'number' ? `min="${min}" max="${max}" step="${spec?.integer ? '1' : 'any'}" inputmode="decimal"` : ''} ${type === 'text' ? `maxlength="${2 * context.model.rules.text_limits[kind === 'settings' && name === 'name' ? 'name' : 'archive_name']}"` : ''}>`;
    return `<label class="field" for="${fieldId}"><span>${label}</span><div class="input-wrap">${control}${unit ? `<small>${unit}</small>` : ''}</div></label>`;
  }

  function nutritionMarkup(day) {
    const row = context.state.entries.find((entry) => entry.date === day) || {};
    const n = context.nutrition(row);
    return (
      derivedMarkup('Calories', n.calories, 0, isManualCalories(row) ? 'manual-value' : '') +
      derivedMarkup('TEF', n.tef, 1)
    );
  }

  function ranges() {
    return `<div class="segmented" role="group" aria-label="Chart range">${[
      [7, '7D'],
      [30, '30D'],
      [90, '90D'],
      [0, 'All'],
    ]
      .map(
        ([days, label]) =>
          `<button data-action="range" data-days="${days}" class="${context.chartRange === days ? 'active' : ''}" aria-pressed="${context.chartRange === days}">${label}</button>`,
      )
      .join('')}</div>`;
  }

  function chartMarkup(kind = 'weight', compact = false) {
    const rangeStart = context.chartRange
      ? shiftDate(context.state.today, 1 - context.chartRange)
      : null;
    const data = context.state.entries.filter(
      (row) => (!rangeStart || row.date >= rangeStart) && row[kind] != null,
    );
    if (!data.length)
      return `<div class="chart-empty">${icon(kind === 'weight' ? 'chart' : 'flame')}<span>${kind === 'weight' ? 'No measurements' : 'No calorie records'}</span></div>`;
    const W = 912,
      H = compact ? 176 : 256,
      L = kind === 'weight' ? 42 : 50,
      R = 17,
      T = 17,
      B = 30,
      iw = W - L - R,
      ih = H - T - B;
    let start = kind === 'weight' ? data[0].date : (rangeStart ?? data[0].date);
    const end = kind === 'weight' ? data.at(-1).date : context.state.today;
    if (kind !== 'weight' && start === end) start = shiftDate(start, -1);
    const showYear = start.slice(0, 4) !== end.slice(0, 4);
    const span = apart(start, end),
      values =
        kind === 'weight'
          ? data.flatMap((row) => [row.weight, row.weight_average].filter(isPresent))
          : data.map((row) => row[kind]);
    const low = kind === 'weight' ? Math.floor((Math.min(...values) - 0.6) * 2) / 2 : 0;
    const high =
      kind === 'weight'
        ? Math.ceil((Math.max(...values) + 0.6) * 2) / 2
        : Math.max(500, Math.ceil((Math.max(...values) * 1.1) / 500) * 500);
    const x = (day) => (span ? L + (apart(start, day) / span) * iw : L + iw / 2),
      y = (value) => T + ((high - value) / (high - low || 1)) * ih;
    let result = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${kind === 'weight' ? 'Weight history' : 'Calculated calorie history'}"><defs><linearGradient id="area-${kind}" x1="0" y1="0" x2="0" y2="1"><stop class="chart-stop" stop-opacity=".18"/><stop class="chart-stop" offset="100%" stop-opacity="0"/></linearGradient></defs>`;
    for (let i = 0; i <= 4; i++) {
      const value = low + ((high - low) * i) / 4;
      result += `<line class="chart-grid" x1="${L}" x2="${W - R}" y1="${y(value)}" y2="${y(value)}"/><text class="chart-label" x="32" y="${y(value) + 4}" text-anchor="end">${fmt(value, kind === 'weight' ? 1 : 0)}</text>`;
    }
    let ticks;
    if (kind === 'weight') {
      ticks = [start];
      for (const row of data.slice(1, -1))
        if (x(row.date) - x(ticks.at(-1)) >= iw / 4 && x(end) - x(row.date) >= 100)
          ticks.push(row.date);
      if (end !== start) ticks.push(end);
    } else
      ticks = [
        ...new Set(
          Array.from({ length: 5 }, (_, i) => shiftDate(start, Math.round((span * i) / 4))),
        ),
      ];
    ticks.forEach((day, i) => {
      const label = showYear ? chartDate.format(dateObj(day)) : dateText(day);
      result += `<text class="chart-label" data-chart-tick="${day}" x="${x(day)}" y="${H - 6}" text-anchor="${ticks.length === 1 ? 'middle' : i === 0 ? 'start' : i === ticks.length - 1 ? 'end' : 'middle'}">${label}</text>`;
    });
    const positions = data.map((row) => x(row.date));
    if (kind === 'weight' && data.length > 1) {
      const line = data.map((row, i) => `${positions[i]},${y(row.weight)}`).join(' ');
      const mean = data.map((row, i) => `${positions[i]},${y(row.weight_average)}`).join(' ');
      result += `<polygon fill="url(#area-weight)" points="${positions[0]},${H - B} ${line} ${positions.at(-1)},${H - B}"/><polyline class="weight-line" points="${line}"/><polyline class="mean-line" points="${mean}"/>`;
    }

    // Clip each target at the midpoint between measurements. Paint targets last so
    // a neighbouring dot or bar cannot intercept the pointer on dense charts.
    const barWidth = Math.max(2, Math.min(23, (iw / (span + 1)) * 0.65));
    const radius = kind === 'weight' ? 13 : Math.max(8, barWidth / 2);
    let targets = '';
    data.forEach((row, i) => {
      const cx = positions[i],
        cy = y(row[kind]),
        left = i ? Math.max(cx - radius, (positions[i - 1] + cx) / 2) : cx - radius,
        right =
          i + 1 < data.length ? Math.min(cx + radius, (cx + positions[i + 1]) / 2) : cx + radius;
      let label = chartDate.format(dateObj(row.date));
      if (kind === 'weight') {
        result += `<circle class="chart-dot ${row.entered_late ? 'late-dot' : ''}" cx="${cx}" cy="${cy}" r="3.7"/>`;
        label += ` · ${fmt(row.weight, 1)} kg · mean ${fmt(row.weight_average, 2)} kg`;
      } else {
        const height = Math.max(2, H - B - cy);
        result += `<rect class="calorie-bar ${row.entered_late ? 'late-bar' : ''} ${isManualCalories(row) ? 'manual-bar' : ''}" x="${cx - barWidth / 2}" y="${H - B - height}" width="${barWidth}" height="${height}" rx="3"/>`;
        label += ` · ${fmt(row.calories)} kcal${isManualCalories(row) ? ' · Manual' : ''}`;
      }
      if (row.entered_late) label += ' · Late entry';
      targets += `<rect class="chart-hit" x="${left}" y="${kind === 'weight' ? cy - radius : T}" width="${right - left}" height="${kind === 'weight' ? 2 * radius : ih}" tabindex="${i === 0 ? 0 : -1}" data-chart-date="${row.date}" data-chart-kind="${kind}" aria-label="${label}" aria-keyshortcuts="ArrowLeft ArrowRight Home End"><title>${label}</title></rect>`;
    });
    return result + targets + '</svg>';
  }

  function header(title) {
    return `<header class="page-header" data-layout="page-header"><h1>${title}</h1><time>${dateText(context.state.today, { day: 'numeric', month: 'long', year: 'numeric' })}</time></header>`;
  }

  function dayStatus(row, day) {
    if (row?.entered_late) return '<span class="badge late-badge">Late entry</span>';
    if (day === context.state.today) return '<span class="badge today-badge">Today</span>';
    return row?.has_data
      ? '<span class="recorded-dot" title="Recorded"></span>'
      : '<span class="missing-label">Missing</span>';
  }

  function renderOverview() {
    context.content.innerHTML =
      header('Overview') +
      `<section class="page-body overview-body" data-layout="page-body"><section class="metrics" id="overview-metrics">${weightMetricMarkup()}<div id="overview-readouts">${summaryMarkup()}</div></section><section class="nutrition-section"><div class="section-head"><h2>Calories</h2></div>${overviewEditorMarkup()}</section><section class="activity-section"><div class="section-head"><h2>Activity</h2></div>${overviewActivityMarkup()}</section><section class="chart-section compact-chart" data-layout="chart"><div class="section-head"><h2>Weight</h2>${ranges()}</div><div id="weight-plot" class="chart-wrap">${chartMarkup('weight', true)}</div><div class="chart-legend"><span><i></i>Weight</span><span><i class="mean"></i>7-day mean</span></div></section></section>`;
  }

  const journalData = () => context.archiveView || context.state;

  const JOURNAL_PAGE_SIZE = 8;

  function journalDays() {
    const source = journalData(),
      end = source.end_date || source.today,
      count = Math.max(1, apart(source.journal_start, end) + 1);
    return { source, end, count, pages: Math.ceil(count / JOURNAL_PAGE_SIZE) };
  }

  function periodOptions() {
    return (
      `<option value="current">Current period</option>` +
      (context.state.archives || [])
        .map(
          (a) =>
            `<option value="${a.id}" ${context.archiveView?.id === a.id ? 'selected' : ''}>${esc(a.name)} · ${dateText(a.start_date)} – ${dateText(a.end_date)}</option>`,
        )
        .join('')
    );
  }

  function syncPeriodOptions() {
    const select = document.querySelector('#journal-period');
    if (!select) return;
    const key = JSON.stringify(
      (context.state.archives || []).map((a) => [a.id, a.name, a.start_date, a.end_date]),
    );
    if (select.dataset.archivesKey !== key) {
      select.innerHTML = periodOptions();
      select.dataset.archivesKey = key;
    }
    select.value = String(context.archiveView?.id ?? 'current');
  }

  function renderHistory() {
    context.content.innerHTML =
      header('Daily journal') +
      `<section class="page-body journal-body" data-layout="page-body"><div class="section-head journal-head"><select id="journal-period" aria-label="Journal period">${periodOptions()}</select><div class="journal-actions"><button class="button subtle" data-action="archive-period" title="Archive completed days through yesterday. Today stays in the current period." ${context.archiveView || !context.state.entries.some((r) => r.date < context.state.today && r.has_data) ? 'disabled' : ''}>${icon('archive')}Archive period</button><button class="button subtle" data-action="export" data-format="csv">${icon('download')}CSV</button><button class="icon-button danger" data-action="clear-history" aria-label="Clear history" title="Clear all history">${icon('trash')}</button></div></div><div class="journal-summary" id="journal-summary">${journalSummaryMarkup()}</div><div class="journal-table" id="journal-table">${journalListMarkup()}</div><div class="journal-footer" id="journal-footer">${journalFooterMarkup()}</div></section>`;
  }

  function journalSummaryMarkup() {
    const s = journalData().summary;
    return (
      metric('Recorded days', fmt(s.entry_count), s.entry_count === 1 ? 'day' : 'days') +
      averageBalanceMetric(s) +
      balanceMetric('Period balance', s.total_deficit, dayCount(s.deficit_days))
    );
  }

  function journalListMarkup() {
    const { source, end, count, pages } = journalDays();
    context.journalPage = Math.max(0, Math.min(context.journalPage, pages - 1));
    const rows = new Map(source.entries.map((row) => [row.date, row]));
    let html =
      '<div class="journal-columns journal-labels"><span>Date</span><span>Weight</span><span>Calories</span><span>Balance</span><span>Status</span><span></span></div>';
    for (
      let index = context.journalPage * JOURNAL_PAGE_SIZE;
      index < Math.min(count, (context.journalPage + 1) * JOURNAL_PAGE_SIZE);
      index++
    ) {
      const day = shiftDate(end, -index),
        row = rows.get(day),
        balance = (
          !context.archiveView && day === context.state.today ? context.state.today_stats : row
        )?.deficit;
      html += `<button class="journal-row journal-columns ${day === context.state.today && !context.archiveView ? 'is-today' : ''}" data-day-cell="${day}" data-action="open-day" data-date="${day}" aria-label="Open ${day}"><span class="journal-date">${dateText(day, { day: 'numeric', month: 'short', year: 'numeric' })}</span><span class="${row?.weight == null ? 'empty-value' : ''}">${fmt(row?.weight, 1)}${row?.weight != null ? '<small>kg</small>' : ''}</span><span class="${row?.calories == null ? 'empty-value' : isManualCalories(row) ? 'manual-value' : ''}" ${isManualCalories(row) ? 'title="Manual calories"' : ''}>${fmt(row?.calories)}${row?.calories != null ? '<small>kcal</small>' : ''}</span><span class="${balance == null ? 'empty-value' : balance >= 0 ? 'deficit' : 'rose'}">${balance == null ? 'No data' : `${fmt(Math.abs(balance))}<small>${balance > 0 ? 'deficit' : balance < 0 ? 'surplus' : 'balanced'}</small>`}</span><span>${dayStatus(row, day)}</span>${icon('chevron')}</button>`;
    }
    return html;
  }

  function journalFooterMarkup() {
    const { source, end, count, pages } = journalDays();
    return `<span>${dateText(source.journal_start)} – ${dateText(end, { day: 'numeric', month: 'short', year: 'numeric' })}${context.archiveView ? ' · Read-only archive' : ''}</span><div class="journal-pagination"><span>${context.journalPage * JOURNAL_PAGE_SIZE + 1}–${Math.min(count, (context.journalPage + 1) * JOURNAL_PAGE_SIZE)} of ${dayCount(count)}</span><button class="icon-button" data-action="journal-page" data-delta="-1" aria-label="Newer days" ${context.journalPage === 0 ? 'disabled' : ''}>${icon('back')}</button><button class="icon-button" data-action="journal-page" data-delta="1" aria-label="Older days" ${context.journalPage >= pages - 1 ? 'disabled' : ''}>${icon('chevron')}</button></div>`;
  }

  function renderInsights() {
    context.content.innerHTML =
      header('Insights') +
      `<section class="page-body insights-body" data-layout="page-body"><section class="metrics" id="insight-metrics">${summaryMarkup(true)}</section><section class="insight-context" id="goal-context">${goalContextMarkup()}</section><section class="insight-context" id="weekly-context">${weeklyContextMarkup()}</section><section class="chart-section compact-chart" data-layout="chart"><div class="section-head"><div class="chart-tabs" role="tablist" aria-label="Chart"><button role="tab" aria-selected="${context.insightKind === 'weight'}" data-action="insight-kind" data-kind="weight" class="${context.insightKind === 'weight' ? 'active' : ''}">Weight</button><button role="tab" aria-selected="${context.insightKind === 'calories'}" data-action="insight-kind" data-kind="calories" class="${context.insightKind === 'calories' ? 'active' : ''}">Calories</button></div>${ranges()}</div><div id="insight-plot" class="chart-wrap">${chartMarkup(context.insightKind, true)}</div><div class="chart-legend" id="insight-legend">${insightLegendMarkup()}</div></section></section>`;
  }

  function renderSettings() {
    const s = context.state.settings,
      opts = { kind: 'settings' };
    const fields =
      field('Name', 'name', s.name, {
        ...opts,
        type: 'text',
        placeholder: '',
      }) +
      field('Age', 'age', s.age, { ...opts, unit: 'years' }) +
      field('Height', 'height', s.height, { ...opts, unit: 'cm' }) +
      field('Sex · BMR formula', 'sex', s.sex, {
        ...opts,
        options: [
          ['', 'Select'],
          ['male', 'Male'],
          ['female', 'Female'],
        ],
      }) +
      field('Goal weight', 'goal_weight', s.goal_weight, {
        ...opts,
        unit: 'kg',
      }) +
      field('Default training intensity', 'training_met', s.training_met, {
        ...opts,
        unit: 'MET',
        placeholder: '2.25',
        help: 'Standard MET intensity. The default 2.25 is a light-intensity assumption; choose the intensity for your activity.',
      });
    context.content.innerHTML =
      header('Settings') +
      `<section class="page-body settings-body" data-layout="page-body"><section class="settings-profile"><div class="section-head"><h2>Profile</h2></div><form class="settings-form" autocomplete="off"><div class="field-grid">${fields}</div></form><div class="panel-footer"><button class="button subtle" data-action="formulas">${icon('info')}Formulas</button></div></section><section class="settings-data"><div class="section-head"><h2>Data</h2></div><div class="data-actions"><button class="button subtle" data-action="export" data-format="json">${icon('download')}Export all data</button><button class="button subtle" data-action="export" data-format="csv">${icon('download')}Export CSV</button><button class="button subtle danger" data-action="clear-history">${icon('trash')}Clear history</button></div></section></section>`;
  }

  function derivedMarkup(label, value, digits = 0, tone = '') {
    return `<div class="derived-field ${value == null ? 'is-empty' : ''}"><span>${label}</span><strong class="${tone}">${fmt(value, digits)}${value != null ? '<small>kcal</small>' : ''}</strong></div>`;
  }

  function overviewEditorMarkup() {
    const day = context.state.today,
      row = context.state.entries.find((entry) => entry.date === day) || {},
      opts = { kind: 'entry', day };
    return `<div class="nutrition-content"><div class="nutrition-totals" id="nutrition-totals">${nutritionTotalsMarkup()}</div><form class="macro-editor" autocomplete="off">${[
      ['Protein', 'protein'],
      ['Carbs', 'carbs'],
      ['Fat', 'fat'],
    ]
      .map(([label, key]) =>
        field(label, key, row[key], { ...opts, unit: 'g', id: `today-${key}` }),
      )
      .join('')}</form></div>`;
  }

  function nutritionTotalsMarkup() {
    return (
      calorieEditorMarkup(context.state.today, 'today') +
      `<div id="nutrition-tef">${nutritionTefMarkup()}</div>`
    );
  }

  function nutritionTefMarkup() {
    const t = context.state.today_stats;
    return `<div class="tef-total"><span>TEF</span><strong class="${t.tef == null ? 'empty-value' : ''}">${fmt(t.tef, 1)}${t.tef != null ? '<small>kcal</small>' : ''}</strong></div>`;
  }

  function calorieEditorRow(day, editorContext) {
    const source = editorContext === 'day' ? context.dayData() : context.state;
    return source.entries.find((row) => row.date === day) || {};
  }

  function automaticCalories(row) {
    return Object.hasOwn(row, 'calculated_calories')
      ? row.calculated_calories
      : (row.calories ?? null);
  }

  function calorieEditorMarkup(day, editorContext) {
    const spec = context.model.rules.entry_fields.calorie_override;
    const row = calorieEditorRow(day, editorContext),
      auto = automaticCalories(row),
      manual = isManualCalories(row),
      empty = row.calorie_override == null && auto == null;
    return `<div class="calorie-editor ${empty ? 'is-empty' : ''}" data-calorie-context="${editorContext}"><input id="${editorContext}-calories" aria-label="Calories" name="calorie_override" type="number" min="${spec.minimum}" max="${spec.maximum}" step="any" inputmode="decimal" data-kind="entry" data-date="${day}" value="${esc(row.calorie_override ?? '')}" placeholder="${auto != null ? fmt(auto) : ''}" class="${manual ? 'manual-value' : ''}" title="${manual ? 'Manual calories. Clear to calculate from macros.' : 'Calculated from macros. Enter your own calories to override.'}"><small>kcal</small><span class="calorie-empty">No data</span></div>`;
  }

  function syncCaloriePresentation(input) {
    input.parentElement.classList.toggle(
      'is-empty',
      input.value === '' && input.placeholder === '' && !input.validity.badInput,
    );
    input.classList.toggle('manual-value', input.value !== '');
    const description =
      input.value !== ''
        ? 'Manual calories. Clear to calculate from macros.'
        : 'Calculated from macros. Enter your own calories to override.';
    input.title = description;
    input.setAttribute('aria-description', description);
  }

  function syncCalorieEditors() {
    document.querySelectorAll('[data-calorie-context] input').forEach((input) => {
      const row = calorieEditorRow(input.dataset.date, input.parentElement.dataset.calorieContext),
        auto = automaticCalories(row);
      if (document.activeElement !== input && !input.hasAttribute('aria-invalid'))
        input.value = row.calorie_override ?? '';
      input.placeholder = auto != null ? fmt(auto) : '';
      syncCaloriePresentation(input);
    });
  }

  function overviewActivityMarkup() {
    const day = context.state.today,
      row = context.state.entries.find((entry) => entry.date === day) || {},
      opts = { kind: 'entry', day };
    return `<form class="activity-editor" autocomplete="off"><div class="activity-inputs">${field('Training time', 'training_minutes', row.training_minutes, { ...opts, unit: 'min', id: 'today-training' })}<div id="training-energy">${derivedMarkup('Training energy', context.state.today_stats.training_kcal)}</div>${field('Steps', 'steps', row.steps, { ...opts, id: 'today-steps', help: 'Step count is a separate log. Active walking kcal are entered in Walking energy and counted once.' })}${field('Walking energy', 'steps_kcal', row.steps_kcal, { ...opts, unit: 'kcal', id: 'today-walking', help: 'Active walking kcal only, excluding resting energy and any training logged separately.' })}</div></form>`;
  }

  function weightMetricMarkup() {
    const spec = context.model.rules.entry_fields.weight;
    const row = context.state.entries.find((entry) => entry.date === context.state.today) || {},
      s = context.state.summary;
    return `<article class="metric weight-metric"><label for="latest-weight-input">Latest weight ${icon('edit')}</label><div class="metric-input ${s.latest_weight == null ? 'is-empty' : ''}"><input id="latest-weight-input" aria-label="Latest weight" name="weight" type="number" min="${spec.minimum}" max="${spec.maximum}" step="any" inputmode="decimal" data-kind="entry" data-date="${context.state.today}" value="${esc(row.weight ?? '')}" placeholder="${s.latest_weight != null ? fmt(s.latest_weight, 1) : ''}"><small>kg</small><span class="weight-empty">No data</span></div><small id="weight-measured-on">${s.latest_weight_date ? dateText(s.latest_weight_date) : ''}</small></article>`;
  }

  function syncWeightEmptyLabel(input) {
    input.parentElement.classList.toggle(
      'is-empty',
      input.value === '' && input.placeholder === '' && !input.validity.badInput,
    );
  }

  function syncWeightEditor() {
    const input = document.querySelector('#latest-weight-input');
    if (!input) return;
    const row = context.state.entries.find((entry) => entry.date === context.state.today) || {};
    if (document.activeElement !== input && !input.hasAttribute('aria-invalid'))
      input.value = row.weight ?? '';
    input.placeholder =
      context.state.summary.latest_weight != null
        ? fmt(context.state.summary.latest_weight, 1)
        : '';
    syncWeightEmptyLabel(input);
    document.querySelector('#weight-measured-on').textContent = context.state.summary
      .latest_weight_date
      ? dateText(context.state.summary.latest_weight_date)
      : '';
  }

  function dayMeasurementsMarkup(day) {
    const source = context.dayData(),
      row = source.entries.find((entry) => entry.date === day) || {},
      prior =
        [...source.entries].reverse().find((entry) => entry.date < day && entry.weight != null) ||
        source.baseline,
      opts = { kind: 'entry', day };
    return `<form class="day-measurements" autocomplete="off">${field('Weight', 'weight', row.weight, { ...opts, unit: 'kg', id: 'day-weight', placeholder: prior ? fmt(prior.weight, 1) : '' })}${[
      ['Protein', 'protein'],
      ['Fat', 'fat'],
      ['Carbs', 'carbs'],
    ]
      .map(([label, key]) => field(label, key, row[key], { ...opts, unit: 'g', id: `day-${key}` }))
      .join(
        '',
      )}</form>${row.weight == null && prior ? `<div class="carried-weight">Weight from ${dateText(prior.date)}</div>` : '<div class="carried-weight"></div>'}`;
  }

  function selectDayTab(tab) {
    context.dayTab = tab;
    document
      .querySelectorAll('[data-day-pane]')
      .forEach((el) => (el.hidden = el.dataset.dayPane !== tab));
    document.querySelectorAll('[data-action=day-tab]').forEach((el) => {
      el.classList.toggle('active', el.dataset.tab === tab);
      el.setAttribute('aria-selected', String(el.dataset.tab === tab));
    });
  }

  function goalContextMarkup() {
    const s = context.state.summary,
      g = context.state.settings.goal_weight;
    return `<div class="context-title"><h2>Weight goal</h2><strong class="${g == null ? 'empty-value' : ''}">${fmt(g, 1)}${g != null ? '<small>kg</small>' : ''}</strong></div><div class="context-progress ${s.goal_progress == null ? 'no-progress' : ''}"><div class="goal-track" role="progressbar" aria-label="Weight goal progress" ${s.goal_progress != null ? `aria-valuenow="${s.goal_progress}"` : ''} aria-valuemin="0" aria-valuemax="100"><i style="width:${s.goal_progress ?? 0}%"></i></div><span>${s.goal_progress == null ? 'No data' : `${fmt(s.goal_progress)}%`}</span></div>`;
  }

  function weeklyContextMarkup() {
    const s = context.state.summary;
    return `<div class="context-title"><h2>7-day averages</h2></div><div class="weekly-values">${[
      ['This week', s.recent_average],
      ['Previous week', s.previous_average],
    ]
      .map(
        ([label, value]) =>
          `<div><span>${label}</span><strong class="${value == null ? 'empty-value' : ''}">${fmt(value, 2)}${value != null ? '<small>kg</small>' : ''}</strong></div>`,
      )
      .join('')}</div>`;
  }

  function insightLegendMarkup() {
    return context.insightKind === 'weight'
      ? '<span><i></i>Weight</span><span><i class="mean"></i>7-day mean</span>'
      : '<span><i></i>Calculated</span><span><i class="manual"></i>Manual</span><span><i class="late"></i>Late entry</span>';
  }

  function formulasModal() {
    context.openModal(
      `${context.modalHead('Formulas')}<dl class="formulas"><dt>Calories</dt><dd>Protein × 4 + fat × 9 + carbs × 4<small>A manual calorie value takes priority; clear it to use macros.</small></dd><dt>TEF estimate</dt><dd>Protein × 1 + carbs × 0.3 + fat × 0.18<small>25% of protein, 7.5% of carb and 2% of fat energy.</small></dd><dt>BMR</dt><dd>10 × kg + 6.25 × cm − 5 × age + sex constant<small>Mifflin–St Jeor, adults. Male +5; female −161.</small></dd><dt>Net training</dt><dd>Minutes × (MET − 1) × 3.5 × kg ÷ 200<small>Activity above the standard 1-MET resting level.</small></dd><dt>Walking</dt><dd>Entered active walking kcal only.<small>Steps are logged separately and do not add more kcal.</small></dd><dt>Balance</dt><dd>BMR + net training + walking + TEF − calories</dd></dl><p class="formula-note">Energy values are estimates. Unlogged activity is not included.</p>`,
      'formulas',
    );
  }
  return Object.freeze({
    metric,
    balanceMetric,
    averageBalanceMetric,
    summaryMarkup,
    field,
    nutritionMarkup,
    ranges,
    chartMarkup,
    header,
    dayStatus,
    renderOverview,
    journalDays,
    periodOptions,
    syncPeriodOptions,
    renderHistory,
    journalSummaryMarkup,
    journalListMarkup,
    journalFooterMarkup,
    renderInsights,
    renderSettings,
    derivedMarkup,
    overviewEditorMarkup,
    nutritionTotalsMarkup,
    nutritionTefMarkup,
    calorieEditorRow,
    automaticCalories,
    calorieEditorMarkup,
    syncCaloriePresentation,
    syncCalorieEditors,
    overviewActivityMarkup,
    weightMetricMarkup,
    syncWeightEmptyLabel,
    syncWeightEditor,
    dayMeasurementsMarkup,
    selectDayTab,
    goalContextMarkup,
    weeklyContextMarkup,
    insightLegendMarkup,
    formulasModal,
  });
}
