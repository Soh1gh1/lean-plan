import { freezeTree } from '../core/numbers.js';

export class JournalState {
  #base = null;
  #state = null;
  #version = 0;
  #model;

  constructor(model) {
    this.#model = model;
  }
  get base() {
    return this.#base;
  }
  get state() {
    return this.#state;
  }
  get version() {
    return this.#version;
  }

  accept(snapshot) {
    this.#model.assertSnapshot(snapshot);
    if (
      this.#base &&
      (!this.#base.journal_id ||
        !snapshot.journal_id ||
        this.#base.journal_id === snapshot.journal_id) &&
      Number.isInteger(snapshot.revision) &&
      Number.isInteger(this.#base.revision) &&
      snapshot.revision < this.#base.revision
    )
      return false;
    this.#base = freezeTree(structuredClone(snapshot));
    this.#version++;
    return true;
  }

  project(jobs) {
    this.#state = this.#model.project(this.#base, jobs);
    return this.#state;
  }
}
