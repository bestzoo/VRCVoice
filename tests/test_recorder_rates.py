"""录音采样率协商测试: WASAPI 设备只接受 48k 时, 必须回退并在软件里重采样到 16k。"""
import unittest
from unittest.mock import patch

import numpy as np

from app import recorder as rec_mod
from app.recorder import Recorder


class CaptureRateTests(unittest.TestCase):
    def test_uses_16k_when_device_supports_it(self):
        r = Recorder(16000)
        with patch.object(rec_mod.sd, "check_input_settings") as check:
            self.assertEqual(r._pick_capture_rate(3), 16000)
            check.assert_called_once()
            self.assertEqual(check.call_args.kwargs["samplerate"], 16000)

    def test_falls_back_to_device_default_rate(self):
        """回归: WASAPI 共享模式下 16k 会报 PaErrorCode -9997。"""
        r = Recorder(16000)
        with patch.object(rec_mod.sd, "check_input_settings",
                          side_effect=RuntimeError("Invalid sample rate [PaErrorCode -9997]")), \
                patch.object(rec_mod.sd, "query_devices",
                             return_value={"default_samplerate": 48000.0}):
            self.assertEqual(r._pick_capture_rate(None), 48000)

    def test_survives_device_query_failure(self):
        r = Recorder(16000)
        with patch.object(rec_mod.sd, "check_input_settings", side_effect=RuntimeError("x")), \
                patch.object(rec_mod.sd, "query_devices", side_effect=RuntimeError("no device")):
            self.assertEqual(r._pick_capture_rate(None), 48000)


class ResampleTests(unittest.TestCase):
    def test_partial_is_resampled_to_target_rate(self):
        r = Recorder(16000)
        r.capture_rate = 48000
        r._chunks = [np.zeros(4800, dtype=np.float32), np.zeros(4800, dtype=np.float32)]
        self.assertEqual(r.get_partial().size, 3200)  # 9600 * 16/48

    def test_no_resample_when_rates_match(self):
        r = Recorder(16000)
        r.capture_rate = 16000
        r._chunks = [np.ones(1600, dtype=np.float32)]
        data = r.get_partial()
        self.assertEqual(data.size, 1600)
        self.assertAlmostEqual(float(data[0]), 1.0, places=5)

    def test_stop_returns_resampled_audio_and_clears_buffer(self):
        r = Recorder(16000)
        r.capture_rate = 48000
        r._recording = True
        r._stream = None
        r._chunks = [np.zeros(4800, dtype=np.float32)]
        out = r.stop()
        self.assertEqual(out.size, 1600)
        self.assertEqual(r._chunks, [])

    def test_empty_partial_is_empty(self):
        r = Recorder(16000)
        r.capture_rate = 48000
        self.assertEqual(r.get_partial().size, 0)


if __name__ == "__main__":
    unittest.main()
