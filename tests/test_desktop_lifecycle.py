"""Exercise the desktop event handlers without starting a GUI or opening a journal."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import app
from leanplan.desktop import install_autosave_close_guard


class Event:
    def __iadd__(self, handler):
        return handler


class DesktopStartupTests(unittest.TestCase):
    def test_window_is_shown_if_native_recovery_is_unavailable(self):
        window = Mock()
        with (
            patch("app.force_dark_window", autospec=True),
            patch("app.install_renderer_recovery", autospec=True, side_effect=RuntimeError),
            patch("app.install_fixed_window_geometry", autospec=True) as geometry,
            self.assertLogs(level="ERROR"),
        ):
            app.show_desktop_window(window)
        geometry.assert_called_once_with(window)
        window.show.assert_called_once_with()


class DesktopCloseTests(unittest.TestCase):
    def setUp(self):
        self.window = SimpleNamespace(
            events=SimpleNamespace(closing=Event(), before_load=Event()),
            evaluate_js=Mock(),
            destroy=Mock(),
            create_confirmation_dialog=Mock(return_value=False),
        )
        install_autosave_close_guard(self.window)

    def attempt_close(self):
        # Run the worker deterministically after the UI event has returned.
        with patch("leanplan.desktop.threading.Thread") as thread:
            self.assertIs(self.window.events.closing(), False)
            self.assertIs(self.window.events.closing(), False)
            thread.assert_called_once()
            thread.return_value.start.assert_called_once()
            worker = thread.call_args.kwargs
        worker["target"](*worker.get("args", ()))

    def test_failed_flush_keeps_window_open_and_allows_retry(self):
        results = iter([False, True])

        def evaluate(script, callback=None):
            if callback is None:
                return True
            callback({"ok": next(results)})

        self.window.evaluate_js.side_effect = evaluate
        self.attempt_close()
        self.window.destroy.assert_not_called()
        self.window.create_confirmation_dialog.assert_not_called()
        self.attempt_close()
        self.window.destroy.assert_called_once()
        self.assertIsNone(self.window.events.closing())

    def test_bridge_failure_after_detecting_edits_requires_explicit_confirmation(self):
        self.window.evaluate_js.side_effect = [True, RuntimeError("bridge error"), None]
        self.window.create_confirmation_dialog.side_effect = [False, True]
        with self.assertLogs(level="ERROR"):
            self.attempt_close()
            self.window.destroy.assert_not_called()
            self.window.create_confirmation_dialog.assert_called_once()
            self.attempt_close()
        self.window.destroy.assert_called_once()
        self.assertEqual(self.window.create_confirmation_dialog.call_count, 2)

    def test_reloaded_page_cannot_be_closed_by_an_old_callback(self):
        def evaluate(script, callback=None):
            if callback is None:
                return True
            self.window.events.before_load()
            callback({"ok": True})

        self.window.evaluate_js.side_effect = evaluate
        self.attempt_close()
        self.window.destroy.assert_not_called()
        self.window.evaluate_js.side_effect = None
        self.window.evaluate_js.return_value = False
        self.attempt_close()
        self.window.destroy.assert_called_once()

    def test_missing_callback_can_be_retried_after_timeout(self):
        self.window.evaluate_js.side_effect = [True, None, False]
        with patch("leanplan.desktop.threading.Event") as event, self.assertLogs(level="ERROR"):
            event.return_value.wait.return_value = False
            self.attempt_close()
        self.window.create_confirmation_dialog.assert_called_once()
        late_callback = self.window.evaluate_js.call_args.kwargs["callback"]
        late_callback({"ok": True})
        self.window.destroy.assert_not_called()
        self.attempt_close()
        self.window.destroy.assert_called_once()

    def test_broken_renderer_can_close_without_inspecting_javascript(self):
        self.window._renderer_failed = True
        self.assertIsNone(self.window.events.closing())
        self.window.evaluate_js.assert_not_called()
