import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiClient, HttpError } from '../../static/js/infrastructure/api.js';

const response = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

test('session recovery retries once and retains the original journal scope', async () => {
  const calls = [];
  const replies = [
    response({ token: 'old-token', journal_id: 'old-journal' }),
    response({ error: 'refresh' }, 403),
    response({ token: 'new-token', journal_id: 'old-journal' }),
    response({ token: 'new-token', journal_id: 'old-journal' }),
  ];
  const client = new ApiClient({
    fetch: async (path, options) => {
      calls.push([path, options]);
      return replies.shift();
    },
  });
  await client.request('/api/state');
  await client.request('/api/entry', { protein: 150 });
  assert.equal(calls.length, 4);
  assert.equal(calls[3][1].headers['X-Leanplan-Token'], 'new-token');
  assert.equal(calls[3][1].headers['X-Leanplan-Journal'], 'old-journal');
});

test('a reset during token recovery does not retarget an old write to the new journal', async () => {
  const calls = [];
  const replies = [
    response({ token: 'old', journal_id: 'original' }),
    response({ error: 'refresh' }, 403),
    response({ token: 'new', journal_id: 'replacement' }),
    response({ error: 'journal changed' }, 409),
  ];
  const client = new ApiClient({
    fetch: async (path, options) => {
      calls.push([path, options]);
      return replies.shift();
    },
  });
  await client.request('/api/state');
  await assert.rejects(
    client.request('/api/entry', { protein: 150 }),
    (error) => error.status === 409 && !error.retryable,
  );
  assert.equal(calls[3][1].headers['X-Leanplan-Journal'], 'original');
});

test('a genuine current-token rejection does not enter a retry loop', async () => {
  let calls = 0;
  const client = new ApiClient({
    fetch: async (path) => {
      calls++;
      return path === '/api/state'
        ? response({ token: 'same' })
        : response({ error: 'forbidden' }, 403);
    },
  });
  await client.request('/api/state');
  await assert.rejects(
    client.request('/api/entry', {}),
    (error) => error.status === 403 && !error.retryable,
  );
  assert.equal(calls, 3);
});

test('a stalled request has a deadline and preserves a retryable error', async () => {
  const client = new ApiClient({
    timeout: 5,
    fetch: (_, options) =>
      new Promise((resolve, reject) =>
        options.signal.addEventListener('abort', () =>
          reject(new DOMException('aborted', 'AbortError')),
        ),
      ),
  });
  await assert.rejects(
    client.request('/api/state'),
    (error) => error instanceof HttpError && error.status === 0 && error.retryable,
  );
});

test('unreadable validation responses retain their status and do not retry forever', async () => {
  const client = new ApiClient({ fetch: async () => new Response('<invalid>', { status: 400 }) });
  await assert.rejects(
    client.request('/api/entry', {}),
    (error) => error.status === 400 && !error.retryable,
  );
});

test('a truncated success response is retryable because the write may already be committed', async () => {
  const client = new ApiClient({ fetch: async () => new Response('{', { status: 200 }) });
  await assert.rejects(
    client.request('/api/entry', {}),
    (error) => error.status === 200 && error.retryable,
  );
});

test('model scope survives session recovery instead of retargeting an old write', async () => {
  const calls = [];
  const replies = [
    response({ token: 'old', journal_id: 'same', model: { id: 'old-rules' } }),
    response({ error: 'refresh' }, 403),
    response({ token: 'new', journal_id: 'same', model: { id: 'new-rules' } }),
    response({ error: 'rules changed' }, 409),
  ];
  const client = new ApiClient({
    fetch: async (path, options) => {
      calls.push(options);
      return replies.shift();
    },
  });
  await client.request('/api/state');
  await assert.rejects(
    client.request('/api/entry', { protein: 150 }),
    (error) => error.status === 409,
  );
  assert.equal(calls.at(-1).headers['X-Leanplan-Model'], 'old-rules');
});

test('parallel rejected requests share one session refresh', async () => {
  let reads = 0;
  let release;
  const refresh = new Promise((resolve) => {
    release = resolve;
  });
  const client = new ApiClient({
    fetch: async (path, options) => {
      if (path === '/api/state') {
        reads++;
        if (reads === 1) return response({ token: 'old' });
        await refresh;
        return response({ token: 'new' });
      }
      return options.headers['X-Leanplan-Token'] === 'old'
        ? response({ error: 'refresh' }, 403)
        : response({ ok: true });
    },
  });
  await client.request('/api/state');
  const first = client.request('/api/entry', { protein: 150 });
  const second = client.request('/api/settings', { age: 35 });
  await new Promise((resolve) => setImmediate(resolve));
  release();
  await Promise.all([first, second]);
  assert.equal(reads, 2);
});
