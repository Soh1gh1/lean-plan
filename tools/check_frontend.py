"""Run pure browser-model and queue tests using the Node runtime bundled with Playwright."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from leanplan.domain import (
    ValidationError,
    build_state,
    model_contract,
    validate_entry,
    validate_settings,
)
from leanplan.domain.specification import ENTRY_FIELDS, SETTINGS_FIELDS
from leanplan.domain.text import TRIM_CHARACTERS
from leanplan.domain.validation import validate_archive_name


def main():
    import playwright

    bundled = (
        Path(playwright.__file__).parent / "driver" / ("node.exe" if os.name == "nt" else "node")
    )
    executable = os.environ.get("LEANPLAN_NODE") or (
        str(bundled) if bundled.is_file() else shutil.which("node")
    )
    if not executable:
        raise SystemExit(
            "Install the development dependencies or set LEANPLAN_NODE to a Node 22+ executable."
        )
    today = date(2026, 11, 16)
    settings = validate_settings({"age": 35, "height": 180, "sex": "male"})
    rows = [
        validate_entry(
            {"date": (today - timedelta(days=1)).isoformat(), "weight": 80, "protein": 100}, today
        )
    ]
    base = {
        **build_state(rows, settings, today),
        "baseline": None,
        "archives": [],
        "journal_start": rows[0]["date"],
        "revision": 4,
        "journal_id": "original-journal",
    }
    validation = []
    values = [
        None,
        "",
        " ",
        0,
        0.5,
        20,
        500,
        1000000,
        "1,5",
        ".5",
        "1e3",
        "0x10",
        "1_000",
        "１２",
        "nan",
        "inf",
        "-1",
        True,
        [],
        {},
    ]
    values.extend(character + "35" + character for character in TRIM_CHARACTERS + "\ufeff\u200b")
    for kind, fields in (("settings", SETTINGS_FIELDS), ("entry:2026-11-16", ENTRY_FIELDS)):
        for name, spec in fields.items():
            for value in values:
                case = {"key": kind, "field": name, "value": value}
                try:
                    case.update(valid=True, expected=spec.parse(value))
                except ValidationError:
                    case["valid"] = False
                validation.append(case)
    text_validation = []
    text_values = [
        None,
        12,
        False,
        [],
        {},
        "",
        " ",
        "Alex",
        "🙂" * 60,
        "🙂" * 61,
        "\ud800",
        "\udfff",
        "before\ud800after",
        "\ufeffAlex\ufeff",
    ]
    text_values.extend(character + "Alex" + character for character in TRIM_CHARACTERS)
    for key, field in (("settings", "name"), ("entry:2026-11-16", "note"), ("archive", "name")):
        for value in text_values:
            case = {"key": key, "field": field, "value": value}
            try:
                if key == "settings":
                    expected = validate_settings({field: value})[field]
                elif key == "archive":
                    expected = validate_archive_name(value)
                else:
                    expected = validate_entry({"date": today.isoformat(), field: value}, today)[
                        field
                    ]
                case.update(valid=True, expected=expected)
            except ValidationError:
                case["valid"] = False
            text_validation.append(case)
    with tempfile.TemporaryDirectory() as folder:
        fixture = Path(folder) / "contract.json"
        fixture.write_text(
            json.dumps(
                {
                    "contract": model_contract(),
                    "base": base,
                    "validation": validation,
                    "text_validation": text_validation,
                },
                ensure_ascii=True,
            ),
            encoding="utf-8",
        )
        environment = {**os.environ, "LEANPLAN_TEST_FIXTURE": str(fixture)}
        subprocess.run(
            [
                executable,
                "--test",
                "--test-reporter=spec",
                *map(str, sorted((ROOT / "tests/frontend").glob("*.test.mjs"))),
            ],
            cwd=ROOT,
            env=environment,
            check=True,
        )


if __name__ == "__main__":
    main()
