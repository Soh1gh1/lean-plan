import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { JournalModel } from '../../static/js/domain/model.js';
import { JournalState } from '../../static/js/application/state.js';

const fixture = JSON.parse(readFileSync(process.env.LEANPLAN_TEST_FIXTURE, 'utf8'));
const makeModel = () => new JournalModel(fixture.contract);
const draft = (fields) => ({
  fields: Object.fromEntries(
    Object.entries(fields).map(([key, value], index) => [key, { value, revision: index + 1 }]),
  ),
});

test('every numeric field agrees with the Python validation contract', () => {
  const model = makeModel();
  for (const value of fixture.validation) {
    const context = `${value.key}:${value.field}:${JSON.stringify(value.value)}`;
    if (value.valid)
      assert.deepEqual(
        model.normalizePatch(value.key, { [value.field]: value.value }),
        { [value.field]: value.expected },
        context,
      );
    else
      assert.throws(() => model.normalizePatch(value.key, { [value.field]: value.value }), context);
  }
});

test('text limits, whitespace and Unicode validity agree with the Python contract', () => {
  const model = makeModel();
  for (const value of fixture.text_validation) {
    const normalize = () =>
      value.key === 'archive'
        ? model.normalizeArchiveName(value.value)
        : model.normalizePatch(value.key, { [value.field]: value.value })[value.field];
    const context = `${value.key}:${value.field}:${JSON.stringify(value.value)}`;
    if (value.valid) assert.equal(normalize(), value.expected, context);
    else assert.throws(normalize, context);
  }
});

test('projections own their output and do not freeze or mutate caller data', () => {
  const base = structuredClone(fixture.base);
  const before = structuredClone(base);
  const state = makeModel().project(base);
  assert.deepEqual(base, before);
  assert.equal(Object.isFrozen(base.entries[0]), false);
  assert.equal(Object.isFrozen(state), true);
  assert.throws(() => {
    state.entries[0].protein = 999;
  }, TypeError);
});

test('unknown food, explicit zero and a full-day preview remain distinct', () => {
  const model = makeModel();
  const preview = model.project(fixture.base);
  assert.equal(preview.today_stats.calories, null);
  assert.equal(preview.today_stats.deficit, preview.today_stats.tdee);
  assert.equal(preview.entries.length, 1);
  assert.equal(preview.summary.deficit_days, 1);
  const zero = model.project(
    fixture.base,
    new Map([['entry:2026-11-16', draft({ calorie_override: 0 })]]),
  );
  assert.equal(zero.today_stats.calories, 0);
  assert.equal(zero.today_stats.calories_source, 'manual');
  assert.equal(zero.today_stats.tef, null);
  assert.equal(zero.summary.deficit_days, 2);
});

test('clearing default MET normalizes immediately and live streak is recomputed', () => {
  const jobs = new Map([
    ['settings', draft({ training_met: null })],
    ['entry:2026-11-16', draft({ training_minutes: 50, protein: 100 })],
  ]);
  const state = makeModel().project(fixture.base, jobs);
  assert.equal(state.settings.training_met, fixture.contract.defaults.training_met);
  assert.equal(state.today_stats.training_met_used, state.settings.training_met);
  assert.equal(state.summary.streak, 2);
});

test('editing old nutrition preserves a missing legacy MET and its training energy', () => {
  const base = structuredClone(fixture.base);
  base.settings.training_met = 5;
  Object.assign(base.entries[0], { training_met: null, training_minutes: 40 });
  const jobs = new Map([
    ['entry:2026-11-15', draft({ protein: 120 })],
    ['entry:2026-11-16', draft({ training_minutes: 40 })],
  ]);
  const state = makeModel().project(base, jobs);
  assert.equal(state.entries[0].training_met, null);
  assert.equal(state.entries[0].training_kcal, 70);
  assert.equal(state.today_stats.training_kcal, 224);
});

test('small balance and weight differences round half away from zero', () => {
  const model = makeModel();
  for (const [weight, minutes, met, expected] of [
    [80.1, 40, 2.25, -33.913],
    [79.9, 30, 4, 19.843],
  ]) {
    const row = { training_minutes: minutes, training_met: met, calorie_override: 1860 };
    assert.equal(model.calculate(row, fixture.base.settings, weight).deficit, expected);
  }
  for (const [start, latest, expected] of [
    [78.001, 78.0015, 0.001],
    [78.0015, 78.001, -0.001],
    [78.001, 78.001499999, 0],
  ]) {
    const entries = [
      { date: '2026-11-09', weight: start },
      { date: '2026-11-16', weight: latest },
    ];
    const { summary } = model.project({ ...fixture.base, entries });
    assert.equal(summary.weight_change, expected);
    assert.equal(summary.trend_change, expected);
  }
});

test('state refuses stale revisions but accepts a new journal generation', () => {
  const state = new JournalState(makeModel());
  assert.equal(state.accept(fixture.base), true);
  assert.equal(state.accept({ ...fixture.base, revision: 3 }), false);
  assert.equal(state.base.revision, 4);
  assert.equal(state.accept({ ...fixture.base, journal_id: 'new-journal', revision: 0 }), true);
  assert.equal(state.base.journal_id, 'new-journal');
  assert.equal(state.version, 2);
});

test('archived snapshots cannot be accepted as the active mutable journal', () => {
  assert.throws(() => makeModel().project({ ...fixture.base, read_only: true }));
});

test('model rules are immutable copies and text limits count Unicode characters', () => {
  const contract = structuredClone(fixture.contract);
  const model = new JournalModel(contract);
  contract.macro_kcal.protein = 100;
  assert.equal(model.nutrition({ protein: 10 }).calories, 40);
  assert.equal(model.normalizePatch('settings', { name: '🙂'.repeat(60) }).name.length, 120);
  assert.throws(() => model.normalizePatch('settings', { name: '🙂'.repeat(61) }));
  assert.throws(() => {
    model.rules = contract;
  }, TypeError);
});

test('a changed server calculation contract cannot silently change a live projection', () => {
  assert.throws(
    () => makeModel().project({ ...fixture.base, model: { id: 'different-rules' } }),
    (error) => error.retryable === false,
  );
});

test('unchanged drafts do not invent records or mark an on-time record late', () => {
  const state = makeModel().project(
    fixture.base,
    new Map([
      ['entry:2026-11-15', draft({ protein: 100 })],
      ['entry:2026-11-14', draft({ protein: null, note: '' })],
    ]),
  );
  assert.equal(state.entries.length, 1);
  assert.equal(state.entries[0].entered_late, fixture.base.entries[0].entered_late);
});

test('object prototype properties cannot masquerade as editable numeric fields', () => {
  for (const key of ['settings', 'entry:2026-11-16'])
    for (const field of ['constructor', 'toString', '__proto__', 'hasOwnProperty'])
      assert.throws(
        () => makeModel().normalizePatch(key, Object.fromEntries([[field, 35]])),
        `${key}:${field}`,
      );
});

test('invalid Unicode cannot enter a text draft or archive name', () => {
  const model = makeModel();
  for (const value of ['\ud800', '\udfff', 'before\ud800after']) {
    assert.throws(() => model.normalizePatch('settings', { name: value }));
    assert.throws(() => model.normalizePatch('entry:2026-11-16', { note: value }));
    assert.throws(() => model.normalizeArchiveName(value));
  }
});

test('Unicode whitespace follows the server numeric and text normalization rules', () => {
  const model = makeModel();
  assert.deepEqual(model.normalizePatch('settings', { name: '\u0085 Alex \u0085' }), {
    name: 'Alex',
  });
  assert.deepEqual(model.normalizePatch('settings', { age: '\u008535\u0085' }), { age: 35 });
  assert.throws(() => model.normalizePatch('settings', { age: '\ufeff35\ufeff' }));
});
