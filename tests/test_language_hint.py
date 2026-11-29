"""语言提示校验与"本地地址"判定(纯逻辑, 不需要声卡/网络)。"""
import unittest

from app.gui.main_window import _is_local_endpoint
from app.languages import LANGUAGES, display_name, normalize_hint


class NormalizeHintTests(unittest.TestCase):
    def test_empty_means_auto(self):
        self.assertEqual(normalize_hint(""), (True, "", ""))
        self.assertEqual(normalize_hint("   "), (True, "", ""))

    def test_accepts_iso_codes(self):
        for value in ("ja", "ko", "fr", "eng", "fr-CA", "zh_CN", " yue "):
            ok, stored, err = normalize_hint(value)
            self.assertTrue(ok, value)
            self.assertEqual(stored, value.strip())
            self.assertEqual(err, "")

    def test_rejects_chinese_names(self):
        """实测: language="日语" 会让云端接口直接 400。"""
        for value in ("日语", "日 语", "ja jp", "日本语", "zh-CN-extra"):
            ok, _stored, err = normalize_hint(value)
            self.assertFalse(ok, value)
            self.assertIn("ISO", err)


class LanguageTableTests(unittest.TestCase):
    def test_codes_are_unique(self):
        codes = [c for c, _zh, _en in LANGUAGES]
        self.assertEqual(len(codes), len(set(codes)))

    def test_display_name(self):
        self.assertEqual(display_name("ja"), "日语")
        self.assertEqual(display_name("ja", "en-US"), "Japanese")
        self.assertEqual(display_name("xx"), "xx")


class LocalEndpointTests(unittest.TestCase):
    def test_local_addresses(self):
        for url in ("http://127.0.0.1:8080/v1/audio/transcriptions",
                    "http://localhost:9000/tts",
                    "http://192.168.1.20:8000",
                    "http://10.1.2.3:8000",
                    "http://172.16.0.9:8000",
                    "https://[::1]:8000"):
            self.assertTrue(_is_local_endpoint(url), url)

    def test_remote_addresses(self):
        for url in ("https://api.siliconflow.cn/v1/audio/transcriptions",
                    "https://api.deepseek.com/chat/completions",
                    "http://172.32.0.1:8000",
                    ""):
            self.assertFalse(_is_local_endpoint(url), url)


if __name__ == "__main__":
    unittest.main()
