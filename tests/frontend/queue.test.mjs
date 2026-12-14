import assert from 'node:assert/strict';
import test from 'node:test';
import { WriteQueue } from '../../static/js/application/write_queue.js';
import { HttpError } from '../../static/js/infrastructure/api.js';

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
function setup(options = {}) {
  const timers = new Map();
  let next = 0;
  const queue = new WriteQueue({
    send: async () => ({ ok: true }),
    setTimer: (fn, delay) => {
      const id = ++next;
      timers.set(id, { fn, delay });
      return id;
    },
    clearTimer: (id) => timers.delete(id),
    ...options,
  });
  return { queue, timers };
}

test('edits coalesce while each HTTP request contains only changed fields', async () => {
  const sent = [];
  const { queue } = setup({
    send: async (key, fields) => {
      sent.push([key, fields]);
      return {};
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  queue.stage('entry:2026-11-16', { protein: 170, fat: 60 });
  await queue.flush();
  assert.deepEqual(sent, [['entry:2026-11-16', { protein: 170, fat: 60 }]]);
  assert.equal(queue.pending, false);
});

test('acknowledging an older request cannot clear a newer field revision', async () => {
  const gate = deferred();
  const sent = [];
  const { queue } = setup({
    send: async (key, fields) => {
      sent.push(fields);
      if (sent.length === 1) await gate.promise;
      return {};
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  const pending = queue.flush();
  await Promise.resolve();
  queue.stage('entry:2026-11-16', { protein: 180 });
  assert.equal(
    queue.discard({
      key: 'entry:2026-11-16',
      fields: queue.snapshot().get('entry:2026-11-16').fields,
    }),
    false,
  );
  gate.resolve();
  await pending;
  assert.deepEqual(sent, [{ protein: 150 }, { protein: 180 }]);
  assert.equal(queue.pending, false);
});

test('failure retains drafts; retryable errors schedule a bounded retry', async () => {
  let calls = 0;
  const { queue, timers } = setup({
    send: async () => {
      if (++calls === 1) throw new HttpError('offline', 503);
      return {};
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  await assert.rejects(queue.flush(), /offline/);
  assert.equal(queue.snapshot().get('entry:2026-11-16').fields.protein.value, 150);
  assert.equal(queue.pending, true);
  const timer = [...timers.values()].find((item) => item.delay === 1500);
  assert.ok(timer);
  timer.fn();
  await queue.flush();
  assert.equal(calls, 2);
  assert.equal(queue.pending, false);
});

test('conflicts stop automatic retries and remain available for review', async () => {
  const { queue, timers } = setup({
    send: async () => {
      throw new HttpError('reset', 409);
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  await assert.rejects(queue.flush(), /reset/);
  assert.equal(timers.size, 0);
  const copy = queue.snapshot();
  assert.throws(() => {
    copy.get('entry:2026-11-16').fields.protein.value = 0;
  }, TypeError);
  copy.clear();
  assert.equal(queue.snapshot().size, 1);
});

test('discard only removes reviewed revisions and preserves unrelated jobs', async () => {
  const { queue } = setup();
  queue.stage('entry:2026-11-15', { protein: 150, fat: 60 });
  const review = {
    key: 'entry:2026-11-15',
    fields: queue.snapshot().get('entry:2026-11-15').fields,
  };
  queue.stage('entry:2026-11-15', { protein: 180 });
  queue.stage('entry:2026-11-16', { carbs: 200 });
  assert.equal(queue.discard(review), true);
  assert.deepEqual(Object.keys(queue.snapshot().get('entry:2026-11-15').fields), ['protein']);
  assert.equal(queue.snapshot().get('entry:2026-11-15').fields.protein.value, 180);
  assert.equal(queue.snapshot().get('entry:2026-11-16').fields.carbs.value, 200);
  await queue.flush();
});

test('presentation failures cannot turn a committed write into a retry', async () => {
  let calls = 0;
  const errors = [];
  const { queue } = setup({
    send: async () => {
      calls++;
      return {};
    },
    onChange: () => {
      throw new Error('render failed');
    },
    onObserverError: (error) => errors.push(error),
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  await queue.flush();
  assert.equal(calls, 1);
  assert.equal(queue.pending, false);
  assert.ok(errors.length > 0);
});

test('validation is atomic and a draft remains bound to its original journal', async () => {
  let scope = 'old';
  const sent = [];
  const { queue } = setup({
    getScope: () => scope,
    validate: (_, fields) => {
      if (fields.protein < 0) throw new Error('invalid');
      return fields;
    },
    send: async (key, fields, journal) => {
      sent.push(journal);
      return {};
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  assert.throws(() => queue.stage('entry:2026-11-16', { protein: -1 }), /invalid/);
  assert.equal(queue.snapshot().get('entry:2026-11-16').fields.protein.value, 150);
  scope = 'new';
  queue.stage('entry:2026-11-16', { fat: 60 });
  await queue.flush();
  assert.deepEqual(sent, ['old']);
});

test('empty changes do not create a journal entry or schedule a request', async () => {
  let requests = 0;
  const { queue, timers } = setup({
    send: async () => {
      requests++;
      return {};
    },
  });
  queue.stage('entry:2026-11-16', {});
  await queue.flush();
  assert.equal(requests, 0);
  assert.equal(queue.pending, false);
  assert.equal(timers.size, 0);
});

test('all keys share one writer and scope values are captured at staging time', async () => {
  const gate = deferred();
  const scope = { journal: 'original' };
  const sent = [];
  const { queue } = setup({
    getScope: () => scope,
    send: async (key, fields, context) => {
      sent.push([key, context]);
      if (sent.length === 1) await gate.promise;
      return {};
    },
  });
  queue.stage('settings', { age: 35 });
  queue.stage('entry:2026-11-16', { protein: 150 });
  const pending = queue.flush();
  await Promise.resolve();
  assert.equal(sent.length, 1);
  scope.journal = 'replacement';
  gate.resolve();
  await pending;
  assert.deepEqual(sent, [
    ['settings', { journal: 'original' }],
    ['entry:2026-11-16', { journal: 'original' }],
  ]);
});

test('in-flight edits preserve the original comparison then rebase onto their own acknowledgement', async () => {
  const gate = deferred();
  const sent = [];
  const { queue } = setup({
    readExpected: () => 100,
    send: async (key, fields, scope, expected) => {
      sent.push({ fields, expected });
      if (sent.length === 1) await gate.promise;
      return { acknowledged: { entity: key, fields }, entries: [{ protein: 999 }] };
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  const pending = queue.flush();
  await Promise.resolve();
  queue.stage('entry:2026-11-16', { protein: 180 });
  assert.equal(queue.snapshot().get('entry:2026-11-16').fields.protein.expected, 100);
  gate.resolve();
  await pending;
  assert.deepEqual(sent, [
    { fields: { protein: 150 }, expected: { protein: 100 } },
    { fields: { protein: 180 }, expected: { protein: 150 } },
  ]);
});

test('canonical acknowledgements rebase newer edits after a cleared setting becomes its default', async () => {
  const gate = deferred();
  const sent = [];
  const { queue } = setup({
    readExpected: () => 5,
    send: async (key, fields, scope, expected) => {
      sent.push(expected);
      if (sent.length === 1) await gate.promise;
      return {
        acknowledged: { entity: key, fields: { training_met: fields.training_met ?? 2.25 } },
      };
    },
  });
  queue.stage('settings', { training_met: null });
  const pending = queue.flush();
  await Promise.resolve();
  queue.stage('settings', { training_met: 6 });
  gate.resolve();
  await pending;
  assert.deepEqual(sent, [{ training_met: 5 }, { training_met: 2.25 }]);
});

test('a lost acknowledgement is replayed before newer edits use its committed value', async () => {
  let serverValue = 100;
  const sent = [];
  const { queue } = setup({
    readExpected: () => 100,
    send: async (key, fields, scope, expected) => {
      sent.push(fields.protein);
      if (serverValue !== expected.protein && serverValue !== fields.protein)
        throw new HttpError('Conflict', 409);
      serverValue = fields.protein;
      if (sent.length === 1) throw new HttpError('Response lost after commit', 0);
      return { acknowledged: { entity: key, fields } };
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  await assert.rejects(queue.flush(), /Response lost/);
  queue.stage('entry:2026-11-16', { protein: 180 });
  await queue.flush();
  assert.deepEqual(sent, [150, 150, 180]);
  assert.equal(serverValue, 180);
  assert.equal(queue.pending, false);
});

test('discarding a reviewed field also removes it from an uncertain retry', async () => {
  const sent = [];
  const { queue } = setup({
    send: async (key, fields) => {
      sent.push(fields);
      if (sent.length === 1) throw new HttpError('offline', 0);
      return {};
    },
  });
  queue.stage('entry:2026-11-16', { protein: 150 });
  await assert.rejects(queue.flush());
  const review = {
    key: 'entry:2026-11-16',
    fields: queue.snapshot().get('entry:2026-11-16').fields,
  };
  queue.stage('entry:2026-11-16', { fat: 60 });
  assert.equal(queue.discard(review), true);
  await queue.flush();
  assert.deepEqual(sent, [{ protein: 150 }, { fat: 60 }]);
});

test('a terminal response cancels a retry left by an earlier network failure', async () => {
  let calls = 0;
  const { queue, timers } = setup({
    send: async () => {
      throw new HttpError('failed', ++calls === 1 ? 503 : 409);
    },
  });
  queue.stage('settings', { age: 35 });
  await assert.rejects(queue.flush());
  assert.equal(timers.size, 1);
  await assert.rejects(queue.flush());
  assert.equal(timers.size, 0);
  assert.equal(queue.pending, true);
});

test('a flush started just after a commit cannot leave a draft without a writer', async () => {
  const sent = [];
  let nextFlush;
  const { queue } = setup({
    send: async (key, fields) => sent.push(fields),
    onChange: (event) => {
      if (event.kind === 'commit' && event.key === 'settings')
        queueMicrotask(() => {
          queue.stage('entry:2026-11-16', { fat: 45 });
          nextFlush = queue.flush();
        });
    },
  });
  queue.stage('settings', { age: 35 });
  await queue.flush();
  await nextFlush;
  assert.deepEqual(sent, [{ age: 35 }, { fat: 45 }]);
  assert.equal(queue.pending, false);
});

test('a conflict cancels automatic saves for edits staged during the request', async () => {
  const gate = deferred();
  const { queue, timers } = setup({ send: () => gate.promise });
  queue.stage('settings', { age: 35 });
  const saving = queue.flush();
  await Promise.resolve();
  queue.stage('settings', { age: 36 });
  gate.reject(new HttpError('Conflict', 409));
  await assert.rejects(saving, /Conflict/);
  assert.equal(queue.snapshot().get('settings').fields.age.value, 36);
  assert.equal(timers.size, 0);
  queue.stage('entry:2026-11-16', { fat: 45 });
  assert.equal(timers.size, 0);
});

test('an interrupted request with a newer edit leaves only the delayed retry', async () => {
  const gate = deferred();
  const { queue, timers } = setup({ send: () => gate.promise });
  queue.stage('settings', { age: 35 });
  const saving = queue.flush();
  await Promise.resolve();
  queue.stage('settings', { age: 36 });
  gate.reject(new HttpError('Unavailable', 503));
  await assert.rejects(saving, /Unavailable/);
  assert.deepEqual(
    [...timers.values()].map((timer) => timer.delay),
    [1500],
  );
  assert.equal(queue.saveTimer, null);
});

test('discarding a failed draft resumes autosave without clearing later revisions', async () => {
  const sent = [];
  const { queue, timers } = setup({
    send: async (key, fields) => {
      if (key === 'settings') throw new HttpError('Conflict', 409);
      sent.push(fields);
    },
  });
  queue.stage('settings', { age: 35 });
  queue.stage('entry:2026-11-16', { protein: 150 });
  await assert.rejects(queue.flush(), /Conflict/);
  const review = { key: 'settings', fields: queue.snapshot().get('settings').fields };
  assert.equal(queue.discard(review), true);
  assert.equal(timers.size, 1);
  await timers.get(queue.saveTimer).fn();
  assert.deepEqual(sent, [{ protein: 150 }]);
  assert.equal(queue.pending, false);
});

test('discarding a stale review cannot hide a newer conflict', async () => {
  const { queue } = setup({
    send: async () => {
      throw new HttpError('Conflict', 409);
    },
  });
  queue.stage('settings', { age: 35 });
  await assert.rejects(queue.flush(), /Conflict/);
  const review = { key: 'settings', fields: queue.snapshot().get('settings').fields };
  queue.stage('settings', { age: 36 });
  await assert.rejects(queue.flush(), /Conflict/);
  assert.equal(queue.discard(review), false);
  assert.equal(queue.snapshot().get('settings').error, 'Conflict');
});

test('cancelling an invalid prefix leaves other fields and their timer unchanged', async () => {
  const sent = [];
  const events = [];
  const { queue, timers } = setup({
    send: async (key, fields) => sent.push(fields),
    onChange: (event) => events.push(event),
  });
  const day = 'entry:2026-11-16';
  queue.stage(day, { protein: 99, fat: 45 });
  queue.stage(day, { protein: 999 });
  const timer = queue.saveTimer;
  assert.equal(queue.cancelUnsent(day, 'protein'), true);
  assert.equal(queue.cancelUnsent(day, 'protein'), false);
  assert.deepEqual(events.at(-1), { kind: 'discard', key: day });
  assert.equal(queue.saveTimer, timer);
  await timers.get(timer).fn();
  assert.deepEqual(sent, [{ fat: 45 }]);
  assert.equal(queue.pending, false);
});

test('cancelling the only unsent edit leaves no pending save', async () => {
  const { queue, timers } = setup();
  queue.stage('settings', { age: 99 });
  assert.equal(queue.cancelUnsent('settings', 'age'), true);
  assert.equal(queue.pending, false);
  assert.equal(timers.size, 0);
  assert.equal(queue.saveTimer, null);
});

test('cancellation protects an in-flight field while allowing other unsent edits to be removed', async () => {
  const gate = deferred();
  const sent = [];
  const { queue } = setup({
    send: async (key, fields) => {
      sent.push(fields);
      if (sent.length === 1) await gate.promise;
    },
  });
  const day = 'entry:2026-11-16';
  queue.stage(day, { fat: 45 });
  const saving = queue.flush();
  await Promise.resolve();
  queue.stage(day, { protein: 999 });
  queue.stage('settings', { age: 99 });
  assert.equal(queue.cancelUnsent(day, 'fat'), false);
  assert.equal(queue.cancelUnsent(day, 'protein'), true);
  assert.equal(queue.cancelUnsent('settings', 'age'), true);
  gate.resolve();
  await saving;
  assert.deepEqual(sent, [{ fat: 45 }]);
});

test('invalid input cancels a valid prefix typed over an in-flight save of the same field', async () => {
  const gate = deferred();
  const sent = [];
  const { queue } = setup({
    send: async (key, fields) => {
      sent.push(fields);
      if (sent.length === 1) await gate.promise;
    },
  });
  const day = 'entry:2026-11-16';
  queue.stage(day, { protein: 110 });
  const saving = queue.flush();
  await Promise.resolve();
  queue.stage(day, { protein: 999, fat: 50 });
  assert.equal(queue.cancelUnsent(day, 'protein'), true);
  assert.equal(queue.snapshot().get(day).fields.protein.value, 110);
  gate.resolve();
  await saving;
  assert.deepEqual(sent, [{ protein: 110 }, { fat: 50 }]);
  assert.equal(queue.pending, false);
});

test('cancellation protects failed drafts and keeps their retry policy intact', async () => {
  for (const status of [409, 503]) {
    const { queue, timers } = setup({
      send: async () => {
        throw new HttpError('Failed', status);
      },
    });
    queue.stage('settings', { age: 35 });
    await assert.rejects(queue.flush(), /Failed/);
    const timer = queue.retryTimer;
    queue.stage('settings', { height: 190 });
    assert.equal(queue.cancelUnsent('settings', 'age'), false);
    assert.equal(queue.cancelUnsent('settings', 'height'), true);
    assert.equal(queue.snapshot().get('settings').fields.age.value, 35);
    assert.equal(queue.snapshot().get('settings').error, 'Failed');
    assert.equal(queue.retryTimer, timer);
    assert.equal(timers.size, status === 409 ? 0 : 1);
  }
});
