"""Keep infrastructure from leaking back into domain and use-case modules."""

import ast
import re
import unittest
from pathlib import Path

from leanplan.domain import DEFAULT_SETTINGS, model_contract

ROOT = Path(__file__).resolve().parents[1]


class ArchitectureTests(unittest.TestCase):
    def test_frontend_imports_obey_layer_boundaries_and_have_no_cycles(self):
        root = ROOT / "static/js"
        allowed = {
            "core": {"core"},
            "domain": {"domain", "core"},
            "application": {"application", "domain", "core"},
            "infrastructure": {"infrastructure", "core"},
            "ui": {"ui", "core"},
        }
        graph = {}
        for source in root.rglob("*.js"):
            imports = re.findall(
                r"^import .*? from ['\"]([^'\"]+)['\"]",
                source.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
            graph[source.resolve()] = []
            for imported in imports:
                target = (source.parent / imported).resolve()
                self.assertTrue(target.is_file(), f"Missing module: {source}: {imported}")
                layer = source.relative_to(root).parts[0]
                self.assertIn(target.relative_to(root.resolve()).parts[0], allowed[layer])
                graph[source.resolve()].append(target)

        visited = set()

        def visit(module, path):
            self.assertNotIn(module, path, f"Circular module import: {module}")
            if module not in visited:
                for imported in graph[module]:
                    visit(imported, {*path, module})
                visited.add(module)

        for module in graph:
            visit(module, set())

    def test_domain_has_no_storage_transport_or_ui_imports(self):
        forbidden = {"sqlite3", "http", "urllib", "socket", "pathlib", "threading", "webview"}
        for file in (ROOT / "leanplan/domain").glob("*.py"):
            with self.subTest(file=file.name):
                for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.Import):
                        self.assertFalse(
                            {item.name.split(".")[0] for item in node.names} & forbidden
                        )
                    elif isinstance(node, ast.ImportFrom):
                        module = node.module or ""
                        self.assertNotIn(module.split(".")[0], forbidden)
                        self.assertFalse(
                            any(
                                layer in module.split(".")
                                for layer in ("persistence", "transport", "application")
                            )
                        )

    def test_application_does_not_import_concrete_adapters(self):
        for file in (ROOT / "leanplan/application").glob("*.py"):
            with self.subTest(file=file.name):
                for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.ImportFrom):
                        self.assertFalse(
                            set((node.module or "").split("."))
                            & {"persistence", "transport", "store", "desktop", "sqlite3"}
                        )

    def test_transport_does_not_import_sqlite_or_composition_root(self):
        for file in (ROOT / "leanplan/transport").glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse(
                        set((node.module or "").split(".")) & {"persistence", "store", "sqlite3"}
                    )

    def test_contract_is_detached_and_defaults_cannot_be_mutated(self):
        with self.assertRaises(TypeError):
            DEFAULT_SETTINGS["training_met"] = 9
        contract = model_contract()
        contract["defaults"]["training_met"] = 9
        contract["entry_fields"]["weight"]["minimum"] = -100
        self.assertEqual(model_contract()["defaults"]["training_met"], 2.25)
        self.assertEqual(model_contract()["entry_fields"]["weight"]["minimum"], 20)
