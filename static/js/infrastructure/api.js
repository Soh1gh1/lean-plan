export class HttpError extends Error {
  constructor(
    message,
    status,
    { retryable = status === 0 || status === 408 || status === 429 || status >= 500 } = {},
  ) {
    super(message);
    this.status = status;
    this.retryable = retryable;
  }
}

export class ApiClient {
  #token = null;
  #refresh = null;
  #journal = null;
  #model = null;
  #fetch;
  #timeout;

  constructor({ fetch = globalThis.fetch.bind(globalThis), timeout = 20000 } = {}) {
    this.#fetch = fetch;
    this.#timeout = timeout;
  }

  get token() {
    return this.#token;
  }

  async request(
    path,
    payload,
    refreshToken = true,
    expectedJournal = this.#journal,
    expectedModel = this.#model,
  ) {
    const token = this.#token;
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), this.#timeout);
    let response;
    let result;
    try {
      response = await this.#fetch(
        path,
        payload === undefined
          ? { signal: abort.signal }
          : {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                'X-Leanplan-Token': token || '',
                ...(expectedModel ? { 'X-Leanplan-Model': expectedModel } : {}),
                ...(expectedJournal ? { 'X-Leanplan-Journal': expectedJournal } : {}),
              },
              body: JSON.stringify(payload),
              keepalive: true,
              signal: abort.signal,
            },
      );
      try {
        result = await response.json();
      } catch (error) {
        if (abort.signal.aborted) throw error;
        throw new HttpError('The server returned an unreadable response.', response.status, {
          retryable:
            response.ok ||
            response.status === 408 ||
            response.status === 429 ||
            response.status >= 500,
        });
      }
    } catch (error) {
      if (error instanceof HttpError) throw error;
      throw new HttpError(
        abort.signal.aborted
          ? 'The local server took too long. Your edits are still pending.'
          : error.message || 'Connection interrupted.',
        0,
      );
    } finally {
      clearTimeout(timer);
    }

    if (response.status === 403 && payload !== undefined && refreshToken) {
      if (this.#token === token) {
        this.#refresh ??= this.request('/api/state').finally(() => {
          this.#refresh = null;
        });
        await this.#refresh;
      }
      if (this.#token && this.#token !== token)
        return this.request(path, payload, false, expectedJournal, expectedModel);
    }
    if (!response.ok) throw new HttpError(result?.error || 'Could not save.', response.status);
    if (!result || typeof result !== 'object')
      throw new HttpError('The server returned invalid data.', response.status, {
        retryable: false,
      });
    if (typeof result.token === 'string' && (!this.#token || this.#token === token)) {
      this.#token = result.token;
      if (typeof result.model?.id === 'string') this.#model = result.model.id;
      if (typeof result.journal_id === 'string') this.#journal = result.journal_id;
    }
    return result;
  }
}
