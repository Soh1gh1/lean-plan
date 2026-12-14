"""Resolve only shipped assets beneath the static root, including ES modules."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote


class StaticAssets:
    ROOT_FILES = {"index.html", "app.js", "style.css", "icon.svg"}
    # Windows file associations can label JS as plain text. WebView2 refuses
    # to load an ES module unless the response has a JavaScript MIME type.
    MIME_TYPES = {
        ".html": "text/html",
        ".js": "text/javascript",
        ".css": "text/css",
        ".svg": "image/svg+xml",
    }

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def read(self, path: str):
        relative = unquote(path).lstrip("/") or "index.html"
        if relative not in self.ROOT_FILES and not (
            relative.startswith("js/") and relative.endswith(".js")
        ):
            return None
        file = (self.root / relative).resolve()
        if not file.is_relative_to(self.root) or not file.is_file():
            return None
        mime = self.MIME_TYPES[file.suffix]
        return file.read_bytes(), f"{mime}; charset=utf-8"
