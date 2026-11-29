"""切换输出模式的两个入口: 主线程通知转发、PC 热键 press 模式。"""
import threading
import unittest
from unittest.mock import Mock

from pynput import keyboard

from app.controller import RecognitionController
from app.hotkey import HotkeyListener


class NotifyTests(unittest.TestCase):
    def test_notify_forwards_to_callback(self):
        c = RecognitionController.__new__(RecognitionController)
        c.on_notify = Mock()
        c.notify("已切换到语音输出")
        c.on_notify.assert_called_once_with("已切换到语音输出", "info")

    def test_notify_without_callback_is_safe(self):
        c = RecognitionController.__new__(RecognitionController)
        c.on_notify = None
        c.notify("已切换到文字输出")  # 不应抛异常


class PressHotkeyTests(unittest.TestCase):
    def _listener(self, fired, started):
        return HotkeyListener(
            "f9", "press",
            on_start=lambda: started.append(1),
            on_stop=lambda: started.append(2),
            on_action=lambda: fired.set())

    def test_press_mode_fires_action_without_start_stop(self):
        fired, started = threading.Event(), []
        h = self._listener(fired, started)
        h._on_press(keyboard.KeyCode(vk=0x78))  # F9
        self.assertTrue(fired.wait(1.0), "press 模式未触发 on_action")
        self.assertEqual(started, [], "press 模式不应调用 on_start/on_stop")

    def test_press_mode_debounces(self):
        fired, started = threading.Event(), []
        h = self._listener(fired, started)
        h._on_press(keyboard.KeyCode(vk=0x78))
        self.assertTrue(fired.wait(1.0))
        fired.clear()
        h._on_press(keyboard.KeyCode(vk=0x78))  # 0.3s 内的重复按键被去抖
        self.assertFalse(fired.wait(0.2))

    def test_other_keys_do_not_fire(self):
        fired, started = threading.Event(), []
        h = self._listener(fired, started)
        h._on_press(keyboard.KeyCode(vk=0x79))  # F10
        self.assertFalse(fired.wait(0.2))


if __name__ == "__main__":
    unittest.main()
