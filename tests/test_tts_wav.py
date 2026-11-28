"""WAV 解析回归测试: 重点是流式 TTS 的"假 RIFF 长度"不能把时长算错。"""
import io
import struct
import unittest

import numpy as np

from app.tts import wav_io


def make_wav(samples: np.ndarray, rate: int = 24000, channels: int = 1,
             bits: int = 16, bogus_data_size: bool = False) -> bytes:
    """构造一个最小 WAV; bogus_data_size=True 时把 RIFF/data 长度写成占位值。"""
    data = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    if bits == 16:
        pcm = (data * 32767).astype("<i2").tobytes()
        tag = 1
    elif bits == 32:
        pcm = data.astype("<f4").tobytes()
        tag = 3
    else:
        raise ValueError(bits)
    block_align = channels * bits // 8
    byte_rate = rate * block_align
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, tag, channels, rate,
                                byte_rate, block_align, bits)
    data_size = 0xFFFFFFA6 if bogus_data_size else len(pcm)
    return header + fmt + b"data" + struct.pack("<I", data_size) + pcm


class WavParseTests(unittest.TestCase):
    def test_parses_normal_wav(self):
        samples = np.sin(np.linspace(0, 20, 2400)).astype(np.float32) * 0.5
        parsed, rate = wav_io.parse_wav(make_wav(samples))
        self.assertEqual(rate, 24000)
        self.assertEqual(parsed.size, samples.size)
        self.assertAlmostEqual(float(np.max(np.abs(parsed))), 0.5, places=2)

    def test_streaming_placeholder_size_does_not_break_duration(self):
        """回归: 硅基流动返回的 wav 把 data 长度写成 0xFFFFFFA6, 时长曾是 89478 秒。"""
        samples = np.zeros(4800, dtype=np.float32)
        parsed, rate = wav_io.parse_wav(make_wav(samples, bogus_data_size=True))
        self.assertEqual(parsed.size, samples.size)
        self.assertLess(wav_io.duration_sec(parsed, rate), 1.0)

    def test_stereo_is_downmixed(self):
        stereo = np.array([0.5, -0.5] * 100, dtype=np.float32)
        parsed, _rate = wav_io.parse_wav(make_wav(stereo, channels=2))
        self.assertEqual(parsed.size, 100)
        self.assertLess(float(np.max(np.abs(parsed))), 1e-6)

    def test_float32_wav(self):
        samples = np.array([0.25, -0.25, 0.0, 0.1], dtype=np.float32)
        parsed, _rate = wav_io.parse_wav(make_wav(samples, bits=32))
        np.testing.assert_allclose(parsed, samples, atol=1e-6)

    def test_rejects_non_wav(self):
        with self.assertRaises(wav_io.WavError):
            wav_io.parse_wav(b"not a wav file at all")

    def test_resample_length(self):
        samples = np.zeros(24000, dtype=np.float32)
        out = wav_io.resample(samples, 24000, 48000)
        self.assertEqual(out.size, 48000)
        same = wav_io.resample(samples, 48000, 48000)
        self.assertEqual(same.size, samples.size)


if __name__ == "__main__":
    unittest.main()
