"""Check stale saves/deletions and archive confirmations across day rollover."""

import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

from leanplan.server import create_server
from leanplan.store import Store
from tools.browser_support import launch_browser

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 11, 16)


def discard(page):
    page.get_by_role("button", name="Review unsaved changes", exact=True).click()
    page.get_by_role("button", name="Discard these edits", exact=True).click()


def finish_conflict(page, held):
    page.wait_for_function("() => pumpPromise !== null")
    assert len(held) == 1
    held.pop().continue_()
    page.wait_for_selector("#sync-status[data-state=error]")
    page.wait_for_function("() => pumpPromise === null")
    page.unroute("**/api/entry")


def main():
    with tempfile.TemporaryDirectory() as folder:
        calendar = [DAY]
        store = Store(Path(folder), lambda: calendar[0])
        store.save_settings({"age": 35, "height": 180, "sex": "male", "onboarding_done": True})
        store.save_entry({"date": "2026-11-15", "weight": 80, "protein": 100})
        store.save_entry({"date": DAY.isoformat(), "protein": 150})
        server = create_server(store, ROOT / "static")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = launch_browser(playwright, headless=True)
                page = browser.new_page(viewport={"width": 1200, "height": 780})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}")
                page.get_by_role("heading", name="Overview", exact=True).wait_for()
                held = []

                # A previously blank field cannot resurrect a deleted day.
                page.route("**/api/entry", lambda route: held.append(route))
                with page.expect_request("**/api/entry"):
                    page.locator("#today-fat").fill("60")
                    page.evaluate("() => { flushAll().catch(() => {}); }")
                store.delete_entry(DAY.isoformat())
                finish_conflict(page, held)
                assert all(row["date"] != DAY.isoformat() for row in store.entries())
                discard(page)
                page.wait_for_function("() => !base.entries.some(row => row.date === base.today)")
                page.locator("#today-fat").fill("70")
                page.evaluate("() => flushAll()")
                assert store.entries()[-1]["fat"] == 70

                # Matching original values cannot authorize an edit to a replacement record.
                page.route("**/api/entry", lambda route: held.append(route))
                with page.expect_request("**/api/entry"):
                    page.locator("#today-fat").fill("80")
                    page.evaluate("() => { flushAll().catch(() => {}); }")
                store.delete_entry(DAY.isoformat())
                store.save_entry({"date": DAY.isoformat(), "fat": 70})
                epoch = store.state()["entry_epochs"][DAY.isoformat()]
                finish_conflict(page, held)
                assert store.entries()[-1]["fat"] == 70
                discard(page)
                page.wait_for_function(
                    "epoch => base.entry_epochs[base.today] === epoch", arg=epoch
                )

                # An old confirmation must not delete that date's newer replacement.
                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.get_by_role("button", name="Open 2026-11-16", exact=True).click()
                page.get_by_role("button", name="Delete day", exact=True).click()
                store.delete_entry(DAY.isoformat())
                store.save_entry({"date": DAY.isoformat(), "fat": 90, "weight": 82})
                page.get_by_role("button", name="Delete day", exact=True).click()
                page.wait_for_function(
                    "() => document.querySelector('.error-message')?.textContent.includes('deleted')"
                )
                assert store.entries()[-1]["fat"] == 90
                page.get_by_role("button", name="Close", exact=True).click()
                page.evaluate("() => refreshDay()")

                # A focused blank field retains its lifetime as well as its original value.
                page.get_by_role("link", name="Overview", exact=True).click()
                page.locator("#today-carbs").focus()
                store.delete_entry(DAY.isoformat())
                page.evaluate("() => refreshDay()")
                page.locator("#today-carbs").fill("30")
                result = page.evaluate(
                    "() => flushAll().then(() => 200).catch(error => error.status)"
                )
                assert result == 409
                assert all(row["date"] != DAY.isoformat() for row in store.entries())
                discard(page)
                page.wait_for_function("() => !base.entries.some(row => row.date === base.today)")
                page.locator("#today-carbs").fill("40")
                page.evaluate("() => flushAll()")

                # The confirmation's displayed end date cannot expand after midnight.
                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.get_by_role("button", name="Archive period", exact=True).click()
                page.get_by_role("heading", name="Archive current period?", exact=True).wait_for()
                calendar[0] += timedelta(days=1)
                before = store.state()
                page.get_by_role("button", name="Archive & start new", exact=True).click()
                page.wait_for_function(
                    "() => document.querySelector('.error-message')?.textContent.includes('day changed')"
                )
                assert store.state() == before
                page.get_by_role("button", name="Close", exact=True).click()
                page.evaluate("() => refreshDay()")
                assert page.evaluate("base.today") == calendar[0].isoformat()
                page.get_by_role("button", name="Archive period", exact=True).click()
                page.get_by_role("button", name="Archive & start new", exact=True).click()
                page.wait_for_selector("[role=dialog]", state="detached")
                assert store.state()["archives"][0]["end_date"] == DAY.isoformat()
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print(
        "Entry lifecycle passed: deleted/recreated days, stale confirmations, focus, fresh edits, midnight archives."
    )


if __name__ == "__main__":
    main()
