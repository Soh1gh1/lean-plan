"""One reproducible command for architecture, domain, frontend and browser checks."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--desktop", action="store_true", help="Also exercise an isolated Windows desktop window"
    )
    args = parser.parse_args()
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    commands = [
        (
            "Ruff lint",
            [sys.executable, "-m", "ruff", "check", "app.py", "leanplan", "tests", "tools"],
        ),
        (
            "Python formatting",
            [
                sys.executable,
                "-m",
                "ruff",
                "format",
                "--check",
                "app.py",
                "leanplan",
                "tests",
                "tools",
            ],
        ),
        ("Python tests", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]),
    ]
    for script in (
        "check_frontend.py",
        "check_calculations.py",
        "check_manual_calories.py",
        "check_refresh.py",
        "check_async_actions.py",
        "check_recovery.py",
        "check_contracts.py",
        "check_race_conditions.py",
        "check_entry_lifecycle.py",
        "check_editor_state.py",
        "check_charts.py",
        "check_ui.py",
    ):
        commands.append((script, [sys.executable, str(ROOT / "tools" / script)]))
    commands.append(
        ("Layout matrix", [sys.executable, str(ROOT / "tools/check_layout.py"), "--matrix"])
    )
    if args.desktop:
        runtime = ROOT / ".runtime/python.exe"
        executable = os.environ.get("LEANPLAN_DESKTOP_PYTHON") or (
            str(runtime) if runtime.is_file() else sys.executable
        )
        commands.append(("Windows desktop", [executable, str(ROOT / "tools/check_desktop.py")]))
    output = ROOT / "test-results/verification"
    output.mkdir(parents=True, exist_ok=True)
    results = []
    for index, (label, command) in enumerate(commands):
        started = time.monotonic()
        try:
            process = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
        except subprocess.TimeoutExpired as error:
            stdout = error.stdout or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            process = subprocess.CompletedProcess(
                command, 124, stdout, "Check exceeded its 180-second deadline.\n"
            )
        log = output / f"{index:02d}-{label.replace(' ', '-')}.log"
        log.write_text(process.stdout + process.stderr, encoding="utf-8")
        result = {
            "check": label,
            "passed": process.returncode == 0,
            "seconds": round(time.monotonic() - started, 3),
            "log": str(log),
        }
        results.append(result)
        print(f"{label}: {'passed' if result['passed'] else 'FAILED'}", flush=True)
        if not result["passed"]:
            print(process.stdout + process.stderr, flush=True)
    (output / "report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    if not all(result["passed"] for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
