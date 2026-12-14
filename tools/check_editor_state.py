"""Exercise the actual editors across calendar, period and loading transitions."""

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
    with tempfile.TemporaryDirectory() as folder:
        calendar = [date(2026, 12, 31)]
        store = Store(Path(folder), lambda: calendar[0])
        store.save_settings({"onboarding_done": True})
        store.save_entry({"date": calendar[0].isoformat(), "weight": 81, "protein": 105})
        server = create_server(store, ROOT / "static")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = launch_browser(playwright, headless=True)
                page = browser.new_page(viewport={"width": 1200, "height": 780})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url)
                protein = page.locator("#today-protein")
                protein.wait_for()

                # The first snapshot of a new day can be an autosave response.
                calendar[0] += timedelta(days=1)
                protein.fill("110")
                page.evaluate("() => flushAll()")
                assert page.evaluate("base.today") == "2027-01-01"
                assert protein.get_attribute("data-date") == "2027-01-01"
                assert protein.input_value() == ""
                assert page.locator("header time").inner_text() == "1 January 2027"
                assert page.locator("#latest-weight-input").get_attribute("placeholder") == "81.0"
                protein.fill("120")
                page.evaluate("() => flushAll()")
                assert [row["protein"] for row in store.entries()] == [110, 120]

                # An invalid extension must not save its pending valid prefix.
                protein.focus()
                protein.evaluate("""input => {
                    for (const value of ['999', '9999']) {
                        input.value = value;
                        input.dispatchEvent(new Event('input', {bubbles: true}));
                    }
                }""")
                page.evaluate("() => flushAll()")
                assert store.entries()[-1]["protein"] == 120
                assert page.locator("#sync-status").get_attribute("data-state") == "error"
                assert protein.get_attribute("aria-invalid") == "true"
                protein.press("Escape")
                assert protein.input_value() == "120"
                assert protein.get_attribute("aria-invalid") is None
                assert page.locator("#sync-status").get_attribute("data-state") == "saved"

                # Another window closes a period while its day editor is open.
                page.get_by_role("link", name="Daily journal").click()
                page.get_by_role("button", name="Open 2026-12-31").click()
                archive_id = store.archive_period({"name": "December"})
                page.evaluate("() => refreshDay()")
                assert page.locator("[role=dialog]").count() == 0
                picker = page.locator("#journal-period")
                assert picker.input_value() == "current"

                # While switching periods the old rows and export cannot be used.
                held = []
                pattern = f"**/api/archives/{archive_id}"
                page.route(pattern, lambda route: held.append(route))
                with page.expect_request(pattern):
                    picker.select_option(str(archive_id))
                page.evaluate("() => refreshDay()")
                assert picker.input_value() == str(archive_id)
                assert page.get_by_role("button", name="CSV", exact=True).is_disabled()
                assert page.locator(".journal-row").first.is_disabled()
                held.pop().continue_()
                page.wait_for_function("() => archiveView !== null")
                assert page.get_by_role("button", name="CSV", exact=True).is_enabled()
                assert page.locator(".journal-row").first.is_enabled()
                page.unroute(pattern)
                picker.select_option("current")
                page.wait_for_function("() => archiveView === null")

                # Clearing with a stale confirmation must spare newer records.
                page.get_by_role("button", name="Clear history", exact=True).click()
                store.save_entry({"date": "2027-01-01", "protein": 135})
                page.evaluate("() => refreshDay()")
                dialog = page.locator("[role=dialog]")
                dialog.get_by_role("button", name="Clear history", exact=True).click()
                page.wait_for_function("() => modalActionPromise === null")
                assert store.entries()[-1]["protein"] == 135
                assert "changed" in dialog.locator(".error-message").inner_text()
                dialog.get_by_role("button", name="Cancel").click()

                # A failed first read leaves a working retry and no active editors.
                page.route(
                    "**/api/state",
                    lambda route: route.fulfill(status=503, json={"error": "Temporarily busy"}),
                    times=1,
                )
                page.goto(url + "/?retry-check#overview")
                page.locator(".load-error").wait_for()
                page.get_by_role("link", name="Settings").click()
                assert page.locator("#sync-status").get_attribute("data-state") == "error"
                page.get_by_role("button", name="Try again").click()
                protein.wait_for()
                assert protein.input_value() == "135"
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print("Editor checks passed for midnight, validation, archives, confirmations and startup.")


if __name__ == "__main__":
    main()
