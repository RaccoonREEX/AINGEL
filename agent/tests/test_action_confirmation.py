"""No real mouse, keyboard, screenshot or network activity occurs in these tests."""

import pathlib
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from aingel import actions


class ActionConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.look.return_value = {"matches": [{"box_2d": [100, 200, 300, 400]}]}
        self.ask = Mock(return_value=True)
        with patch.object(actions, "Apps"):
            self.runner = actions.Runner(self.client, self.ask, Mock())

    def test_click_always_needs_confirmation(self):
        self.ask.return_value = False
        with patch.object(actions, "screenshot", return_value=(b"synthetic", 1, (100, 100))), \
             patch.object(actions.win, "foreground", return_value=(1, "synthetic")), \
             patch.object(actions.win, "click") as click:
            self.assertEqual(self.runner.do_click_on_screen("abrir"), "No lo presioné.")
            self.ask.assert_called_once()
            click.assert_not_called()

    def test_click_checks_box_and_window_again(self):
        with patch.object(actions, "screenshot", return_value=(b"synthetic", 1, (100, 100))), \
             patch.object(actions.win, "foreground", side_effect=[(1, "a"), (2, "b")]), \
             patch.object(actions.win, "click") as click:
            self.assertIn("cambió", self.runner.do_click_on_screen("abrir"))
            click.assert_not_called()
        self.client.look.return_value = {"matches": [{"box_2d": [0, 0, float("nan"), 20]}]}
        with patch.object(actions, "screenshot", return_value=(b"synthetic", 1, (100, 100))), \
             patch.object(actions.win, "foreground", return_value=(1, "a")), \
             patch.object(actions.win, "click") as click:
            self.assertIn("seguridad", self.runner.do_click_on_screen("abrir"))
            click.assert_not_called()

    def test_confirmed_click_uses_bounded_coordinates(self):
        with patch.object(actions, "screenshot", return_value=(b"synthetic", 1, (100, 100))), \
             patch.object(actions.win, "foreground", return_value=(1, "a")), \
             patch.object(actions.win, "click") as click:
            self.assertIn("presioné", self.runner.do_click_on_screen("abrir"))
            click.assert_called_once_with(30.0, 20.0)

    def test_keyboard_requires_confirmation_and_unchanged_foreground(self):
        self.ask.return_value = False
        with patch.object(actions.win, "foreground", return_value=(1, "a")), \
             patch.object(actions.win, "press") as press, patch.object(actions.win, "type_text") as typing:
            self.assertEqual(self.runner.do_press_keys("enter"), "No presioné ninguna tecla.")
            self.assertEqual(self.runner.do_type_text("synthetic"), "No escribí nada.")
            press.assert_not_called()
            typing.assert_not_called()
        self.ask.return_value = True
        with patch.object(actions.win, "foreground", side_effect=[(1, "a"), (2, "b")]), \
             patch.object(actions.win, "type_text") as typing:
            self.assertIn("cambió", self.runner.do_type_text("synthetic"))
            typing.assert_not_called()


if __name__ == "__main__":
    unittest.main()
