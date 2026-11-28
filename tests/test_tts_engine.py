"""TTS 编排测试: 分句、回退、打断、未配置时的返回值(不碰真实设备/网络)。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from app.settings import Settings
from app.tts.engine import TTSEngine, split_sentences


def _settings(with_model: bool = True) -> Settings:
    tmp = tempfile.mkdtemp()
    s = Settings(str(Path(tmp) / "config.json")).load()
    s.set("tts", "enabled", True)
    if with_model:
        s.ai_models().append({
            "name": "tts-test", "capability": "tts", "kind": "cloud",
            "endpoint": "https://example.test/v1/audio/speech",
            "api_key": "k", "model": "m", "timeout_sec": 5,
            "voice": "v", "response_format": "wav", "speed": 1.0,
        })
        s.set("tts", "use_model", "tts-test")
    s.save()
    return s


class SplitTests(unittest.TestCase):
    def test_splits_on_sentence_endings(self):
        parts = split_sentences("你好。今天天气不错！出去走走?\n好的")
        self.assertEqual(len(parts), 4)
        self.assertTrue(parts[0].startswith("你好"))

    def test_hard_splits_long_text(self):
        parts = split_sentences("啊" * 150, 60)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 60 for p in parts))


class EngineTests(unittest.TestCase):
    def test_speak_without_model_returns_false(self):
        engine = TTSEngine(_settings(with_model=False))
        self.assertFalse(engine.speak("你好"))
        self.assertIsNone(engine.entry())

    def test_speak_plays_each_sentence_and_reports_state(self):
        states = []
        engine = TTSEngine(_settings(), on_state=lambda b, t: states.append(b))
        engine.player = Mock()
        engine.player.play.return_value = True
        fake = Mock()
        fake.synthesize.return_value = (np.zeros(100, dtype=np.float32), 24000)

        with patch("app.tts.engine.build_provider", return_value=fake):
            self.assertTrue(engine.speak("第一句。第二句！"))
            engine._thread.join(5)

        self.assertEqual(engine.player.play.call_count, 2)
        self.assertEqual(states[0], True)
        self.assertEqual(states[-1], False)

    def test_synthesis_failure_falls_back_to_sapi(self):
        engine = TTSEngine(_settings())
        engine.player = Mock()
        engine.player.play.return_value = True
        fake = Mock()
        fake.synthesize.side_effect = RuntimeError("HTTP 500")

        with patch("app.tts.engine.build_provider", return_value=fake), \
                patch("app.tts.engine.SapiTTS") as sapi:
            sapi.return_value.synthesize.return_value = (
                np.zeros(100, dtype=np.float32), 16000)
            self.assertTrue(engine.speak("你好。"))
            engine._thread.join(5)

        sapi.return_value.synthesize.assert_called()
        self.assertEqual(engine.player.play.call_count, 1)

    def test_stop_skips_remaining_sentences(self):
        engine = TTSEngine(_settings())
        engine.player = Mock()

        def play_once(*args, **kwargs):
            engine.stop()  # 第一句播完前就被打断
            return False

        engine.player.play.side_effect = play_once
        fake = Mock()
        fake.synthesize.return_value = (np.zeros(100, dtype=np.float32), 24000)

        with patch("app.tts.engine.build_provider", return_value=fake):
            self.assertTrue(engine.speak("一。二。三。"))
            engine._thread.join(5)

        self.assertEqual(engine.player.play.call_count, 1)


if __name__ == "__main__":
    unittest.main()
