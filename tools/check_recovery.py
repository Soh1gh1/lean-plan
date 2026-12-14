"""Check session recovery and archive refreshes with a disposable journal and server."""

import json
import tempfile
import threading
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

from leanplan.server import create_server
from leanplan.store import Store
from tools.browser_support import launch_browser

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 16)


def main():
    checks = []
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder), lambda: TODAY)
        store.save_settings({"age": 35, "height": 180, "sex": "male", "onboarding_done": True})
        store.save_entry({"date": "2026-11-15", "weight": 80, "protein": 100})
        store.save_entry({"date": TODAY.isoformat(), "protein": 150})
        server = create_server(store, ROOT / "static")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = launch_browser(p, headless=True)
                page = browser.new_page(viewport={"width": 1200, "height": 780})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}")
                page.get_by_role("heading", name="Overview", exact=True).wait_for()
                page.get_by_role("link", name="Daily journal", exact=True).click()

                # Another client can archive while this page remains open.
                archive_id = store.archive_period({"name": "Other window"})
                page.evaluate("() => refreshDay()")
                picker = page.locator("#journal-period")
                assert picker.locator(f'option[value="{archive_id}"]').count() == 1
                picker.select_option(str(archive_id))
                page.wait_for_function("() => archiveView !== null")
                page.evaluate("() => refreshDay()")
                assert picker.input_value() == str(archive_id)
                checks.append("archive picker adds external archives and preserves selection")
                page.get_by_role("button", name="Open 2026-11-15", exact=True).click()
                store.clear_history()
                page.evaluate("() => refreshDay()")
                assert page.locator("[role=dialog]").count() == 0
                assert picker.input_value() == "current"
                assert picker.locator("option").count() == 1
                assert page.evaluate("archiveView === null && modalArchive === null")
                checks.append(
                    "external clearing removes archive options and closes deleted snapshots"
                )

                # A response obtained before deletion must not reopen a deleted archive.
                store.save_entry({"date": "2026-11-15", "weight": 80})
                archive_id = store.archive_period({"name": "Delayed snapshot"})
                frozen = store.archive(archive_id)
                page.evaluate("() => refreshDay()")
                held = []
                pattern = f"**/api/archives/{archive_id}"
                page.route(pattern, lambda route: held.append(route))
                with page.expect_request(pattern):
                    page.evaluate(
                        "(id) => { window.selectionTask = selectArchive(String(id)); }", archive_id
                    )
                store.clear_history()
                page.evaluate("() => refreshDay()")
                assert len(held) == 1
                held.pop().fulfill(
                    status=200, content_type="application/json", body=json.dumps(frozen)
                )
                page.evaluate("() => window.selectionTask")
                assert page.evaluate("archiveView === null")
                assert picker.input_value() == "current"
                page.unroute(pattern)
                checks.append("late archive response cannot restore a deleted snapshot")

                store.save_entry({"date": "2026-11-15", "weight": 80})
                archive_id = store.archive_period({"name": "Delayed error"})
                page.evaluate("() => refreshDay()")
                pattern = f"**/api/archives/{archive_id}"
                page.route(pattern, lambda route: held.append(route))
                with page.expect_request(pattern):
                    page.evaluate(
                        "(id) => { window.selectionTask = selectArchive(String(id)); }", archive_id
                    )
                page.evaluate('() => selectArchive("current")')
                page.evaluate('() => { document.querySelector("#toast").textContent = ""; }')
                held.pop().fulfill(
                    status=503,
                    content_type="application/json",
                    body='{"error":"Old archive error"}',
                )
                page.evaluate("() => window.selectionTask")
                assert page.locator("#toast").inner_text() == ""
                assert picker.input_value() == "current"
                page.unroute(pattern)
                checks.append("obsolete selection errors do not disturb the current period")

                store.save_entry(
                    {
                        "date": TODAY.isoformat(),
                        "weight": 81,
                        "protein": 150,
                        "steps": 700,
                        "note": "Keep this note",
                    }
                )
                page.evaluate("() => refreshDay()")
                page.get_by_role("link", name="Overview", exact=True).click()
                port = server.server_port
                server.shutdown()
                server.server_close()
                server = create_server(store, ROOT / "static", port)
                threading.Thread(target=server.serve_forever, daemon=True).start()

                # Hold the new token response while a newer edit replaces the first draft.
                page.route("**/api/state", lambda route: held.append(route))
                with page.expect_request("**/api/state"):
                    page.locator("#today-protein").fill("180")
                    page.evaluate("""() => {
                        window.saveTask = flushAll().then(() => ({ok: true}))
                            .catch(error => ({error: error.message}));
                    }""")
                page.locator("#today-protein").fill("190")
                assert len(held) == 1
                held.pop().continue_()
                assert page.evaluate("() => window.saveTask") == {"ok": True}
                page.unroute("**/api/state")
                row = store.entries()[0]
                assert (
                    row["protein"] == 190
                    and row["steps"] == 700
                    and row["note"] == "Keep this note"
                )
                assert page.locator("#today-protein").input_value() == "190"
                assert not page.evaluate("window.leanplanPending")
                checks.append(
                    "restarted server recovers the session without losing newer edits or other fields"
                )

                # A genuine rejection with the current token must not loop or discard data.
                refused = []

                def reject(route):
                    refused.append(route.request.url)
                    route.fulfill(
                        status=403,
                        content_type="application/json",
                        body='{"error":"Still forbidden"}',
                    )

                page.route("**/api/entry", reject)
                page.locator("#today-protein").fill("195")
                result = page.evaluate(
                    '() => flushAll().then(() => "saved").catch(error => error.message)'
                )
                assert result == "Still forbidden" and len(refused) == 1
                assert store.entries()[0]["protein"] == 190
                assert page.evaluate("window.leanplanPending")
                assert page.locator("#today-protein").input_value() == "195"
                page.unroute("**/api/entry")
                page.evaluate("() => flushAll()")
                assert store.entries()[0]["protein"] == 195
                checks.append(
                    "unchanged-token rejection retains the draft and does not retry indefinitely"
                )

                # A rejected historical draft must have an explicit escape route.
                store.clear_history()
                store.save_entry({"date": "2026-11-15", "weight": 80, "protein": 100})
                page.evaluate("() => refreshDay()")
                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.get_by_role("button", name="Open 2026-11-15", exact=True).click()
                page.route("**/api/entry", lambda route: held.append(route))
                with page.expect_request("**/api/entry"):
                    page.locator("#day-protein").fill("150")
                    page.evaluate("() => { flushAll().catch(() => {}); }")
                page.wait_for_function("() => pumpPromise !== null")
                archive_id = store.archive_period({"name": "Archived during edit"})
                frozen = store.archive(archive_id)
                assert len(held) == 1
                held.pop().continue_()
                page.wait_for_selector("#sync-status[data-state=error]")
                page.wait_for_function("() => pumpPromise === null")
                page.unroute("**/api/entry")
                page.get_by_role("button", name="Close", exact=True).click()
                page.get_by_role("link", name="Overview", exact=True).click()
                page.locator("#today-protein").fill("200")
                page.locator("#today-fat").fill("50")
                page.evaluate("() => flushAll().catch(() => {})")
                assert page.evaluate("drafts.size") == 2
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                copied = page.get_by_role("textbox", name="Unsaved changes").input_value()
                assert "15 November 2026" in copied and "Protein: 150 g" in copied
                assert (
                    page.get_by_role("textbox", name="Unsaved changes").get_attribute("readonly")
                    is not None
                )
                assert "closed period" in page.locator("#unsaved-error").inner_text()
                output = ROOT / "test-results" / "recovery"
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output / "unsaved-changes.png"))
                page.get_by_role("button", name="Close", exact=True).click()
                assert page.evaluate("drafts.size") == 2
                checks.append(
                    "failed draft can be reviewed and copied without discarding any pending changes"
                )
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                page.get_by_role("button", name="Retry saving", exact=True).click()
                page.wait_for_function("() => pumpPromise === null")
                assert "closed period" in page.locator("#unsaved-error").inner_text()
                page.get_by_role("button", name="Discard these edits", exact=True).click()
                page.wait_for_selector("#sync-status[data-state=saved]")
                assert page.evaluate("drafts.size") == 0
                assert store.entries()[0]["protein"] == 200 and store.entries()[0]["fat"] == 50
                assert store.archive(archive_id) == frozen
                checks.append(
                    "discarding the blocked draft saves unrelated edits and preserves the frozen archive"
                )

                def offline(route):
                    route.fulfill(
                        status=503,
                        content_type="application/json",
                        body='{"error":"Temporary offline"}',
                    )

                page.route("**/api/entry", offline)
                page.locator("#today-protein").fill("210")
                page.evaluate("() => flushAll().catch(() => {})")
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                page.unroute("**/api/entry")
                page.route("**/api/entry", lambda route: held.append(route))
                with page.expect_request("**/api/entry"):
                    page.get_by_role("button", name="Retry saving", exact=True).click()
                page.wait_for_function("() => pumpPromise !== null")
                assert page.get_by_role(
                    "button", name="Discard these edits", exact=True
                ).is_disabled()
                assert len(held) == 1
                held.pop().continue_()
                page.wait_for_selector("#sync-status[data-state=saved]")
                assert store.entries()[0]["protein"] == 210
                assert page.get_by_role(
                    "button", name="Discard these edits", exact=True
                ).is_disabled()
                assert (
                    page.locator("#unsaved-error").inner_text()
                    == "These edits are no longer pending."
                )
                page.get_by_role("button", name="Close", exact=True).click()
                page.unroute("**/api/entry")
                checks.append(
                    "discard cannot race a write in flight and a successful retry clears the error"
                )

                def refuse_edit(route):
                    route.fulfill(
                        status=400,
                        content_type="application/json",
                        body='{"error":"Rejected edit"}',
                    )

                page.route("**/api/entry", refuse_edit)
                page.evaluate(
                    '(day) => stageFields("entry", day, {protein: 215, fat: 70})', TODAY.isoformat()
                )
                page.evaluate("() => flushAll().catch(() => {})")
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                # Simulate a newer field revision arriving after the review snapshot.
                page.evaluate(
                    '(day) => {stage("entry", day, "protein", 220); clearTimeout(saveTimer);}',
                    TODAY.isoformat(),
                )
                page.unroute("**/api/entry")
                page.get_by_role("button", name="Discard these edits", exact=True).click()
                page.wait_for_selector("#sync-status[data-state=saved]")
                assert store.entries()[0]["protein"] == 220
                assert store.entries()[0]["fat"] == 50
                checks.append("discard applies only to reviewed revisions and keeps newer values")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print(json.dumps({"result": "passed", "checks": checks, "browser_errors": errors}))


if __name__ == "__main__":
    main()
