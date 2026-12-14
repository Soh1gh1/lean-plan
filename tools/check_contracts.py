"""Exercise UI validation, frozen gaps and stale-window writes against the real HTTP adapter."""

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
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder), lambda: TODAY)
        store.save_settings({"age": 35, "height": 180, "sex": "male", "onboarding_done": False})
        store.save_entry({"date": "2026-11-14", "weight": 80, "protein": 100})
        store.save_entry({"date": TODAY.isoformat(), "weight": 81, "protein": 150})
        server = create_server(store, ROOT / "static")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = launch_browser(p, headless=True)
                page = browser.new_page(viewport={"width": 1200, "height": 780})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/#settings")
                page.get_by_role("heading", name="Your profile", exact=True).wait_for()
                dialog = page.locator("[role=dialog]")
                dialog.locator("[name=name]").evaluate("""input => {
                    input.value = String.fromCharCode(0xd800);
                    input.dispatchEvent(new Event('input', {bubbles:true}));
                }""")
                assert dialog.locator("[name=name]").get_attribute("aria-invalid") == "true"
                assert not page.evaluate("window.leanplanPending")
                assert store.settings()["name"] == ""
                dialog.locator("[name=name]").fill("🙂" * 60)
                dialog.locator("[name=age]").fill("17")
                page.get_by_role("button", name="Continue", exact=True).click()
                assert page.locator("#modal-title").inner_text() == "Your profile"
                dialog.locator("[name=age]").fill("35")
                page.get_by_role("button", name="Continue", exact=True).click()
                assert page.locator("#modal-title").inner_text() == "Starting point"
                page.locator("#setup-weight").fill("19")
                page.get_by_role("button", name="Done", exact=True).click()
                assert page.locator("#modal-title").inner_text() == "Starting point"
                assert not store.settings()["onboarding_done"]
                page.get_by_role("button", name="Skip for now", exact=True).click()
                page.evaluate("() => flushAll()")
                assert store.settings()["name"] == "🙂" * 60
                assert store.entries()[-1]["weight"] == 81
                page.get_by_role("link", name="Overview", exact=True).click()
                limits = page.locator("input[data-kind=entry]").evaluate_all("""(inputs) => inputs.every(input => {
                    const spec = base.model.entry_fields[input.name];
                    return !spec || Number(input.min) === spec.minimum && Number(input.max) === spec.maximum;
                })""")
                assert limits

                archive_id = store.archive_period({"name": "Frozen gaps"})
                frozen = store.archive(archive_id)
                store.save_settings({"age": 60, "training_met": 5})
                page.evaluate("() => refreshDay()")
                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.locator("#journal-period").select_option(str(archive_id))
                page.wait_for_function("() => archiveView !== null")
                page.get_by_role("button", name="Open 2026-11-15", exact=True).click()
                assert page.locator("#day-derived-calculations").inner_text().count("No data") == 3
                assert page.locator("#day-weight").get_attribute("placeholder") == "80.0"
                page.locator("#day-protein").evaluate("""(input) => {
                    input.value = '999'; input.dispatchEvent(new Event('input', {bubbles:true}));
                }""")
                assert not page.evaluate("window.leanplanPending")
                assert store.archive(archive_id) == frozen
                page.get_by_role("button", name="Close", exact=True).click()
                page.get_by_role("link", name="Overview", exact=True).click()

                # An old window must not recreate records after another window clears the journal.
                held = []
                page.route("**/api/entry", lambda route: held.append(route))
                with page.expect_request("**/api/entry"):
                    page.locator("#today-protein").fill("180")
                    page.evaluate("() => { flushAll().catch(() => {}); }")
                page.wait_for_function("() => pumpPromise !== null")
                store.clear_history()
                generation = store.state()["journal_id"]
                assert len(held) == 1
                held.pop().continue_()
                page.wait_for_selector("#sync-status[data-state=error]")
                page.wait_for_function("() => pumpPromise === null")
                page.unroute("**/api/entry")
                assert store.entries() == []
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                assert "reset" in page.locator("#unsaved-error").inner_text()
                assert (
                    "Protein: 180 g"
                    in page.get_by_role("textbox", name="Unsaved changes").input_value()
                )
                page.get_by_role("button", name="Discard these edits", exact=True).click()
                page.wait_for_function(
                    "(generation) => base.journal_id === generation", arg=generation
                )
                assert store.entries() == []
                page.locator("#today-protein").fill("200")
                page.evaluate("() => flushAll()")
                assert store.entries()[0]["protein"] == 200

                # Two windows may merge different fields, but cannot silently replace the same field.
                page.route("**/api/entry", lambda route: held.append(route))
                with page.expect_request("**/api/entry"):
                    page.locator("#today-protein").fill("220")
                    page.evaluate("() => { flushAll().catch(() => {}); }")
                page.wait_for_function("() => pumpPromise !== null")
                store.save_entry({"date": TODAY.isoformat(), "protein": 230})
                held.pop().continue_()
                page.wait_for_selector("#sync-status[data-state=error]")
                page.wait_for_function("() => pumpPromise === null")
                page.unroute("**/api/entry")
                assert store.entries()[0]["protein"] == 230
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                assert "changed in another window" in page.locator("#unsaved-error").inner_text()
                assert (
                    "Protein: 220 g"
                    in page.get_by_role("textbox", name="Unsaved changes").input_value()
                )
                page.get_by_role("button", name="Discard these edits", exact=True).click()
                page.wait_for_function("() => base.entries[0]?.protein === 230")
                page.locator("#today-protein").fill("240")
                page.evaluate("() => flushAll()")
                assert store.entries()[0]["protein"] == 240
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print(
        "UI contracts passed: shared limits, Unicode, setup validation, frozen gaps, reset protection, field conflicts, recovery."
    )


if __name__ == "__main__":
    main()
