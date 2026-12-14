"""Reproduce ambiguous commits and edits that outlive external state refreshes."""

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
        store.save_settings({"age": 35, "height": 180, "sex": "male", "onboarding_done": True})
        store.save_entry({"date": TODAY.isoformat(), "weight": 80, "protein": 150})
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

                # A focused editor keeps its displayed baseline despite external refreshes.
                protein = page.locator("#today-protein")
                protein.focus()
                store.save_entry({"date": TODAY.isoformat(), "protein": 180})
                page.evaluate("() => refreshDay()")
                assert protein.input_value() == "150"
                protein.fill("170")
                result = page.evaluate(
                    "() => flushAll().then(() => 'saved').catch(error => error.status)"
                )
                assert result == 409, "An unseen external edit was silently overwritten"
                assert store.entries()[0]["protein"] == 180
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                page.get_by_role("button", name="Discard these edits", exact=True).click()
                page.wait_for_function("() => base.entries[0].protein === 180")

                # Successful saves advance a focus session's baseline for later edits.
                page.get_by_role("link", name="Settings", exact=True).click()
                age = page.get_by_label("Age", exact=True)
                for value in (36, 37):
                    age.fill(str(value))
                    page.evaluate("() => flushAll()")
                    assert store.settings()["age"] == value
                store.save_settings({"age": 40})
                page.evaluate("() => refreshDay()")
                assert age.input_value() == "37"
                age.fill("38")
                result = page.evaluate(
                    "() => flushAll().then(() => 'saved').catch(error => error.status)"
                )
                assert result == 409
                assert store.settings()["age"] == 40
                page.get_by_role("button", name="Review unsaved changes", exact=True).click()
                page.get_by_role("button", name="Discard these edits", exact=True).click()
                page.wait_for_function("() => base.settings.age === 40")

                # The first request commits, but its acknowledgement is lost.
                page.get_by_role("link", name="Overview", exact=True).click()
                sent = []

                def lose_first_reply(route):
                    sent.append(route.request.post_data_json["protein"])
                    if len(sent) == 1:
                        response = route.fetch()
                        assert response.ok
                        route.abort("failed")
                    else:
                        route.continue_()

                page.route("**/api/entry", lose_first_reply)
                protein.fill("200")
                page.evaluate("() => flushAll().catch(() => {})")
                assert store.entries()[0]["protein"] == 200
                protein.fill("220")
                page.evaluate("() => flushAll()")
                assert sent == [200, 200, 220], sent
                assert store.entries()[0]["protein"] == 220
                assert not page.evaluate("window.leanplanPending")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print(
        "Race checks passed: focused edit baselines, own acknowledgements, lost commit responses."
    )


if __name__ == "__main__":
    main()
