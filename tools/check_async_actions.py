"""Check delayed exports, confirmed mutations and setup across midnight without real data."""

import csv
import json
import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

from leanplan.server import create_server
from leanplan.store import Store
from tools.browser_support import launch_browser

ROOT = Path(__file__).resolve().parents[1]


def main():
    checks = []
    clock = [date(2026, 11, 16)]
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder), lambda: clock[0])
        store.save_settings({"age": 35, "height": 180, "sex": "male", "onboarding_done": True})
        store.save_entry({"date": "2026-11-15", "weight": 80, "protein": 100})
        archive_id = store.archive_period({"name": "Prior period"})
        store.save_entry({"date": clock[0].isoformat(), "protein": 150})
        server = create_server(store, ROOT / "static")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = launch_browser(p, headless=True)
                page = browser.new_page(
                    viewport={"width": 1200, "height": 780}, accept_downloads=True
                )
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url)
                page.get_by_role("heading", name="Overview", exact=True).wait_for()
                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.locator("#journal-period").select_option(str(archive_id))
                page.wait_for_function("() => archiveView !== null")

                held = []
                page.route("**/api/export/csv?archive=*", lambda route: held.append(route))
                with page.expect_request("**/api/export/csv?archive=*"):
                    page.get_by_role("button", name="CSV", exact=True).click()
                page.locator("#journal-period").select_option("current")
                page.wait_for_function("() => archiveView === null")
                assert len(held) == 1
                with page.expect_download() as event:
                    held.pop().continue_()
                download = event.value
                assert download.suggested_filename == f"leanplan-archive-{archive_id}.csv"
                exported = Path(folder) / "selected.csv"
                download.save_as(exported)
                with exported.open(encoding="utf-8-sig", newline="") as stream:
                    rows = list(csv.reader(stream, delimiter=";"))
                assert [row[0] for row in rows[1:]] == ["2026-11-15"]
                page.unroute("**/api/export/csv?archive=*")
                checks.append("export keeps selected archive and filename while selection changes")

                page.get_by_role("button", name="Open 2026-11-16", exact=True).click()
                page.get_by_role("button", name="Delete day", exact=True).click()
                page.route("**/api/delete", lambda route: held.append(route))
                with page.expect_request("**/api/delete"):
                    page.get_by_role("button", name="Delete day", exact=True).click()
                page.wait_for_function("() => modalActionPromise !== null")
                page.evaluate("""() => {
                    window.actionWaitDone = false;
                    window.actionWaitError = null;
                    window.flushAll().then(() => window.actionWaitDone = true)
                        .catch(error => window.actionWaitError = error.message);
                }""")
                page.keyboard.press("Escape")
                assert page.locator("[role=dialog]").get_attribute("aria-busy") == "true"
                assert page.get_by_role("button", name="Close", exact=True).is_disabled()
                assert page.evaluate("window.leanplanPending && !window.actionWaitDone")
                checks.append("confirmed delete stays open and blocks close until the response")
                assert len(held) == 1
                held.pop().fulfill(
                    status=503,
                    content_type="application/json",
                    body='{"error":"Temporary failure"}',
                )
                page.wait_for_function(
                    "() => modalActionPromise === null && window.actionWaitError !== null"
                )
                assert page.locator(".error-message").inner_text() == "Temporary failure"
                assert page.get_by_role("button", name="Delete day", exact=True).is_enabled()
                assert page.get_by_role("button", name="Delete day", exact=True).evaluate(
                    "(button) => button === document.activeElement"
                )
                assert len(store.entries()) == 1
                assert not page.evaluate("window.actionWaitDone")
                page.unroute("**/api/delete")
                checks.append("failed delete preserves data, reports the error and permits retry")
                page.get_by_role("button", name="Delete day", exact=True).click()
                page.wait_for_selector("[role=dialog]", state="detached")
                assert store.entries() == []
                checks.append("retry deletes only the selected current day")

                store.save_entry({"date": clock[0].isoformat(), "weight": 81, "protein": 160})
                clock[0] += timedelta(days=1)
                page.evaluate("() => refreshDay()")
                page.get_by_role("button", name="Archive period", exact=True).click()
                page.locator("#archive-name").fill("Delayed archive")
                page.route("**/api/period/archive", lambda route: held.append(route))
                with page.expect_request("**/api/period/archive"):
                    page.get_by_role("button", name="Archive & start new", exact=True).click()
                page.wait_for_function("() => modalActionPromise !== null")
                page.evaluate("""() => {
                    window.actionWaitDone = false;
                    window.flushAll().then(() => window.actionWaitDone = true);
                }""")
                page.keyboard.press("Escape")
                page.keyboard.press("Tab")
                assert page.locator("[role=dialog]").get_attribute("aria-busy") == "true"
                assert page.locator("#archive-name").is_disabled()
                assert not page.evaluate("window.actionWaitDone")
                checks.append("archive confirmation waits and cannot be dismissed mid-request")
                assert len(held) == 1
                held.pop().continue_()
                page.wait_for_selector("[role=dialog]", state="detached")
                page.wait_for_function("() => window.actionWaitDone && !window.leanplanPending")
                assert len(store.state()["archives"]) == 2
                assert store.entries() == []
                checks.append("close flush waits for successful archiving")
                page.unroute("**/api/period/archive")

                store.save_settings({"onboarding_done": False})
                page.goto(url)
                page.get_by_role("heading", name="Your profile", exact=True).wait_for()
                page.get_by_role("button", name="Continue", exact=True).click()
                clock[0] += timedelta(days=1)
                page.evaluate("() => refreshDay()")
                assert (
                    page.locator("#setup-weight").get_attribute("data-date") == clock[0].isoformat()
                )
                assert page.locator("#modal-title").inner_text() == "Starting point"
                page.locator("#setup-weight").fill("82")
                page.evaluate("() => flushAll()")
                assert [(row["date"], row["weight"]) for row in store.entries()] == [
                    (clock[0].isoformat(), 82)
                ]
                checks.append(
                    "setup preserves its step and records weight on the new date after midnight"
                )
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print(json.dumps({"result": "passed", "checks": checks, "browser_errors": errors}))


if __name__ == "__main__":
    main()
