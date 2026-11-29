"""设备枚举测试: 跨 host API 去重、WASAPI 优先、虚拟声卡靠前(不依赖真实声卡)。"""
import unittest
from unittest.mock import patch

from app import audio_devices as ad

APIS = [
    {"name": "MME", "devices": [0, 4]},
    {"name": "Windows DirectSound", "devices": []},
    {"name": "Windows WASAPI", "devices": [1, 2, 3]},
]

DEVS = [
    # MME 下的同名设备(名字会被截断, 采样率也低) —— 应被 WASAPI 覆盖
    {"name": "Speakers (Realtek)", "hostapi": 0, "max_output_channels": 2,
     "max_input_channels": 0, "default_samplerate": 44100.0},
    {"name": "Speakers (Realtek)", "hostapi": 2, "max_output_channels": 2,
     "max_input_channels": 0, "default_samplerate": 48000.0},
    {"name": "Voicemeeter Input (VB-Audio Voicemeeter VAIO)", "hostapi": 2,
     "max_output_channels": 2, "max_input_channels": 0, "default_samplerate": 48000.0},
    {"name": "Mic (USB Audio)", "hostapi": 2, "max_output_channels": 0,
     "max_input_channels": 1, "default_samplerate": 48000.0},
    # 只存在于 MME 的旧设备: WASAPI 可用时不参与列表(避免混入截断名/不可共享的端点)
    {"name": "Old Virtual Cable (MME only)", "hostapi": 0, "max_output_channels": 2,
     "max_input_channels": 0, "default_samplerate": 44100.0},
]


class DeviceListTests(unittest.TestCase):
    def setUp(self):
        self._p1 = patch.object(ad.sd, "query_devices", return_value=DEVS)
        self._p2 = patch.object(ad.sd, "query_hostapis", return_value=APIS)
        self._p1.start()
        self._p2.start()

    def tearDown(self):
        self._p1.stop()
        self._p2.stop()

    def test_outputs_are_deduped_and_wasapi_wins(self):
        outputs = ad.list_outputs()
        names = [n for n, _i, _r in outputs]
        self.assertEqual(names.count("Speakers (Realtek)"), 1)
        index = dict((n, i) for n, i, _r in outputs)["Speakers (Realtek)"]
        self.assertEqual(index, 1)  # WASAPI 那个, 不是 MME 的 0

    def test_only_wasapi_devices_are_listed(self):
        names = [n for n, _i, _r in ad.list_outputs()]
        self.assertNotIn("Old Virtual Cable (MME only)", names)
        self.assertEqual(len(names), 2)

    def test_virtual_devices_come_first(self):
        outputs = ad.list_outputs()
        self.assertTrue(outputs[0][0].lower().startswith("voicemeeter"))

    def test_inputs_are_listed(self):
        inputs = ad.list_inputs()
        self.assertEqual([n for n, _i, _r in inputs], ["Mic (USB Audio)"])

    def test_resolve_prefers_wasapi(self):
        self.assertEqual(ad.resolve_output("Speakers (Realtek)"), 1)
        self.assertIsNone(ad.resolve_output("不存在的设备"))

    def test_falls_back_when_no_wasapi(self):
        """没有 WASAPI 的极端环境: 退化为全量枚举, 仍按名称去重。"""
        devices = [d for d in DEVS if d["hostapi"] != 2]
        apis = [{"name": "MME", "devices": [0, 4]}, {"name": "Windows DirectSound", "devices": []}]
        with patch.object(ad.sd, "query_devices", return_value=devices), \
                patch.object(ad.sd, "query_hostapis", return_value=apis):
            names = [n for n, _i, _r in ad.list_outputs()]
        self.assertIn("Old Virtual Cable (MME only)", names)
        self.assertEqual(names.count("Speakers (Realtek)"), 1)


if __name__ == "__main__":
    unittest.main()
