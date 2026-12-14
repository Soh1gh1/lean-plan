# Lean Plan

An offline Python journal for weight and daily macros. The interface is English and always dark.

This repository contains the source code. Personal journals, backups, screenshots, compiled executables and the bundled Python runtime are excluded.

## Download for Windows

Download the Windows x64 EXE from [Releases](https://github.com/Soh1gh1/lean-plan/releases/latest) and double-click it. Python and application libraries are included. GitHub's **Source code (zip)** is for running from source. Local builds in `dist/` can be newer than the published release.

The desktop interface requires [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/). Install the Evergreen x64 runtime if it is missing. The standalone EXE stores your journal in `%LOCALAPPDATA%\Lean Plan\data`, so closing the app or replacing the EXE preserves it. Existing source/portable builds continue using their own `data` folder.

## Run from source

Use Python 3.11 or newer. On Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[desktop]"
.\.venv\Scripts\python.exe app.py
```

The desktop shell uses Microsoft Edge WebView2. To run in a browser without desktop dependencies, use `python app.py --browser`.

For an existing portable build, double-click **Lean Plan.exe** or **Start Lean Plan.cmd**. Keep its `app.py`, `leanplan`, `static` and `.runtime` folders together. Launcher and runtime build scripts are in `tools/`.

## Build the standalone EXE

Create an isolated environment on Windows x64, install `requirements-build.txt`, then run `python tools/build_exe.py` with that environment's Python. The output is in `dist/`. Static assets and desktop libraries are bundled; journals, backups and development files are excluded.

## Use

- The optional two-step setup collects an adult profile and starting/goal weight. BMR uses Mifflin–St Jeor and requires weight, height, adult age and an explicitly selected sex coefficient. MET defaults to **2.25** and is adjusted separately in Settings.
- Edit weight directly in **Latest weight** on Overview. The next section separates calculated calories/TEF from protein, carbs and fat inputs. Activity contains training time, calculated training energy, steps and walking energy. A full-width weight chart sits below these sections.
- Edit **Calories** directly to use a manual intake value. Leave the field empty to calculate from macros. Manual values appear in teal in the editor, journal, day details and calorie chart. Changes update totals and balances immediately and save automatically. Clearing a manual value restores the formula; an explicit zero remains a recorded manual value. TEF always uses macros.
- Settings also apply automatically. There are no save buttons or calorie targets.
- An invalid field shows **Invalid value · unsaved**. Correct it or press **Esc** in that field to restore the last accepted value. A valid prefix that is still waiting to be sent is cancelled if the input becomes invalid. A value already sent may have been saved.
- **Daily journal** is a list of days, newest first, with eight days per page and no scrolling. Click a date to view or edit its Measurements or Activity. Missing days remain empty and can be filled later.
- **Archive period** closes completed days through yesterday. Name the archive (for example, Cut or Maintain); today's entries stay in the current period. Current totals, averages and charts use only that current period. The last known weight carries over for BMR without becoming a new measurement or weight-average sample.
- Select a saved period above the journal list to review its days and totals. Archives are read-only snapshots: future profile/MET changes do not recalculate them. CSV exports from an archive include only that selected period; the JSON export includes all periods.
- Entering or editing a previous day permanently marks it **Late entry**, including in CSV/JSON archives. Late records use the same formulas and enter statistics once enough data is available.
- Delete an individual active date from its detail view, or clear all history with confirmation. Clearing removes current entries and archives, keeps the profile and starts a fresh journal today. A local safety backup is created before clearing or archiving.
- Delayed edits cannot recreate a day deleted in another window. If another window changes the journal while you confirm deletion, clearing or archiving, close the dialog and review the updated journal before trying again. Reopen an archive confirmation after midnight to check its new end date.
- **Insights** contains full-width weight and calorie charts, a seven-day rolling mean and an optional weight goal. The chart section has the same coordinates and dimensions as the weight chart on Overview.
- Use **Tab** to focus a chart, **←** and **→** to move between recordings, and **Home** or **End** to jump to the first or last point. Tooltips show the full date. Date labels include the year when the chart crosses a year boundary.

## Window and layout

The interface uses one **1200 × 780** logical canvas. All pages share the same header and content origin, content bounds, panel radii and control sizes. There are no page scroll areas or breakpoint-dependent rearrangements.

On Windows the preferred client size is **1200 × 780 DIPs**: about a quarter of a 2560 × 1440 screen at 100% scaling, including the native frame. The window grows with Windows' per-monitor DPI, rather than filling the available monitor. It is reduced uniformly only if needed to fit the work area, including native borders, taskbar and margins. The native window cannot be resized or maximized; full screen, title-bar maximize gestures and browser zoom are disabled. Moving to a display with a different work area or DPI recalculates its bounds. This follows Microsoft's [DIP sizing](https://learn.microsoft.com/en-us/windows/win32/learnwin32/dpi-and-device-independent-pixels) and [Per-Monitor V2 guidance](https://learn.microsoft.com/en-us/windows/win32/hidpi/high-dpi-desktop-application-development-on-windows).

## Calculations

| Value       | Formula                                                                                |
| ----------- | -------------------------------------------------------------------------------------- |
| Calories    | Manual value when entered; otherwise `protein × 4 + fat × 9 + carbs × 4`               |
| TEF         | `protein × 4 × 0.25 + carbs × 4 × 0.075 + fat × 9 × 0.02`                              |
| BMR         | `10 × kg + 6.25 × cm − 5 × age + sex constant` (Mifflin–St Jeor; male +5, female −161) |
| Training    | `minutes × (MET − 1) × 3.5 × kg ÷ 200`                                                 |
| Expenditure | BMR + the available training, walking and TEF components                               |
| Balance     | Expenditure − calories; positive is deficit, negative is surplus                       |

These are estimates of resting energy, TEF and activity energy. **Walking energy** means active walking kcal only; steps are a separate count and never add duplicate energy. Unlogged activity is not estimated, and there is no hidden activity multiplier. Today's balance combines a full day's resting estimate with the intake and activity entered so far. Before food is logged today, its balance uses zero intake and equals estimated expenditure; adding food updates it immediately. This is a full-day estimate, not energy already spent. A recorded current day contributes this estimate to the period balance; a completely empty day only shows a preview and creates no history or average sample. Completed days with missing food remain unknown, including when archived. Settings → Formulas explains the coefficients. Independent control examples and calculation checks are in `tests/test_calculation_audit.py` and `tools/check_calculations.py`.

BMR uses the latest known total body weight, height, adult age and sex coefficient. Missing profile inputs leave BMR and the balance unknown; intake and TEF can still be recorded. Legacy body-composition inputs no longer switch equations. Profile changes recalculate the active period; archived snapshots retain their original formula, settings and results. Mifflin–St Jeor estimates resting energy and does not guarantee individual accuracy. The equation comes from [Mifflin et al. (1990)](https://pubmed.ncbi.nlm.nih.gov/2305711/).

Automatic calories and TEF sum the macros entered so far, even when only protein, carbs or fat is present. Blank macro fields stay unknown in storage and add no contribution; explicit zero values are recorded as zero. When all three macros are empty, TEF remains unknown; intake is known only if manual calories are entered. Missing readouts display a small **No data** without units. Empty calorie and weight inputs show their calculated or carried value as a placeholder, without storing it as a manual entry. Missing activity contributes no invented energy. Completely skipped days affect neither totals nor averages.

Without a new weight, calculations use the latest measurement on an earlier date. Carried weight is shown as an input placeholder and is not stored as a new measurement or added to the weight average. Weight charts plot only explicitly recorded weights, end at the last actual measurement and label only measurement dates. With many measurements, some date labels are spaced out to keep them readable; every point still has its date in the tooltip. Equal weights recorded on different dates remain separate measurements. Filling an old weight recalculates subsequent days using the last measurement known on each date. MET is edited only in Settings; changing it recalculates today's training and sets the default for new records. Earlier days retain their own intensity. Notes are no longer shown in the interface; legacy notes remain in stored archives.

## Autosave and storage

The screen calculates optimistic updates immediately. Local writes are coalesced and processed sequentially; responses cannot overwrite newer input. Updates send only changed fields and their original values. Different fields can merge across windows; conflicting changes to the same field stay unsaved for review instead of silently replacing each other. Interrupted writes retain their drafts and retry automatically. Click **Not saved · review** to inspect and copy a failed draft, retry saving, or explicitly discard those edits so the remaining queue can continue. Discard is unavailable while a write is in flight and does not remove newer edits or drafts for other days. **Saved on device** indicates when the queue is empty. The desktop window waits for pending changes before closing. Drafts are held in memory until saved or discarded.

Clearing history changes the journal identity, preventing delayed requests from old windows from recreating removed data. A calculation-contract fingerprint prevents incompatible live windows from saving with outdated rules. Identical repeated writes do not change timestamps or mark a previously on-time entry as late. Lost commit responses are resolved by replaying the exact uncertain request before newer edits are sent. A focused editor retains the original value the user saw, so an external refresh cannot silently authorize overwriting another window's change.

Live and server calculations round to three decimal places with the same symmetric rule. Summaries and exports use a consistent database snapshot. JSON chooses the explicit manual intake or recalculates from macros rather than trusting old cached calorie values. `calorie_override` stores the optional manual input; `calculated_calories` and `calories_source` retain the formula result and provenance. Existing cached calories are never converted into manual input during migration. Archived snapshots remain unchanged. Weekly change is the difference of the two seven-day measurement averages and needs at least one actual weight in each window.

Records are in **`data/leanplan.sqlite3`**. Safety snapshots are stored in **`data/backups/`** before the first change each day, deletions, and schema upgrades. Concurrent saves preserve the original daily snapshot. Lean Plan checks each new backup before publishing it. When a daily copy is damaged, Lean Plan keeps the damaged file with a `.damaged` extension and makes a fresh copy from the current journal before saving. An unreadable backup stops the write so you can resolve the file access problem and retry.

Export CSV or all data as JSON from Settings. CSV includes effective calories, calculated calories, the manual input, calorie source and late-entry provenance. JSON version 4 includes current entries, their carryover weight, journal boundaries and full frozen archives. Archiving and resetting the active journal happen in one SQLite transaction. To move the journal, close the application and copy its `data` folder. Keep an additional copy elsewhere for protection against disk loss.

The application has no cloud service, accounts, online fonts or analytics. Its interface is served only on loopback. Cloud authentication/sync can be added separately later.

## Development

Python 3.11+ runs the server and model with the standard library. `pywebview` provides the optional desktop shell. See [Architecture and behavioral contracts](docs/ARCHITECTURE.md) for the folder structure, dependency direction, transaction ownership and autosave protocol.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,desktop]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe tools/verify.py --desktop
```

An installed Edge, Chrome or Chromium can replace the Playwright browser download. Omit `--desktop` on platforms without the Windows shell. The runner sets the import path and writes individual logs plus `report.json` to `test-results/verification/`. It runs Ruff lint/format checks, Python unit/invariant tests, pure JavaScript tests using Playwright's bundled Node, browser scenarios and the layout matrix. `LEANPLAN_BROWSER`, `LEANPLAN_NODE` and `LEANPLAN_DESKTOP_PYTHON` override runtime discovery.

For frontend formatting, install Node 22+ and run `npm ci`, then `npm run format:check` or `npm run format`. Python formatting uses `python -m ruff format app.py leanplan tests tools`. Node and npm are development tools; the app runs directly from the checked-in ES modules.

UI checks use disposable data and an injected calendar. They cover instant recalculation, autosave order, interrupted writes, lost acknowledgements, focused edits during external refreshes, same-field conflicts between windows, stale requests after reset or deletion, invalid Unicode, empty fields, late entries, skipped days, journal pagination, archive boundaries and confirmations across midnight, read-only snapshots, history deletion and exports. Shared validation cases compare Unicode whitespace, text lengths and numeric parsing between Python and JavaScript. Independent Decimal reference cases audit calculations and randomized sparse journals audit rolling averages. Layout checks export review screenshots, compare exact page coordinates and check overflow across viewport/DPI configurations. The native desktop check verifies work-area bounds, DPI-aware preferred sizing, blocked maximize/fullscreen commands and flushing pending edits on immediate close. After building, `python tools/check_exe.py dist/Lean-Plan-1.9.4-Windows-x64.exe` verifies the standalone artifact with an isolated profile and Python removed from PATH.

**Start Lean Plan.cmd** opens the same GUI launcher as **Lean Plan.exe**, without keeping a console window attached to the app. Logs are in `data/app.log`. To run in a console for diagnostics: `.\.runtime\python.exe app.py`. To use the browser: `.\.runtime\python.exe app.py --browser`.

The Windows shell logs WebView2 process failures and automatically reloads a failed renderer or recreates a failed browser control. Recovery uses the saved local journal and retains the window geometry. Repeated failures show a native message instead of an empty window; the app can still close if its renderer is unavailable. `tools/check_startup.py` checks the actual CMD/EXE launch, rendered pixels and recovery from intentionally terminated WebView2 processes using isolated test data.
