import { freezeTree } from '../core/numbers.js';

const copyRecord = (record) => Object.freeze({ ...record });

export class WriteQueue {
  #jobs = new Map();
  #revision = 0;
  #pump = null;
  #saveTimer = null;
  #retryTimer = null;
  #send;
  #validate;
  #getScope;
  #readExpected;
  #onChange;
  #onObserverError;
  #setTimer;
  #clearTimer;
  #delay;
  #retryDelay;

  constructor({
    send,
    validate = (_, fields) => fields,
    getScope = () => null,
    readExpected = () => undefined,
    onChange = () => {},
    onObserverError = (error) => console.error(error),
    setTimer = (handler, delay) => globalThis.setTimeout(handler, delay),
    clearTimer = (timer) => globalThis.clearTimeout(timer),
    delay = 120,
    retryDelay = 1500,
  }) {
    this.#send = send;
    this.#validate = validate;
    this.#getScope = getScope;
    this.#readExpected = readExpected;
    this.#onChange = onChange;
    this.#onObserverError = onObserverError;
    this.#setTimer = setTimer;
    this.#clearTimer = clearTimer;
    this.#delay = delay;
    this.#retryDelay = retryDelay;
  }

  get pending() {
    return this.#jobs.size > 0 || this.#pump !== null;
  }
  get pump() {
    return this.#pump;
  }
  get saveTimer() {
    return this.#saveTimer;
  }
  get retryTimer() {
    return this.#retryTimer;
  }

  snapshot() {
    return new Map(
      [...this.#jobs].map(([key, job]) => [
        key,
        Object.freeze({
          error: job.error,
          scope: job.scope,
          fields: Object.freeze(
            Object.fromEntries(
              Object.entries(job.fields).map(([field, record]) => [field, copyRecord(record)]),
            ),
          ),
        }),
      ]),
    );
  }

  #notify(event) {
    try {
      this.#onChange(event);
    } catch (error) {
      try {
        this.#onObserverError(error);
      } catch (observerError) {
        console.error(observerError);
      }
    }
  }

  #clearTimers() {
    this.#clearTimer(this.#saveTimer);
    this.#clearTimer(this.#retryTimer);
    this.#saveTimer = null;
    this.#retryTimer = null;
  }

  #scheduleSave() {
    const first = this.#jobs.values().next().value;
    // The active writer drains new edits. An earlier failure owns its retry policy.
    if (this.#pump || first?.error) return;
    this.#clearTimers();
    if (first) this.#saveTimer = this.#setTimer(() => this.flush().catch(() => {}), this.#delay);
  }

  stage(key, fields) {
    const normalized = this.#validate(key, fields);
    if (!Object.keys(normalized).length) return;
    const job = this.#jobs.get(key) || {
      fields: {},
      error: null,
      attempt: null,
      replay: false,
      scope: freezeTree(structuredClone(this.#getScope(key))),
    };
    const records = Object.fromEntries(
      Object.entries(normalized).map(([field, value]) => [
        field,
        {
          value,
          revision: ++this.#revision,
          expected: job.fields[field] ? job.fields[field].expected : this.#readExpected(key, field),
        },
      ]),
    );
    Object.assign(job.fields, records);
    if (Object.keys(records).some((field) => job.attempt?.[field])) job.error = null;
    this.#jobs.set(key, job);
    this.#scheduleSave();
    this.#notify({ kind: 'stage', key });
  }

  cancelUnsent(key, field) {
    const job = this.#jobs.get(key);
    if (!job || !Object.hasOwn(job.fields, field)) return false;
    const sent = job.attempt?.[field];
    if (sent) {
      // Only roll back a newer, unsent revision. The original request keeps
      // ownership of its own value until it receives an acknowledgement.
      if (sent.revision === job.fields[field].revision) return false;
      job.fields[field] = sent;
    } else delete job.fields[field];
    if (!Object.keys(job.fields).length) this.#jobs.delete(key);
    if (!this.#jobs.size) this.#clearTimers();
    this.#notify({ kind: 'discard', key });
    return true;
  }

  discard(review) {
    if (this.#pump || !review) return false;
    const job = this.#jobs.get(review.key);
    if (!job) return false;
    let removed = false;
    for (const [field, record] of Object.entries(review.fields)) {
      if (job.fields[field]?.revision === record.revision) {
        delete job.fields[field];
        if (job.attempt) delete job.attempt[field];
        removed = true;
      }
    }
    if (!removed) return false;
    if (job.attempt && !Object.keys(job.attempt).length) {
      job.attempt = null;
      job.replay = false;
      job.error = null;
    }
    if (!Object.keys(job.fields).length) this.#jobs.delete(review.key);
    this.#scheduleSave();
    this.#notify({ kind: 'discard', key: review.key });
    return true;
  }

  flush() {
    if (this.#pump) return this.#pump;
    this.#clearTimers();
    if (!this.#jobs.size) return Promise.resolve();
    this.#pump = Promise.resolve().then(() => this.#drain());
    this.#notify({ kind: 'sending' });
    return this.#pump;
  }

  async #drain() {
    try {
      while (this.#jobs.size) {
        const [key, job] = this.#jobs.entries().next().value;
        // A response can disappear after a commit. Replay that exact request
        // before rebasing newer drafts onto its acknowledgement.
        const snapshot = job.replay ? job.attempt : { ...job.fields };
        job.attempt = snapshot;
        const values = Object.fromEntries(
          Object.entries(snapshot).map(([field, record]) => [field, record.value]),
        );
        const expected = Object.fromEntries(
          Object.entries(snapshot)
            .filter(([, record]) => record.expected !== undefined)
            .map(([field, record]) => [field, record.expected]),
        );
        let result;
        try {
          result = await this.#send(key, values, job.scope, expected);
        } catch (error) {
          job.error = error.message || 'Connection interrupted.';
          job.replay = error.retryable ?? (!error.status || error.status >= 500);
          if (job.replay) {
            this.#retryTimer = this.#setTimer(() => this.flush().catch(() => {}), this.#retryDelay);
          }
          this.#notify({ kind: 'error', key, error });
          throw error;
        }
        job.attempt = null;
        job.replay = false;
        job.error = null;
        for (const [field, record] of Object.entries(snapshot)) {
          if (job.fields[field]?.revision === record.revision) delete job.fields[field];
          else if (job.fields[field]) {
            const receipt = result?.acknowledged;
            const acknowledged =
              receipt?.entity === key && receipt.fields && Object.hasOwn(receipt.fields, field)
                ? receipt.fields[field]
                : record.value;
            job.fields[field] = { ...job.fields[field], expected: acknowledged };
          }
        }
        if (!Object.keys(job.fields).length) this.#jobs.delete(key);
        this.#notify({ kind: 'commit', key, result });
      }
    } finally {
      // Release ownership in the same turn as the last queue check. A later
      // flush must never join a writer that has already stopped draining.
      this.#pump = null;
      this.#notify({ kind: 'idle' });
    }
  }
}
