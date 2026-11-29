"""SteamVR 绑定静态检查: 动作清单与各手柄默认绑定必须同时提供"说话"和"切换输出"。

默认约定: 左手摇杆/触摸板按下 = 按住说话; 右手摇杆/触摸板按下 = 切换文字/语音输出。
"""
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "resources")

HOLD = "/actions/default/in/HoldToTalk"
TOGGLE = "/actions/default/in/ToggleOutput"

CONTROLLER_BINDINGS = (
    "bindings_default.json",   # knuckles
    "bindings_oculus.json",    # oculus touch / quest
    "bindings_pico.json",      # pico
    "bindings_vive.json",      # vive wand
    "bindings_wmr.json",       # WMR
)


def _load(name):
    with open(os.path.join(RES, name), encoding="utf-8") as f:
        return json.load(f)


class ManifestTests(unittest.TestCase):
    def test_manifest_declares_both_digital_actions(self):
        manifest = _load("action_manifest.json")
        actions = {a["name"]: a for a in manifest["actions"]}
        self.assertIn(HOLD, actions)
        self.assertIn(TOGGLE, actions)
        self.assertEqual(actions[HOLD]["type"], "boolean")
        self.assertEqual(actions[TOGGLE]["type"], "boolean")
        self.assertEqual(actions[TOGGLE]["requirement"], "optional")

    def test_manifest_binding_urls_exist(self):
        manifest = _load("action_manifest.json")
        for item in manifest["default_bindings"]:
            path = os.path.join(RES, item["binding_url"])
            self.assertTrue(os.path.isfile(path), item["binding_url"])


class BindingTests(unittest.TestCase):
    def test_left_hand_talks_right_hand_toggles(self):
        for name in CONTROLLER_BINDINGS:
            data = _load(name)
            sources = data["bindings"]["/actions/default"]["sources"]
            with self.subTest(binding=name):
                left = [s for s in sources
                        if s["path"].startswith("/user/hand/left")
                        and s.get("inputs", {}).get("click", {}).get("output") == HOLD]
                right = [s for s in sources
                         if s["path"].startswith("/user/hand/right")
                         and s.get("inputs", {}).get("click", {}).get("output") == TOGGLE]
                self.assertTrue(left, f"{name}: 左手缺少 HoldToTalk")
                self.assertTrue(right, f"{name}: 右手缺少 ToggleOutput")

    def test_binding_controller_type_matches_manifest(self):
        manifest = _load("action_manifest.json")
        declared = {}
        for item in manifest["default_bindings"]:
            declared.setdefault(item["binding_url"], set()).add(item["controller_type"])
        for name in CONTROLLER_BINDINGS:
            data = _load(name)
            self.assertIn(data["controller_type"], declared.get(name, set()), name)


if __name__ == "__main__":
    unittest.main()
