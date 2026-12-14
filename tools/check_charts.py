"""Check chart hit testing and keyboard navigation on a temporary multi-year journal."""

import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

from leanplan.server import create_server
from leanplan.store import Store
from tools.browser_support import launch_browser

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 1, 1)


def check_points(page, kind, expected):
    # Test the rendered marks themselves. Hovering the transparent overlays directly
    # hides bugs where the next day's overlay covers a dot or a zero-height bar.
    selector = ".chart-dot" if kind == "Weight" else ".calorie-bar"
    actual = page.locator(selector).evaluate_all("""marks => marks.map(mark => {
        const {x, y, width, height} = mark.getBoundingClientRect();
        return document.elementFromPoint(x + width / 2, y + height / 2)?.dataset.chartDate;
    })""")
    assert actual == expected, (kind, actual, expected)
    if kind == "Calories":
        assert page.locator("#insight-plot").evaluate("""plot => {
            const left = plot.querySelector('.calorie-bar').getBoundingClientRect().left;
            const labels = plot.querySelectorAll('.chart-label:not([data-chart-tick])');
            return [...labels].every(label => label.getBoundingClientRect().right < left);
        }""")


def check_navigation(page, days, store, kind):
    targets = page.locator(".chart-hit")
    tooltip = page.locator("#chart-tooltip")
    assert targets.count() == len(days)
    targets.first.focus()
    for key, index in (("ArrowRight", 1), ("End", -1), ("ArrowLeft", -2), ("Home", 0)):
        page.keyboard.press(key)
        active = page.locator(".chart-hit:focus")
        assert active.count() == 1 and active.get_attribute("data-chart-date") == days[index]
        assert page.locator('.chart-hit[tabindex="0"]').count() == 1
        assert active.get_attribute("tabindex") == "0"
        assert days[index][:4] in active.get_attribute("aria-label")
        assert tooltip.is_visible() and days[index][:4] in tooltip.inner_text()
    page.keyboard.press("Escape")
    assert tooltip.is_hidden()
    page.keyboard.press("ArrowRight")
    assert tooltip.is_visible()
    patch = {"weight": 80.5} if kind == "Weight" else {"calorie_override": 49000}
    store.save_entry({"date": days[0], **patch})
    page.evaluate("() => refreshDay()")
    assert page.locator(".chart-hit:focus").get_attribute("data-chart-date") == days[1]
    assert tooltip.is_visible()
    page.keyboard.press("Tab")
    assert page.locator(".chart-hit:focus").count() == 0
    assert tooltip.is_hidden()


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        store = Store(Path(folder), lambda: TODAY)
        store.save_settings({"onboarding_done": True})
        days = []
        for offset, calories in (
            (365, 50000),
            (364, 28000),
            (89, 15000),
            (88, 0),
            (6, 50000),
            (1, 1000),
            (0, 0),
        ):
            day = (TODAY - timedelta(days=offset)).isoformat()
            days.append(day)
            store.save_entry({"date": day, "weight": 80, "calorie_override": calories})
        server = create_server(store, ROOT / "static")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = launch_browser(playwright, headless=True)
            page = browser.new_page(viewport={"width": 1200, "height": 780})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/#insights")
            page.get_by_role("button", name="90D", exact=True).click()
            check_points(page, "Weight", days[2:])
            page.get_by_role("button", name="All", exact=True).click()
            for kind in ("Weight", "Calories"):
                page.get_by_role("tab", name=kind, exact=True).click()
                check_points(page, kind, days)
                ticks = page.locator("[data-chart-tick]").all_text_contents()
                assert (ticks[0], ticks[-1]) == ("1 Jan 2025", "1 Jan 2026"), ticks
                check_navigation(page, days, store, kind)
            page.get_by_role("button", name="7D", exact=True).click()
            check_points(page, "Calories", days[-3:])
            assert not errors, errors
            browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print(
        "Chart checks passed for adjacent points, zero calories, date labels and keyboard access."
    )


if __name__ == "__main__":
    main()
