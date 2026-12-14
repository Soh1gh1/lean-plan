import { createViews } from './js/ui/pages.js';
import { icon, esc, fmt, dateText, dayCount, isManualCalories } from './js/ui/format.js';
import { average, isPresent, round, sum } from './js/core/numbers.js';
import { apart, dateObj, shiftDate } from './js/core/dates.js';
import { JournalModel } from './js/domain/model.js';
import { JournalState } from './js/application/state.js';
import { WriteQueue } from './js/application/write_queue.js';
import { ApiClient } from './js/infrastructure/api.js';

const content = document.querySelector('#content'),
  modalRoot = document.querySelector('#modal-root');

let base,
  state,
  page = 'overview',
  chartRange = 30,
  journalPage = 0,
  archiveView = null,
  modalArchive = null,
  archiveLoadSequence = 0,
  loadingPeriod = null,
  modalDate = null,
  modalKind = '',
  wizardStep = 0,
  previousFocus,
  insightKind = 'weight',
  dayTab = 'measurements';
let model = null,
  stateContainer = null,
  baseVersion = 0,
  modalActionPromise = null,
  reviewedDraft = null,
  activeEdit = null,
  loading = false,
  toastTimer = null;

function storedValue(key, field) {
  const row =
    key === 'settings' ? base.settings : base.entries.find((entry) => entry.date === key.slice(6));
  return row?.[field] ?? (field === 'note' ? '' : null);
}

function editKey(input) {
  return input.dataset.kind === 'settings'
    ? 'settings'
    : `entry:${input.dataset.date || state.today}`;
}

const apiClient = new ApiClient();
const writeQueue = new WriteQueue({
  getScope: (key) => ({
    journal: base?.journal_id ?? null,
    model: base?.model?.id ?? null,
    entryEpoch:
      activeEdit?.input === document.activeElement && activeEdit.key === key
        ? activeEdit.epoch
        : (base?.entry_epochs?.[key.slice(6)] ?? null),
  }),
  readExpected: (key, field) => {
    return activeEdit?.input === document.activeElement &&
      activeEdit.key === key &&
      activeEdit.field === field
      ? activeEdit.expected
      : storedValue(key, field);
  },
  validate: (key, fields) => {
    if (!model) throw new Error('The journal has not loaded yet.');
    return model.normalizePatch(key, fields);
  },
  send: async (key, fields, scope, expected) => {
    const snapshot = await apiClient.request(
      key === 'settings' ? '/api/settings' : '/api/entry',
      key === 'settings'
        ? { ...fields, expected }
        : { date: key.slice(6), ...fields, expected, expected_epoch: scope?.entryEpoch ?? null },
      true,
      scope?.journal,
      scope?.model,
    );
    return model.assertSnapshot(snapshot);
  },
  onChange: (event) => {
    if (event.kind === 'commit') {
      const receipt = event.result.acknowledged;
      if (
        activeEdit &&
        receipt?.entity === activeEdit.key &&
        receipt.fields &&
        Object.hasOwn(receipt.fields, activeEdit.field)
      )
        activeEdit.expected = receipt.fields[activeEdit.field];
      updateJournal(event.result);
    } else if (base && ['stage', 'discard'].includes(event.kind)) {
      rebuild();
      refreshPanels();
    }
    status();
  },
  onObserverError: (error) => {
    console.error('Interface synchronization failed', error);
    status();
    toast('Could not update the screen. Reopen Lean Plan; pending edits remain protected.');
  },
});
const views = createViews({
  get state() {
    return state;
  },
  get page() {
    return page;
  },
  get chartRange() {
    return chartRange;
  },
  get archiveView() {
    return archiveView;
  },
  get insightKind() {
    return insightKind;
  },
  get content() {
    return content;
  },
  get modalRoot() {
    return modalRoot;
  },
  get model() {
    return model;
  },
  get journalPage() {
    return journalPage;
  },
  set journalPage(value) {
    journalPage = value;
  },
  get dayTab() {
    return dayTab;
  },
  set dayTab(value) {
    dayTab = value;
  },
  dayData: () => dayData(),
  openModal: (...args) => openModal(...args),
  modalHead: (...args) => modalHead(...args),
  nutrition: (...args) => nutrition(...args),
});
const {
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
} = views;

function acceptBase(snapshot) {
  if (!model) {
    model = new JournalModel(snapshot.model);
    stateContainer = new JournalState(model);
  }
  if (!stateContainer.accept(snapshot)) return false;
  base = stateContainer.base;
  baseVersion = stateContainer.version;
  return true;
}

// Both a save and a background refresh can be the first response after a
// date change, history reset, or another window archiving the open day.
function updateJournal(snapshot) {
  const dateChanged = snapshot.today !== base.today;
  const reset = snapshot.journal_id !== base.journal_id;
  if (!acceptBase(snapshot)) return;
  rebuild();
  if (reset) {
    cancelPeriodLoad();
    archiveView = null;
    if (modalKind && modalKind !== 'unsaved') closeModal();
  }
  if (archiveView && !state.archives.some((a) => a.id === archiveView.id)) archiveView = null;
  if (modalArchive && !state.archives.some((a) => a.id === modalArchive.id)) closeModal();
  if (
    modalKind === 'day' &&
    !modalArchive &&
    modalDate < state.journal_start &&
    state.archives.length
  ) {
    closeModal();
    toast('This day was archived in another window. Open the saved period to view it.');
  }
  if (dateChanged || reset) {
    if (modalKind === 'day') closeModal();
    journalPage = 0;
    render();
    if (modalKind === 'onboarding') wizard();
  } else refreshPanels();
}

async function api(path, payload) {
  return apiClient.request(path, payload);
}
function nutrition(row) {
  return model.nutrition(row);
}
function hasData(row) {
  return model.hasData(row);
}

function calculate(row, settings, weight, weightDate, assumeEmptyIntake = false) {
  return model.calculate(row, settings, weight, weightDate, assumeEmptyIntake);
}
function rebuild() {
  if (stateContainer && base) state = stateContainer.project(writeQueue.snapshot());
}
function failedDraft() {
  return [...writeQueue.snapshot()].find(([, job]) => job.error);
}
function status() {
  const error = failedDraft()?.[1].error;
  const invalid = document.querySelector('[data-kind][aria-invalid=true]');
  const el = document.querySelector('#sync-status');
  el.dataset.state = error || invalid ? 'error' : window.leanplanPending ? 'pending' : 'saved';
  const label = el.querySelector('span:last-child');
  if (error) {
    if (!label.querySelector('button'))
      label.innerHTML =
        '<button class="sync-review" data-action="review-unsaved" aria-label="Review unsaved changes">Not saved · review</button>';
  } else if (invalid) label.textContent = 'Invalid value · unsaved';
  else label.textContent = window.leanplanPending ? 'Saving…' : 'Saved on device';
  el.title = error || invalid?.validationMessage || '';
  if (modalKind === 'unsaved' && reviewedDraft) {
    const job = writeQueue.snapshot().get(reviewedDraft.key),
      pending =
        job &&
        Object.entries(reviewedDraft.fields).some(
          ([field, record]) => job.fields[field]?.revision === record.revision,
        );
    document.querySelector('#unsaved-error').textContent = pending
      ? job.error || 'Saving these edits…'
      : 'These edits are no longer pending.';
    modalRoot
      .querySelectorAll('[data-action=discard-unsaved],[data-action=retry-unsaved]')
      .forEach((button) => (button.disabled = !!writeQueue.pump || !pending));
  }
}
function stage(kind, day, field, value) {
  stageFields(kind, day, { [field]: value });
}
function stageFields(kind, day, fields) {
  writeQueue.stage(kind === 'settings' ? 'settings' : `entry:${day}`, fields);
}
async function flushAll(waitForModal = true) {
  await flushDrafts();
  if (waitForModal && modalActionPromise) await modalActionPromise;
}
async function flushDrafts() {
  await writeQueue.flush();
}
function autosave() {
  // Only edits, the queue's retry timer and an explicit retry can resume a failed save.
  if (!failedDraft()) flushAll().catch(() => {});
}
window.flushAll = flushAll;
function toast(message) {
  const el = document.querySelector('#toast');
  clearTimeout(toastTimer);
  el.textContent = message;
  el.classList.add('visible');
  toastTimer = setTimeout(() => el.classList.remove('visible'), 3000);
}

const dayData = () => modalArchive || state;

function cancelPeriodLoad() {
  archiveLoadSequence++;
  loadingPeriod = null;
}
function syncPeriodLoad() {
  if (loadingPeriod === null) return;
  const picker = content.querySelector('#journal-period');
  if (!picker) return;
  picker.value = loadingPeriod;
  content.querySelector('.journal-body').setAttribute('aria-busy', 'true');
  content.querySelectorAll('.journal-body button').forEach((button) => (button.disabled = true));
}
async function selectArchive(value) {
  const request = ++archiveLoadSequence;
  const journal = base.journal_id;
  loadingPeriod = value;
  syncPeriodLoad();
  try {
    await flushAll();
    if (request !== archiveLoadSequence || journal !== base.journal_id) return;
    const next = value === 'current' ? null : await api(`/api/archives/${value}`);
    if (request !== archiveLoadSequence || journal !== base.journal_id) return;
    if (next && !state.archives.some((a) => a.id === next.id)) return;
    archiveView = next;
    journalPage = 0;
  } catch (error) {
    if (request !== archiveLoadSequence || journal !== base.journal_id) return;
    toast(error.message);
  } finally {
    if (request === archiveLoadSequence) {
      loadingPeriod = null;
      if (page === 'history') renderHistory();
    }
  }
}

function render() {
  hideTooltip();
  document.querySelectorAll('nav a').forEach((a) => {
    a.classList.toggle('active', a.dataset.page === page);
    if (a.dataset.page === page) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  (
    ({
      overview: renderOverview,
      history: renderHistory,
      insights: renderInsights,
      settings: renderSettings,
    })[page] || renderOverview
  )();
  document.title = `${{ overview: 'Overview', history: 'Daily journal', insights: 'Insights', settings: 'Settings' }[page]} · Lean Plan`;
  syncPeriodLoad();
  status();
}
function refreshPanels() {
  if (!state) return;
  syncFieldValues();
  const replace = (id, html) => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = html;
  };
  if (page === 'overview') {
    replace('overview-readouts', summaryMarkup());
    replace('nutrition-tef', nutritionTefMarkup());
    replace('training-energy', derivedMarkup('Training energy', state.today_stats.training_kcal));
    refreshPlot('weight-plot', 'weight');
    syncWeightEditor();
  } else if (page === 'insights') {
    replace('insight-metrics', summaryMarkup(true));
    refreshPlot('insight-plot', insightKind);
    replace('insight-legend', insightLegendMarkup());
    replace('goal-context', goalContextMarkup());
    replace('weekly-context', weeklyContextMarkup());
  } else if (page === 'history') {
    syncPeriodOptions();
    replace('journal-summary', journalSummaryMarkup());
    replace('journal-table', journalListMarkup());
    replace('journal-footer', journalFooterMarkup());
    const archiveButton = document.querySelector('[data-action=archive-period]');
    if (archiveButton)
      archiveButton.disabled =
        !!archiveView || !state.entries.some((r) => r.date < state.today && r.has_data);
    syncPeriodLoad();
  }
  syncCalorieEditors();
  document
    .querySelectorAll('[data-nutrition]')
    .forEach((el) => (el.innerHTML = nutritionMarkup(el.dataset.nutrition)));
  if (modalKind === 'day') refreshDayDetail();
}
function refreshPlot(id, kind) {
  const plot = document.getElementById(id);
  if (!plot) return;
  const markup = chartMarkup(kind, true);
  if (plot.dataset.kind === kind && plotMarkup === markup) return;
  const focused = plot.contains(document.activeElement) && document.activeElement.dataset.chartDate;
  hideTooltip();
  plot.innerHTML = markup;
  plot.dataset.kind = kind;
  plotMarkup = markup;
  if (focused) plot.querySelector(`[data-chart-date="${focused}"]`)?.focus();
}
let plotMarkup = null;
function syncFieldValues() {
  document
    .querySelectorAll('input[data-kind],select[data-kind],textarea[data-kind]')
    .forEach((input) => {
      if (document.activeElement === input || input.hasAttribute('aria-invalid')) return;
      const source = modalKind === 'day' && modalRoot.contains(input) ? dayData() : state;
      const values =
        input.dataset.kind === 'settings'
          ? state.settings
          : source.entries.find((row) => row.date === input.dataset.date);
      const value = String(values?.[input.name] ?? '');
      if (input.value !== value) input.value = value;
    });
}
function openModal(html, kind) {
  if (modalActionPromise) return;
  if (!modalKind) previousFocus = document.activeElement;
  hideTooltip();
  modalKind = kind;
  modalRoot.innerHTML = `<div class="modal-backdrop"><section class="modal ${kind === 'onboarding' ? 'onboarding' : kind === 'day' ? 'day-dialog' : kind === 'formulas' ? 'formula-dialog' : kind === 'archive' ? 'archive-dialog' : kind === 'unsaved' ? 'unsaved-dialog' : 'confirm-dialog'}" role="dialog" aria-modal="true" aria-labelledby="modal-title">${html}</section></div>`;
  const dialog = modalRoot.querySelector('[role=dialog]');
  if (kind === 'archive' || kind === 'delete') {
    dialog.dataset.revision = base.revision;
    dialog.dataset.journal = base.journal_id;
  }
  status();
  setTimeout(() => {
    if (!dialog.isConnected) return;
    if (!modalRoot.contains(document.activeElement))
      modalRoot.querySelector('button:not(:disabled),input,select')?.focus();
  }, 20);
}
function closeModal() {
  if (modalActionPromise) return;
  const stale = modalRoot.querySelector('[role=dialog]')?.dataset.stale === 'true';
  modalRoot.innerHTML = '';
  modalKind = '';
  modalDate = null;
  modalArchive = null;
  reviewedDraft = null;
  previousFocus?.focus();
  autosave();
  status();
  if (stale) refreshDay();
}
function modalHead(title) {
  return `<div class="modal-head"><h2 id="modal-title">${title}</h2><button class="icon-button" data-action="close" aria-label="Close">${icon('close')}</button></div>`;
}
function reviewUnsaved() {
  if (modalActionPromise) return;
  const failed = failedDraft();
  if (!failed) return;
  const [key, job] = failed;
  reviewedDraft = { key, fields: { ...job.fields } };
  const labels = {
    weight: ['Weight', 'kg'],
    protein: ['Protein', 'g'],
    fat: ['Fat', 'g'],
    carbs: ['Carbs', 'g'],
    calorie_override: ['Manual calories', 'kcal'],
    training_minutes: ['Training time', 'min'],
    training_met: ['Training intensity', 'MET'],
    steps: ['Steps', ''],
    steps_kcal: ['Walking energy', 'kcal'],
    note: ['Note', ''],
    name: ['Name', ''],
    age: ['Age', 'years'],
    height: ['Height', 'cm'],
    sex: ['Sex', ''],
    goal_weight: ['Goal weight', 'kg'],
    onboarding_done: ['Setup completed', ''],
  };
  const title =
    key === 'settings'
      ? 'Settings'
      : dateText(key.slice(6), {
          day: 'numeric',
          month: 'long',
          year: 'numeric',
        });
  const values = [
    title,
    ...Object.entries(job.fields).map(([field, record]) => {
      const [label, unit] = labels[field] || [field, ''];
      return `${label}: ${record.value == null ? 'Clear' : `${record.value}${unit ? ' ' + unit : ''}`}`;
    }),
  ].join('\n');
  openModal(
    `${modalHead('Unsaved changes')}<p id="unsaved-error" class="error-message" role="alert"></p><p class="archive-explanation">You can copy the values below, retry saving, or discard these edits. Other pending changes are kept.</p><textarea aria-label="Unsaved changes" readonly spellcheck="false">${esc(values)}</textarea><div class="modal-footer"><button class="button subtle" data-action="retry-unsaved">Retry saving</button><button class="button danger-fill" data-action="discard-unsaved">Discard these edits</button></div>`,
    'unsaved',
  );
  status();
}
function discardReviewedDraft() {
  if (!writeQueue.discard(reviewedDraft)) return;
  closeModal();
  render();
  refreshDay();
}
function dayModal(day, tab = 'measurements') {
  if (day > state.today) return;
  modalArchive = page === 'history' ? archiveView : null;
  modalDate = day;
  dayTab = tab;
  const row = dayData().entries.find((entry) => entry.date === day),
    opts = { kind: 'entry', day };
  openModal(
    `${modalHead(dateText(day, { day: 'numeric', month: 'long', year: 'numeric' }))}<div class="day-meta" id="day-status">${dayStatus(row, day)}</div><div class="day-tabs" role="tablist" aria-label="Day details">${[
      ['measurements', 'Measurements'],
      ['activity', 'Activity'],
    ]
      .map(
        ([key, label]) =>
          `<button role="tab" aria-selected="${tab === key}" data-action="day-tab" data-tab="${key}" class="${tab === key ? 'active' : ''}">${label}</button>`,
      )
      .join(
        '',
      )}</div><div class="day-pane" data-day-pane="measurements" ${tab === 'measurements' ? '' : 'hidden'}>${dayMeasurementsMarkup(day)}<div class="day-calculations" id="day-calculations"></div></div><div class="day-pane" data-day-pane="activity" ${tab === 'activity' ? '' : 'hidden'}><form class="field-grid" autocomplete="off">${field('Training time', 'training_minutes', row?.training_minutes, { ...opts, unit: 'min', id: 'day-training' })}<div id="day-training-energy"></div>${field('Steps', 'steps', row?.steps, { ...opts, id: 'day-steps', help: 'Step count is a separate log. Walking energy supplies the active kcal.' })}${field('Walking energy', 'steps_kcal', row?.steps_kcal, { ...opts, unit: 'kcal', id: 'day-walking', help: 'Active walking kcal only, excluding resting energy and separately logged training.' })}</form></div><div class="modal-footer"><button class="button subtle danger" data-action="delete" data-date="${day}" ${row ? '' : 'disabled'}>${icon('trash')}Delete day</button></div>`,
    'day',
  );
  document.querySelector('#day-calculations').innerHTML =
    `<div class="day-calorie derived-field"><span>Calories</span>${calorieEditorMarkup(day, 'day')}</div><div id="day-derived-calculations"></div>`;
  if (modalArchive) {
    modalRoot.querySelectorAll('[data-kind]').forEach((input) => (input.disabled = true));
    modalRoot.querySelector('.modal-footer').innerHTML =
      '<span class="archive-readonly">Read-only archive</span>';
  }
  refreshDayDetail();
}
function refreshDayDetail() {
  const source = dayData(),
    row = source.entries.find((entry) => entry.date === modalDate),
    prior =
      [...source.entries]
        .reverse()
        .find((entry) => entry.date < modalDate && entry.weight != null) || source.baseline;
  const computed =
    row ||
    (modalArchive
      ? { tef: null, bmr: null, deficit: null, training_kcal: null }
      : calculate(
          { date: modalDate },
          source.settings,
          prior?.weight ?? null,
          prior?.date ?? null,
          !modalArchive && modalDate === state.today,
        ));
  document.querySelector('#day-weight').placeholder = prior ? fmt(prior.weight, 1) : '';
  modalRoot.querySelector('.carried-weight').textContent =
    row?.weight == null && prior ? `Weight from ${dateText(prior.date)}` : '';
  document.querySelector('#day-status').innerHTML =
    row?.has_data && !row.entered_late && modalDate !== state.today
      ? '<span class="recorded-label">Recorded</span>'
      : dayStatus(row, modalDate);
  document.querySelector('#day-derived-calculations').innerHTML =
    derivedMarkup('TEF', computed.tef, 1) +
    derivedMarkup('BMR', computed.bmr) +
    derivedMarkup(
      computed.deficit == null
        ? 'Balance'
        : computed.deficit === 0
          ? 'Balanced'
          : computed.deficit > 0
            ? 'Deficit'
            : 'Surplus',
      computed.deficit == null ? null : Math.abs(computed.deficit),
      0,
      computed.deficit == null ? '' : computed.deficit >= 0 ? 'deficit' : 'rose',
    );
  syncCalorieEditors();
  const deleteButton = document.querySelector('[data-action=delete]');
  if (deleteButton) deleteButton.disabled = !row;
  const training = document.querySelector('#day-training-energy');
  if (training) training.innerHTML = derivedMarkup('Training energy', computed.training_kcal);
}
async function deleteModal(day = null) {
  const epoch = base.entry_epochs?.[day];
  if (!(await readyToConfirm())) return;
  if (day && epoch !== base.entry_epochs?.[day]) {
    closeModal();
    toast('This day changed. Open it again to review the latest entry.');
    return;
  }
  const title = day ? 'Delete this day?' : 'Clear history?';
  openModal(
    `${modalHead(title)}<p class="confirm-copy">${day ? dateText(day, { day: 'numeric', month: 'long', year: 'numeric' }) : 'All current days and saved archives will be removed. Your profile stays.'}</p><div class="modal-footer"><button class="button subtle" data-action="close">Cancel</button><button class="button danger-fill" data-action="confirm-delete" ${day ? `data-date="${day}" data-epoch="${base.entry_epochs?.[day] ?? ''}"` : ''}>${icon('trash')}${day ? 'Delete day' : 'Clear history'}</button></div><p class="error-message" role="alert"></p>`,
    'delete',
  );
}
async function readyToConfirm() {
  // Capture the revision after this window's edits finish, provided the user
  // is still looking at the same page or day when the request completes.
  const source = modalRoot.firstElementChild || content.firstElementChild;
  const journal = base.journal_id;
  try {
    await flushAll();
    return (
      journal === base.journal_id &&
      source?.isConnected &&
      source === (modalRoot.firstElementChild || content.firstElementChild)
    );
  } catch (error) {
    toast(error.message);
    return false;
  }
}
async function confirmDelete(button) {
  await performModalMutation(
    button.dataset.date ? '/api/delete' : '/api/history/clear',
    button.dataset.date
      ? { date: button.dataset.date, expected_epoch: button.dataset.epoch || null }
      : { confirmation: 'CLEAR' },
  );
}
async function performModalMutation(path, payload, message = '') {
  const dialog = modalRoot.querySelector('[role=dialog]');
  if (!dialog || modalActionPromise) return;
  const journal = dialog.dataset.journal;
  const expected_revision = Number(dialog.dataset.revision);
  let resolveAction,
    rejectAction,
    succeeded = false;
  modalActionPromise = new Promise((resolve, reject) => {
    resolveAction = resolve;
    rejectAction = reject;
  });
  // A failed request is shown in the dialog even when no close/flush is waiting.
  modalActionPromise.catch(() => {});
  const focused = document.activeElement,
    controls = [...dialog.querySelectorAll('button,input,select,textarea')].map((input) => [
      input,
      input.disabled,
    ]);
  controls.forEach(([input]) => (input.disabled = true));
  dialog.setAttribute('aria-busy', 'true');
  dialog.querySelector('.error-message').textContent = '';
  status();
  try {
    await flushAll(false);
    acceptBase(
      await apiClient.request(
        path,
        { ...payload, expected_revision },
        true,
        journal,
        base.model?.id,
      ),
    );
    cancelPeriodLoad();
    archiveView = null;
    journalPage = 0;
    rebuild();
    succeeded = true;
    resolveAction();
  } catch (error) {
    dialog.querySelector('.error-message').textContent = error.message;
    if (error.status === 409) dialog.dataset.stale = 'true';
    rejectAction(error);
  } finally {
    modalActionPromise = null;
    controls.forEach(([input, disabled]) => (input.disabled = disabled));
    dialog.removeAttribute('aria-busy');
    if (!succeeded && dialog.contains(focused)) focused.focus();
    status();
  }
  if (succeeded) {
    closeModal();
    render();
    if (message) toast(message);
  }
}
async function archiveModal() {
  if (!(await readyToConfirm())) return;
  const completed = state.entries.filter((r) => r.date < state.today && r.has_data);
  if (!completed.length) {
    toast('There are no completed days to archive yet.');
    return;
  }
  openModal(
    `${modalHead('Archive current period?')}<p class="confirm-copy">${dateText(state.journal_start)} – ${dateText(shiftDate(state.today, -1), { day: 'numeric', month: 'short', year: 'numeric' })} · ${completed.length} recorded ${completed.length === 1 ? 'day' : 'days'}</p>${field('Period name', 'period_name', `Period ${(state.archives?.length || 0) + 1}`, { type: 'text', id: 'archive-name', placeholder: 'e.g. Cut · autumn' })}<p class="archive-explanation">Completed days stay in this archive. Today’s entries stay in the new period, with a fresh balance.</p><div class="modal-footer"><button class="button subtle" data-action="close">Cancel</button><button class="button primary" data-action="confirm-archive" data-end="${shiftDate(state.today, -1)}">${icon('archive')}Archive & start new</button></div><p class="error-message" role="alert"></p>`,
    'archive',
  );
}
async function confirmArchive(button) {
  const input = document.querySelector('#archive-name');
  input.setCustomValidity('');
  let name;
  try {
    name = model.normalizeArchiveName(input.value);
  } catch (error) {
    input.setCustomValidity(error.message);
    input.reportValidity();
    return;
  }
  await performModalMutation(
    '/api/period/archive',
    { name, end_date: button.dataset.end },
    'Period archived. Current balance starts from today.',
  );
}
function wizard() {
  const s = state.settings,
    opts = { kind: 'settings', idPrefix: 'setup' };
  const body =
    wizardStep === 0
      ? `<div class="field-grid">${field('Name', 'name', s.name, { ...opts, type: 'text', placeholder: '' })}${field('Age', 'age', s.age, { ...opts, unit: 'years' })}${field('Height', 'height', s.height, { ...opts, unit: 'cm' })}${field(
          'Sex · BMR formula',
          'sex',
          s.sex,
          {
            ...opts,
            options: [
              ['', 'Select'],
              ['male', 'Male'],
              ['female', 'Female'],
            ],
          },
        )}</div>`
      : `<div class="field-grid">${field('Today’s weight', 'weight', state.entries.find((row) => row.date === state.today)?.weight, { kind: 'entry', day: state.today, unit: 'kg', id: 'setup-weight' })}${field('Goal weight · optional', 'goal_weight', s.goal_weight, { ...opts, unit: 'kg' })}</div>`;
  openModal(
    `<div class="wizard-brand"><img src="/icon.svg" alt="" width="34" height="34"><span>lean<span>plan</span></span></div><div class="wizard-progress"><i class="active"></i><i class="${wizardStep === 1 ? 'active' : ''}"></i></div><div class="wizard-heading"><h2 id="modal-title">${wizardStep === 0 ? 'Your profile' : 'Starting point'}</h2><small>${wizardStep + 1} / 2</small></div><form class="wizard-form">${body}<div class="wizard-actions"><button type="button" class="button text-button" data-action="setup-done" data-skip="true">Skip for now</button><div>${wizardStep ? '<button type="button" class="button subtle" data-action="setup-back">Back</button>' : ''}<button type="button" data-action="${wizardStep === 0 ? 'setup-next' : 'setup-done'}" class="button primary">${wizardStep === 0 ? 'Continue' : 'Done'}${icon('arrow')}</button></div></div></form>`,
    'onboarding',
  );
}
function finishSetup(skip = false) {
  if (!skip && !modalRoot.querySelector('.wizard-form')?.reportValidity()) return;
  stage('settings', null, 'onboarding_done', true);
  closeModal();
  render();
}
function navigate(next) {
  if (!state) return;
  if (!['overview', 'history', 'insights', 'settings'].includes(next)) next = 'overview';
  if (next === page) return;
  if (loadingPeriod !== null) cancelPeriodLoad();
  page = next;
  history.replaceState(null, '', `#${page}`);
  render();
  autosave();
}
async function download(format) {
  const archiveId = format === 'csv' && page === 'history' ? archiveView?.id : null,
    day = state.today;
  try {
    await flushAll();
    const suffix = archiveId != null ? `?archive=${archiveId}` : '',
      response = await fetch(`/api/export/${format}${suffix}`);
    if (!response.ok) throw new Error('Export failed.');
    const blob = await response.blob(),
      url = URL.createObjectURL(blob),
      a = document.createElement('a');
    a.href = url;
    a.download = `leanplan-${archiveId != null ? 'archive-' + archiveId : day}.${format}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (error) {
    toast(error.message);
  }
}
function rejectInput(input) {
  input.setAttribute('aria-invalid', 'true');
  // A fast sequence such as 999 → 9999 must not commit the valid prefix.
  writeQueue.cancelUnsent(editKey(input), input.name);
  status();
}
function restoreInput(input) {
  input.setCustomValidity('');
  input.removeAttribute('aria-invalid');
  const key = editKey(input);
  const row =
    key === 'settings' ? state.settings : state.entries.find((r) => r.date === input.dataset.date);
  input.value = row?.[input.name] ?? '';
  if (input === activeEdit?.input) {
    activeEdit.expected = storedValue(key, input.name);
    activeEdit.epoch = base.entry_epochs?.[key.slice(6)] ?? null;
  }
  if (input.id === 'latest-weight-input') syncWeightEmptyLabel(input);
  if (input.name === 'calorie_override') syncCaloriePresentation(input);
  status();
}
function inputChanged(input) {
  if (input.disabled || !input.matches('[data-kind]')) return;
  input.setCustomValidity('');
  if (input.id === 'latest-weight-input') syncWeightEmptyLabel(input);
  if (input.name === 'calorie_override') syncCaloriePresentation(input);
  if (input.type === 'number' && (!input.validity.valid || input.validity.badInput)) {
    rejectInput(input);
    return;
  }
  input.removeAttribute('aria-invalid');
  const value =
    input.type === 'number'
      ? input.value === ''
        ? null
        : Number(input.value)
      : input.name === 'sex' && input.value === ''
        ? null
        : input.value;
  try {
    stage(input.dataset.kind, input.dataset.date || state.today, input.name, value);
  } catch (error) {
    input.setCustomValidity(error.message);
    rejectInput(input);
  }
}
document.addEventListener('input', (event) => inputChanged(event.target));
document.addEventListener('change', (event) => {
  const input = event.target;
  if (input.id === 'journal-period') {
    selectArchive(input.value);
    return;
  }
  if (input.tagName === 'SELECT') inputChanged(input);
  if (input.matches('[data-kind]')) autosave();
});
document.addEventListener('focusout', (event) => {
  if (event.target.matches('.chart-hit')) hideTooltip();
  if (event.target.matches('[data-kind]')) {
    if (activeEdit?.input === event.target) activeEdit = null;
    if (event.target.hasAttribute('aria-invalid'))
      toast(
        `${event.target.getAttribute('aria-label')} was not saved. ${event.target.validationMessage}`,
      );
    syncFieldValues();
    autosave();
  }
});
document.addEventListener('submit', (event) => {
  event.preventDefault();
  if (event.target.matches('.wizard-form')) {
    if (!event.target.reportValidity()) return;
    if (wizardStep === 0) {
      wizardStep = 1;
      wizard();
    } else finishSetup();
  } else flushAll().catch(() => {});
});
document.addEventListener('click', async (event) => {
  if (event.target.closest('[data-action=retry-load]')) {
    await init();
    return;
  }
  const nav = event.target.closest('[data-page]');
  if (nav) {
    event.preventDefault();
    navigate(nav.dataset.page);
    return;
  }
  const button = event.target.closest('[data-action]');
  if (!button || button.disabled) return;
  const action = button.dataset.action;
  if (action === 'range') {
    chartRange = Number(button.dataset.days);
    document.querySelectorAll('[data-action=range]').forEach((el) => {
      el.classList.toggle('active', Number(el.dataset.days) === chartRange);
      el.setAttribute('aria-pressed', String(Number(el.dataset.days) === chartRange));
    });
    refreshPanels();
  } else if (action === 'open-day') dayModal(button.dataset.date);
  else if (action === 'open-activity') dayModal(state.today, 'activity');
  else if (action === 'day-tab') selectDayTab(button.dataset.tab);
  else if (action === 'insight-kind') {
    insightKind = button.dataset.kind;
    document.querySelectorAll('[data-action=insight-kind]').forEach((el) => {
      el.classList.toggle('active', el.dataset.kind === insightKind);
      el.setAttribute('aria-selected', String(el.dataset.kind === insightKind));
    });
    refreshPanels();
  } else if (action === 'formulas') formulasModal();
  else if (action === 'close') closeModal();
  else if (action === 'review-unsaved') reviewUnsaved();
  else if (action === 'discard-unsaved') discardReviewedDraft();
  else if (action === 'retry-unsaved') {
    try {
      await flushAll();
    } catch {}
    if (modalKind === 'unsaved' && button.isConnected)
      (button.disabled ? modalRoot.querySelector('[data-action=close]') : button)?.focus();
  } else if (action === 'delete') await deleteModal(button.dataset.date);
  else if (action === 'clear-history') await deleteModal();
  else if (action === 'confirm-delete') await confirmDelete(button);
  else if (action === 'archive-period') await archiveModal();
  else if (action === 'confirm-archive') await confirmArchive(button);
  else if (action === 'export') download(button.dataset.format);
  else if (action === 'setup-done') finishSetup(button.dataset.skip === 'true');
  else if (action === 'setup-next') {
    if (!modalRoot.querySelector('.wizard-form').reportValidity()) return;
    wizardStep = 1;
    wizard();
  } else if (action === 'setup-back') {
    wizardStep = 0;
    wizard();
  } else if (action === 'journal-page') {
    journalPage += Number(button.dataset.delta);
    renderHistory();
  }
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && event.target.matches('[data-kind][aria-invalid=true]')) {
    event.preventDefault();
    restoreInput(event.target);
    return;
  }
  if (!modalKind && event.target.matches('.chart-hit[data-chart-date]')) {
    const hit = event.target;
    const chart = hit.closest('svg');
    const next = {
      ArrowLeft: hit.previousElementSibling,
      ArrowRight: hit.nextElementSibling,
      Home: chart.querySelector('.chart-hit'),
      End: chart.lastElementChild,
    }[event.key];
    if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
      event.preventDefault();
      if (next?.matches('.chart-hit')) next.focus();
    }
    if (event.key === 'Escape') hideTooltip();
  }
  if (!modalKind) return;
  if (event.key === 'Escape' && modalKind !== 'onboarding') {
    closeModal();
    return;
  }
  if (event.key === 'Tab') {
    const focusable = [
        ...modalRoot.querySelectorAll(
          'button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),summary',
        ),
      ].filter((el) => el.getClientRects().length),
      first = focusable[0],
      last = focusable.at(-1);
    if (!focusable.length) {
      event.preventDefault();
      return;
    }
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  }
});
function hideTooltip() {
  document.querySelector('#chart-tooltip').style.display = 'none';
}
function showTooltip(target, x, y) {
  const row = state.entries.find((entry) => entry.date === target.dataset.chartDate);
  if (!row) return;
  const manual = target.dataset.chartKind === 'calories' && isManualCalories(row),
    frame = document.querySelector('#app-frame').getBoundingClientRect();
  x = (x - frame.left) / window.leanplanScale;
  y = (y - frame.top) / window.leanplanScale;
  const el = document.querySelector('#chart-tooltip');
  el.innerHTML = `<strong>${dateText(row.date, { day: 'numeric', month: 'short', year: 'numeric' })}</strong><span class="${manual ? 'manual-value' : ''}">${target.dataset.chartKind === 'weight' ? `${fmt(row.weight, 1)} kg · mean ${fmt(row.weight_average, 2)}` : `${fmt(row.calories)} kcal${manual ? ' · Manual' : ''}`}</span>${row.entered_late ? '<small>Late entry</small>' : ''}`;
  el.style.display = 'block';
  el.style.left = `${Math.min(x + 12, 1200 - 210)}px`;
  el.style.top = `${Math.max(8, y - 80)}px`;
}
document.addEventListener('pointerover', (event) => {
  const hit = event.target.closest('[data-chart-date]');
  if (hit) showTooltip(hit, event.clientX, event.clientY);
});
document.addEventListener('pointerout', (event) => {
  if (event.target.closest('[data-chart-date]')) hideTooltip();
});
document.addEventListener('focusin', (event) => {
  const input = event.target;
  if (base && input.matches('[data-kind][name]') && !input.disabled) {
    const key = editKey(input);
    activeEdit = {
      input,
      key,
      field: input.name,
      expected: storedValue(key, input.name),
      epoch: base.entry_epochs?.[key.slice(6)] ?? null,
    };
  }
  const hit = event.target.closest('[data-chart-date]');
  if (hit) {
    hit.closest('svg').querySelector('.chart-hit[tabindex="0"]')?.setAttribute('tabindex', '-1');
    hit.setAttribute('tabindex', '0');
    const rect = hit.getBoundingClientRect();
    showTooltip(hit, rect.x, rect.y);
  } else hideTooltip();
});
window.addEventListener('beforeunload', (event) => {
  if (window.leanplanPending) {
    flushAll().catch(() => {});
    event.preventDefault();
    event.returnValue = '';
  }
});
async function refreshDay() {
  if (!state || failedDraft()) return;
  try {
    await flushAll();
    const version = baseVersion;
    const next = await api('/api/state');
    if (version !== baseVersion || window.leanplanPending) return;
    if (
      next.today === base.today &&
      next.journal_id === base.journal_id &&
      next.revision === base.revision &&
      next.model?.id === base.model.id
    )
      return;
    updateJournal(next);
  } catch {}
}
window.refreshDay = refreshDay;
window.addEventListener('focus', refreshDay);
setInterval(refreshDay, 30000);
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') autosave();
  else refreshDay();
});
window.addEventListener('hashchange', () => navigate(location.hash.slice(1) || 'overview'));

function fitCanvas() {
  const width = 1200,
    height = 780,
    scale = Math.min(innerWidth / width, innerHeight / height),
    frame = document.querySelector('#app-frame');
  frame.style.transform = `scale(${scale})`;
  frame.style.left = `${(innerWidth - width * scale) / 2}px`;
  frame.style.top = `${(innerHeight - height * scale) / 2}px`;
  window.leanplanScale = scale;
}
window.addEventListener('resize', fitCanvas);
document.addEventListener('keydown', (event) => {
  if (
    event.key === 'F11' ||
    ((event.ctrlKey || event.metaKey) && ['+', '-', '=', '0'].includes(event.key))
  )
    event.preventDefault();
});
document.addEventListener(
  'wheel',
  (event) => {
    if (event.ctrlKey) event.preventDefault();
  },
  { passive: false },
);
fitCanvas();

async function init() {
  if (loading || state) return;
  loading = true;
  const indicator = document.querySelector('#sync-status');
  indicator.dataset.state = 'pending';
  indicator.querySelector('span:last-child').textContent = 'Loading journal…';
  content.innerHTML = '';
  document.querySelectorAll('[data-icon]').forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
  try {
    acceptBase(await api('/api/state'));
    if (!base.journal_start) throw new Error('Reopen Lean Plan.');
    rebuild();
    page = ['overview', 'history', 'insights', 'settings'].includes(location.hash.slice(1))
      ? location.hash.slice(1)
      : 'overview';
    render();
    if (!state.settings.onboarding_done) wizard();
  } catch {
    state = base = model = stateContainer = null;
    indicator.dataset.state = 'error';
    indicator.querySelector('span:last-child').textContent = 'Journal unavailable';
    content.innerHTML =
      '<div class="load-error"><span role="alert">Could not load your journal. Try again or reopen Lean Plan.</span><button class="button subtle" data-action="retry-load">Try again</button></div>';
  } finally {
    loading = false;
  }
}
// Stable desktop lifecycle and integration-probe facade. Production modules use imports.
Object.assign(window, {
  ...views,
  acceptBase,
  api,
  nutrition,
  hasData,
  calculate,
  rebuild,
  status,
  stage,
  stageFields,
  flushAll,
  flushDrafts,
  toast,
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
  selectArchive,
  renderInsights,
  renderSettings,
  render,
  refreshPanels,
  syncFieldValues,
  openModal,
  closeModal,
  modalHead,
  reviewUnsaved,
  discardReviewedDraft,
  dayModal,
  refreshDayDetail,
  deleteModal,
  confirmDelete,
  performModalMutation,
  archiveModal,
  confirmArchive,
  wizard,
  finishSetup,
  navigate,
  download,
  inputChanged,
  showTooltip,
  refreshDay,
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
  fitCanvas,
  init,
  round,
  fmt,
  shiftDate,
  average,
  sum,
  dateObj,
  apart,
  isPresent,
});
Object.defineProperties(window, {
  base: {
    get: () => base,
    set: (value) => {
      acceptBase(value);
    },
    configurable: true,
  },
  page: {
    get: () => page,
    set: (value) => {
      page = value;
    },
    configurable: true,
  },
  chartRange: {
    get: () => chartRange,
    set: (value) => {
      chartRange = value;
    },
    configurable: true,
  },
  journalPage: {
    get: () => journalPage,
    set: (value) => {
      journalPage = value;
    },
    configurable: true,
  },
  archiveView: {
    get: () => archiveView,
    set: (value) => {
      archiveView = value;
    },
    configurable: true,
  },
  modalArchive: {
    get: () => modalArchive,
    set: (value) => {
      modalArchive = value;
    },
    configurable: true,
  },
  archiveLoadSequence: {
    get: () => archiveLoadSequence,
    set: (value) => {
      archiveLoadSequence = value;
    },
    configurable: true,
  },
  modalDate: {
    get: () => modalDate,
    set: (value) => {
      modalDate = value;
    },
    configurable: true,
  },
  modalKind: {
    get: () => modalKind,
    set: (value) => {
      modalKind = value;
    },
    configurable: true,
  },
  wizardStep: {
    get: () => wizardStep,
    set: (value) => {
      wizardStep = value;
    },
    configurable: true,
  },
  insightKind: {
    get: () => insightKind,
    set: (value) => {
      insightKind = value;
    },
    configurable: true,
  },
  dayTab: {
    get: () => dayTab,
    set: (value) => {
      dayTab = value;
    },
    configurable: true,
  },
  state: { get: () => state, configurable: true },
  baseVersion: { get: () => baseVersion, configurable: true },
  modalActionPromise: { get: () => modalActionPromise, configurable: true },
  reviewedDraft: { get: () => reviewedDraft, configurable: true },
  drafts: { get: () => writeQueue.snapshot(), configurable: true },
  pumpPromise: { get: () => writeQueue.pump, configurable: true },
  saveTimer: { get: () => writeQueue.saveTimer, configurable: true },
  retryTimer: { get: () => writeQueue.retryTimer, configurable: true },
  leanplanPending: {
    get: () => writeQueue.pending || modalActionPromise !== null,
    configurable: true,
  },
});

init();
