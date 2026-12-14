"""Select an installed development browser without hardcoding one machine's path."""

import os
import re
import shutil
import time
from pathlib import Path


def open_test_workspace(playwright, log, offset, process):
    """Open the running desktop test's own loopback UI without a WebView debug port."""
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        if process.poll() not in (None, 0):
            raise AssertionError(f"Launcher exited with {process.returncode}")
        if log.is_file():
            with log.open("rb") as stream:
                stream.seek(offset)
                messages = stream.read().decode("utf-8", errors="replace")
            workspace = re.search(r"Workspace available at (http://127\.0\.0\.1:[0-9]+/)", messages)
            if workspace and "Desktop window loaded" in messages:
                browser = launch_browser(playwright, headless=True)
                page = browser.new_page(viewport={"width": 1200, "height": 780})
                page.goto(workspace.group(1))
                return browser, page
        time.sleep(0.1)
    raise AssertionError("The isolated desktop did not finish loading its journal")


def launch_browser(playwright, **options):
    override = os.environ.get("LEANPLAN_BROWSER")
    if override:
        path = Path(override)
        if not path.is_file():
            raise FileNotFoundError(f"LEANPLAN_BROWSER does not exist: {path}")
        return playwright.chromium.launch(executable_path=str(path), **options)
    candidates = []
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        root = os.environ.get(variable)
        if root:
            candidates.extend(
                Path(root) / relative
                for relative in (
                    "Microsoft/Edge/Application/msedge.exe",
                    "Google/Chrome/Application/chrome.exe",
                )
            )
    candidates.extend(
        Path(path)
        for name in ("chromium", "chromium-browser", "google-chrome", "microsoft-edge")
        if (path := shutil.which(name))
    )
    for path in candidates:
        if path.is_file():
            return playwright.chromium.launch(executable_path=str(path), **options)
    return playwright.chromium.launch(**options)
