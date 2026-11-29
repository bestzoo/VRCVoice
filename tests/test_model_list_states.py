"""模型卡片测试状态: 重建方式上色, 不能出现重复卡片/残留旧文字。

回归背景: 以前是直接改已显示卡片的 label + 换边框样式, 滚动区透明背景下旧文字擦
不干净, 界面上会出现"两层文字"; 现在改成按最终状态重建卡片。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.controller import RecognitionController  # noqa: E402
from app.gui.main_window import ButtonCard, MainWindow  # noqa: E402
from app.settings import Settings  # noqa: E402


class ModelCardStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _window(self):
        s = Settings(os.path.join(tempfile.mkdtemp(), "config.json")).load()
        s.set("recognition", "backend", "cloud")
        s.ai_models().append({
            "name": "deepseek", "capability": "text", "kind": "cloud",
            "provider": "deepseek", "endpoint": "https://api.deepseek.com/chat/completions",
            "api_key": "k", "model": "deepseek-flash", "timeout_sec": 15,
        })
        return MainWindow(s, RecognitionController(s))

    def _cards(self, w):
        self.app.processEvents()
        return w.ai_models_grp.findChildren(ButtonCard)

    def test_ok_state_green_and_text_appended(self):
        w = self._window()
        w._rebuild_model_list({0: ("ok", "HTTP 200")})
        card = w._model_cards[0]
        self.assertIn("连通", card.contentLabel.text())
        self.assertIn("HTTP 200", card.contentLabel.text())
        self.assertIn("4ade80", card.styleSheet())

    def test_fail_state_red(self):
        w = self._window()
        w._rebuild_model_list({0: ("fail", "Invalid voice")})
        card = w._model_cards[0]
        self.assertIn("有问题", card.contentLabel.text())
        self.assertIn("f87171", card.styleSheet())

    def test_rebuild_does_not_accumulate_cards(self):
        """反复重建(测试中 -> 完成)后, 组里只能有 1 张卡片。"""
        w = self._window()
        w._rebuild_model_list({0: ("testing", "")})
        w._rebuild_model_list({0: ("ok", "HTTP 200")})
        w._rebuild_model_list({0: ("ok", "HTTP 200")})
        self.assertEqual(len(self._cards(w)), 1)

    def test_testing_state_has_no_status_border(self):
        w = self._window()
        w._rebuild_model_list({0: ("testing", "")})
        card = w._model_cards[0]
        self.assertIn("测试中", card.contentLabel.text())
        self.assertNotIn("4ade80", card.styleSheet())
        self.assertNotIn("f87171", card.styleSheet())


if __name__ == "__main__":
    unittest.main()
