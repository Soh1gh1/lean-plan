"""Reproduce stale editors, weight provenance and chart edge cases in a disposable journal."""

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
TODAY = date(2026, 11, 16)


def main():
    failures = []
    checks = []

    def check(name, condition, actual):
        checks.append(name)
        if not condition:
            failures.append({"check": name, "actual": actual})

    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder), lambda: TODAY)
        store.save_settings({"age": 35, "height": 180, "sex": "male", "onboarding_done": True})
        before_range = (TODAY - timedelta(days=7)).isoformat()
        previous = (TODAY - timedelta(days=6)).isoformat()
        store.save_entry({"date": before_range, "weight": 84})
        store.save_entry({"date": previous, "weight": 80})
        store.save_entry({"date": TODAY.isoformat(), "weight": 80, "protein": 100})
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

                store.delete_entry(TODAY.isoformat())
                page.evaluate("() => refreshDay()")
                expected_balance = page.evaluate("fmt(state.today_stats.deficit)")
                page.get_by_role("link", name="Daily journal", exact=True).click()
                balance = (
                    page.locator(f'[data-day-cell="{TODAY.isoformat()}"] > span')
                    .nth(3)
                    .inner_text()
                )
                check(
                    "empty today shows the same balance in journal and overview",
                    expected_balance in balance,
                    balance,
                )
                check(
                    "today preview does not create a journal entry or balance sample",
                    len(store.entries()) == 2 and store.state()["summary"]["deficit_days"] == 0,
                    {
                        "entries": len(store.entries()),
                        "balance_days": store.state()["summary"]["deficit_days"],
                    },
                )
                store.save_entry({"date": TODAY.isoformat(), "protein": None})
                page.evaluate("() => refreshDay()")
                balance_after_clear = (
                    page.locator(f'[data-day-cell="{TODAY.isoformat()}"] > span')
                    .nth(3)
                    .inner_text()
                )
                check(
                    "missing and cleared today show identical balance previews",
                    balance_after_clear == balance,
                    {"missing": balance, "cleared": balance_after_clear},
                )
                store.save_entry({"date": TODAY.isoformat(), "weight": 80, "protein": 100})
                page.evaluate("() => refreshDay()")
                page.get_by_role("link", name="Overview", exact=True).click()

                # Changes from another window must update inputs as well as readouts.
                store.save_entry(
                    {
                        "date": TODAY.isoformat(),
                        "protein": 150,
                        "training_minutes": 50,
                        "steps": 5000,
                        "steps_kcal": 100,
                    }
                )
                page.evaluate("() => refreshDay()")
                values = [
                    page.locator(selector).input_value()
                    for selector in (
                        "#today-protein",
                        "#today-training",
                        "#today-steps",
                        "#today-walking",
                    )
                ]
                check("refreshed daily inputs", values == ["150", "50", "5000", "100"], values)

                page.get_by_role("link", name="Settings", exact=True).click()
                store.save_settings({"age": 36, "training_met": 4})
                page.evaluate("() => refreshDay()")
                values = [
                    page.locator(f"[name={name}]").input_value() for name in ("age", "training_met")
                ]
                check("refreshed settings inputs", values == ["36", "4"], values)
                name_input = page.get_by_label("Name", exact=True)
                name_input.fill("Alex")
                name_input.evaluate("(input) => input.setSelectionRange(2, 2)")
                page.evaluate("() => refreshPanels()")
                focus = name_input.evaluate(
                    "(input) => [input === document.activeElement, input.selectionStart, input.value]"
                )
                check("active editor keeps text and cursor", focus == [True, 2, "Alex"], focus)
                page.evaluate("() => flushAll()")

                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.get_by_role("button", name=f"Open {TODAY.isoformat()}", exact=True).click()
                page.locator("#day-weight").fill("")
                caption = page.locator(".carried-weight").inner_text()
                check(
                    "cleared weight shows its source date", caption == "Weight from 10 Nov", caption
                )
                page.locator("#day-weight").fill("81")
                check(
                    "new measurement removes carried caption",
                    page.locator(".carried-weight").inner_text() == "",
                    page.locator(".carried-weight").inner_text(),
                )
                page.evaluate("() => flushAll()")
                page.get_by_role("button", name="Close", exact=True).click()
                # The reverse transition starts from an originally carried weight.
                store.save_entry({"date": TODAY.isoformat(), "weight": None})
                page.evaluate("() => refreshDay()")
                page.get_by_role("button", name=f"Open {TODAY.isoformat()}", exact=True).click()
                page.locator("#day-weight").fill("80")
                caption = page.locator(".carried-weight").inner_text()
                check(
                    "carried caption clears immediately when weight is entered",
                    caption == "",
                    caption,
                )
                page.evaluate("() => flushAll()")
                page.get_by_role("button", name="Close", exact=True).click()

                page.get_by_role("link", name="Overview", exact=True).click()
                page.get_by_role("button", name="7D", exact=True).click()
                chart = page.locator("#weight-plot").evaluate("""(el) => ({
                    points: el.querySelector('.mean-line').getAttribute('points').split(' ').map(p => Number(p.split(',')[1])),
                    grid: [...el.querySelectorAll('.chart-grid')].map(line => Number(line.getAttribute('y1')))
                })""")
                check(
                    "visible weight mean stays inside chart bounds",
                    all(min(chart["grid"]) <= y <= max(chart["grid"]) for y in chart["points"]),
                    chart,
                )
                page.get_by_role("link", name="Insights", exact=True).click()
                page.get_by_role("tab", name="Calories", exact=True).click()
                page.get_by_role("button", name="All", exact=True).click()
                ticks = page.locator("[data-chart-tick]").evaluate_all(
                    "(els) => els.map(el => el.dataset.chartTick)"
                )
                check(
                    "single-day calorie chart uses distinct dates",
                    len(ticks) == len(set(ticks)),
                    ticks,
                )

                # A live refresh must use the frozen source for archived editors.
                archive_id = store.archive_period({"name": "Frozen weight data"})
                page.evaluate("() => refreshDay()")
                page.get_by_role("link", name="Daily journal", exact=True).click()
                page.locator("#journal-period").select_option(str(archive_id))
                page.wait_for_function("() => archiveView !== null")
                page.get_by_role("button", name=f"Open {previous}", exact=True).click()
                store.save_entry({"date": TODAY.isoformat(), "protein": 170})
                page.evaluate("() => refreshDay()")
                archived = page.locator("#day-weight")
                check(
                    "refresh preserves frozen archive values",
                    archived.input_value() == "80" and archived.is_disabled(),
                    {"value": archived.input_value(), "disabled": archived.is_disabled()},
                )

                page.get_by_role("button", name="Close", exact=True).click()
                store.save_settings({"onboarding_done": False})
                page.goto(f"http://127.0.0.1:{server.server_port}/?setup-check#settings")
                page.get_by_role("heading", name="Your profile", exact=True).wait_for()
                duplicates = page.evaluate("""() => {
                    const ids = [...document.querySelectorAll('[id]')].map(el => el.id);
                    return ids.filter((id, index) => ids.indexOf(id) !== index);
                }""")
                check("setup over settings uses unique field IDs", not duplicates, duplicates)
                label = page.locator("[role=dialog] label").filter(
                    has=page.locator("input[name=name]")
                )
                target_in_modal = label.evaluate(
                    '(label) => !!label.control.closest("#modal-root")'
                )
                check("setup label targets its own input", target_in_modal, target_in_modal)
                page.locator("[role=dialog] input[name=age]").focus()
                label.locator(":scope > span").click()
                focused = page.evaluate(
                    '() => !!document.activeElement.closest("#modal-root") && document.activeElement.name === "name"'
                )
                check("clicking setup label keeps focus inside setup", focused, focused)
                page.get_by_role("button", name="Skip for now", exact=True).click()
                page.evaluate("() => flushAll()")
                check("no browser errors", not errors, errors)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()

    print(
        json.dumps(
            {"result": "failed" if failures else "passed", "checks": checks, "failures": failures}
        )
    )
    assert not failures, f"{len(failures)} regressions reproduced"


if __name__ == "__main__":
    main()
