"""输出分流测试: tts.enabled 时最终文本进 TTS, 不再发 OSC; TTS 未就绪要回退文字。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.output import OutputManager
from app.settings import Settings


def _settings(tmp: str, enabled: bool) -> Settings:
    s = Settings(str(Path(tmp) / "config.json")).load()
    s.set("output", "mode", "osc")
    s.set("tts", "enabled", enabled)
    return s


class OutputRoutingTests(unittest.TestCase):
    def _manager(self, enabled: bool):
        tmp = tempfile.mkdtemp()
        settings = _settings(tmp, enabled)
        out = OutputManager(settings)
        out.osc.send_text = Mock()
        out.osc.typing = Mock()
        return out

    def test_send_routes_to_tts_when_enabled(self):
        out = self._manager(True)
        fake = Mock()
        fake.speak.return_value = True
        out.tts = fake

        out.send("你好世界")

        fake.speak.assert_called_once_with("你好世界")
        out.osc.send_text.assert_not_called()

    def test_send_final_routes_to_tts_when_enabled(self):
        out = self._manager(True)
        fake = Mock()
        fake.speak.return_value = True
        out.tts = fake

        out.send_final("润色后的文本")

        fake.speak.assert_called_once_with("润色后的文本")
        out.osc.send_text.assert_not_called()

    def test_falls_back_to_osc_when_tts_not_ready(self):
        out = self._manager(True)
        fake = Mock()
        fake.speak.return_value = False  # 例如没选模型
        out.tts = fake

        out.send("你好世界")

        fake.speak.assert_called_once()
        out.osc.send_text.assert_called_once()

    def test_tts_disabled_keeps_text_output(self):
        out = self._manager(False)
        fake = Mock()
        out.tts = fake

        out.send("你好世界")

        fake.speak.assert_not_called()
        out.osc.send_text.assert_called_once()

    def test_no_typing_indicator_in_voice_mode(self):
        out = self._manager(True)
        out.tts = Mock()
        out.on_recording_started()
        out.osc.typing.assert_not_called()


if __name__ == "__main__":
    unittest.main()
