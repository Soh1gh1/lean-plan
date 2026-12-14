# Architecture and behavioral contracts

Lean Plan is an offline desktop application with a loopback HTTP interface. Python owns the journal and calculation rules. The browser projects pending edits immediately, using a detached calculation contract supplied by the server. There is no frontend build step or production Node dependency.

## Dependency direction

```mermaid
flowchart TD
    Desktop[app.py / desktop shell] --> Composition[Store: composition root]
    Desktop --> HTTP[transport: HTTP / assets / exports]
    Composition --> Application[application: JournalService]
    Composition --> Persistence[persistence: SQLite adapters]
    HTTP --> Application
    Application --> Ports[application: repository / transaction protocols]
    Application --> Domain[domain: validation / calculations / projections]
    Persistence -. implements .-> Ports
    Persistence --> Domain
```

The HTTP adapter receives the journal dependency from its caller. It does not instantiate a database. `Store` preserves the existing public API while assembling the concrete adapters. Domain functions have no database, transport or desktop dependencies. Application commands depend on protocols rather than SQLite.

| Location                                                  | Responsibility                                                                           |
| --------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `leanplan/domain/specification.py`                        | Immutable field specifications, defaults, coefficients and the JSON calculation contract |
| `leanplan/domain/validation.py`, `numbers.py`, `text.py`  | Input validation, finite decimal parsing and Unicode normalization                       |
| `leanplan/domain/nutrition.py`, `energy.py`, `journal.py` | Pure calculations and chronological projections                                          |
| `leanplan/application/journal.py`                         | Journal commands, queries, archive boundaries and concurrency policy                     |
| `leanplan/application/ports.py`                           | Repository, transaction and unit-of-work interfaces                                      |
| `leanplan/persistence/`                                   | Connection lifetime, SQL, schema migration and atomic backup publication                 |
| `leanplan/transport/`                                     | HTTP framing, local-origin policy, static assets and CSV serialization                   |
| `static/js/core/`                                         | Pure numeric and calendar helpers                                                        |
| `static/js/domain/model.js`                               | Pure validation and optimistic projection using the server contract                      |
| `static/js/application/`                                  | Immutable accepted state and the autosave queue                                          |
| `static/js/infrastructure/api.js`                         | HTTP, deadlines and session recovery                                                     |
| `static/js/ui/`                                           | Page rendering and display formatting                                                    |
| `static/app.js`                                           | Composition, navigation, DOM events and dialog coordination                              |

Mutable service state is private to its owner. Snapshots passed to the interface are copied and frozen. Pure calculations do not modify their inputs. A small compatibility bridge in `app.js` exposes inspection helpers for the existing desktop and browser checks; application modules communicate through imports and injected callbacks.

## Command and storage contract

1. A date-sensitive command reads its injected calendar once.
2. SQLite `BEGIN IMMEDIATE` reserves the writer before reading values used by the command.
3. Validation, active-period checks and concurrency checks happen before mutation.
4. A required backup copies the committed database through a separate connection while the writer reservation is held. It is published by atomic replacement only after the copy completes. Creating a backup after transaction writes is forbidden.
5. The command writes all related rows and increments the revision in the same transaction. Any exception rolls back the database changes. Connections close explicitly.

Schema initialization is serialized by the same writer reservation. A legacy schema is backed up before DDL. Individual schema statements stay inside the transaction; `executescript()` is deliberately avoided because it would commit the reservation implicitly.

Queries read settings, entries, boundaries, archives and revision from one read transaction. Calculations and serialization use that captured snapshot. Archives store their own settings and derived values and are never recalculated when the active profile changes. Missing archive dates remain unknown.

## Concurrency and autosave

Four identifiers have different responsibilities:

- `journal_id` identifies a journal generation. Clearing history rotates it, so old windows cannot recreate deleted records through a delayed save.
- `revision` orders committed changes within a generation. The interface refuses an older snapshot from that same generation.
- `model.id` hashes the canonical calculation and validation contract. Requests from a window using incompatible rules fail with HTTP 409.
- `entry_epochs[date]` changes whenever that active date is deleted. Its persistent tombstone prevents old drafts and old delete confirmations from affecting a deleted or replacement record, including edits to fields that were previously blank. Independent first writes can still merge because creating a record does not advance its epoch.

The browser stages a field's original value alongside its desired value. The server compares these original values inside the write transaction. Changes to separate fields can merge. A different concurrent change to the same field returns HTTP 409 and preserves the draft for review. Replaying a value already present succeeds without another mutation. Legacy API clients may omit the optional original-value and identity headers; the bundled interface always supplies them.

A focused editor captures its original value when focus begins. Its own successful acknowledgements advance that baseline; external refreshes do not. This preserves the cursor while ensuring that a value the user has not seen cannot become the accepted baseline for overwriting another window's change.

The queue coalesces edits per entity and sends one request at a time. Each field has a local revision. An acknowledgement removes only the revision that was sent; a newer edit stays queued and rebases its original value onto the canonical value acknowledged by its own request. The acknowledgement is separate from the accompanying fresh state, which may already include another writer's changes.

Network and server failures retain the draft and schedule a delayed retry. If the server may have committed before its response was lost or truncated, the queue replays the exact uncertain request before sending newer edits. An idempotent acknowledgement then rebases those newer edits. Validation and conflict errors retain drafts for explicit review and cancel earlier retry timers. Discard removes only the reviewed revisions, removes those fields from any uncertain retry and is disabled during a request. Rendering errors cannot turn a successfully committed request into another write. The native close check reads queue ownership directly, independently of the rendered save indicator. Drafts live in memory; they are not a crash-recovery journal.

Identical entry/settings writes do not change timestamps, revision or late-entry provenance. Blank changes do not create a missing historical record. Explicit zero remains different from an absent value. Destructive actions wait for the queue, lock their dialog while running, and are bound to the journal generation in which the action began. Date-specific edits capture the entry epoch at staging or when focus begins. Delete confirmations capture it when opened. Epoch updates and deletions commit together; clearing history removes their tombstones and rotates the journal identity. Legacy API clients can omit these optional guards, while the bundled interface supplies them.

An archive confirmation captures its displayed end date. The command rejects it if the calendar advances before confirmation, so a preview cannot silently expand to include another day. Closing and reopening the dialog captures the new boundary.

The interface waits for pending saves before opening a delete, clear or archive confirmation. It captures the current journal identity and revision when the dialog opens. The server checks the optional `expected_revision` under its write reservation before making a backup or changing rows. A later refresh leaves the open confirmation bound to its original revision. New edits in any window require a fresh review.

When an editor becomes invalid, the queue cancels its unsent revision and preserves the last attempted revision if a request is in flight. Other fields retain their pending values. The invalid text stays in the editor until the user corrects it, restores the accepted value with Escape or leaves the editor page. It never becomes a valid draft by itself.

## Calculation contract

Field limits, numeric grammar, defaults and coefficients come from `domain/specification.py`. The server supplies a detached JSON version in `/api/state`; the browser uses it for validation, controls and optimistic calculations. Changes to these rules automatically change their fingerprint. Python remains authoritative when saving.

Contract version 2 also defines the exact characters removed at text/numeric boundaries and requires Unicode scalar text. It preserves the previous Python whitespace behavior explicitly; JavaScript's built-in `trim()` differs for several Unicode characters. Names, notes and archive names reject unpaired UTF-16 surrogates before backup or SQL operations. Valid supplementary characters, including emoji, count as one character. Browser field lookup checks the contract's own properties so inherited JavaScript object properties cannot become editable fields.

Contract version 3 accounts for the magnitude of both operands when rounding differences. This keeps small changes in weight and energy balance consistent near half-thousandth boundaries. Editing an unrelated field in a legacy entry preserves a missing MET and its original calculation fallback. The storage and JSON export formats are unchanged.

The current day's balance uses a full-day expenditure estimate and intake entered so far; absent intake is provisionally zero. A completely empty current day is a preview and adds no statistical sample. Past days without recorded intake remain unknown. Carried weight enables calculations without inventing a measurement. An explicit manual calorie value overrides macro calories, while TEF continues using macros.

The Python reference tests compare 500 generated cases against independent Decimal calculations and audit sparse weight journals. JavaScript checks cover shared input limits, rounding, projections, queue interleavings and session recovery. Browser checks exercise the actual HTTP/UI combination, including conflicting writers, reset races, archived gaps, failed writes and day changes.

## Verification and distribution

Run `python tools/verify.py` in an environment installed with `.[dev]`. Add `--desktop` on Windows with desktop dependencies installed. Every check gets an isolated test journal; reports and logs are written to `test-results/verification/`. Playwright's bundled Node runs the pure JavaScript tests. An installed Edge/Chrome/Chromium or a Playwright browser runs UI checks. `LEANPLAN_BROWSER`, `LEANPLAN_NODE` and `LEANPLAN_DESKTOP_PYTHON` can override those runtimes.

Ruff checks Python formatting and imports. Prettier checks frontend formatting through `npm run format:check` after `npm ci`. Architecture tests enforce layer import boundaries. Test fixtures are disposable; verification does not read or modify a personal journal.

`tools/build_exe.py` includes the Python packages and the entire static module tree in the standalone Windows executable. `tools/check_exe.py <path>` copies that executable into a temporary profile, starts it with Python removed from PATH, exercises persistence across restarts and closes only its own process tree. Building locally does not publish a release.

If the WebView2 debug port is unavailable, run `python tools/check_exe.py <path> --browser` and `python tools/check_startup.py --launcher exe --browser`. These checks start the real desktop process and drive its loopback UI in a separate headless browser. The EXE check waits for that browser to finish saving before closing the native window. The startup check also captures the native window. Run `tools/verify.py --desktop` to test immediate close with pending edits in the embedded WebView itself. Simulated renderer crashes require the direct WebView2 connection.

These contracts protect the tested invariants. They do not establish the absence of every possible defect, and backups on the same disk do not protect against disk loss.
