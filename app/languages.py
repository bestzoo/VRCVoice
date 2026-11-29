"""云端识别的语言提示（ISO 码）。

这个值会原样发给 OpenAI 兼容的 `/v1/audio/transcriptions` 的 `language` 字段。
实测（硅基流动 Qwen3-ASR）：
- 留空 -> 由模型自动判断，最稳
- "ja" / "ko" / "fr" -> 正常
- "日语" -> 服务端直接 400，整句识别失败

所以这里只提供 ISO 码，并在 UI 侧做校验，别让用户把中文名填进去。
"""
import re

# (code, 中文名, English name)
LANGUAGES = [
    ("zh", "中文", "Chinese"),
    ("en", "英语", "English"),
    ("ja", "日语", "Japanese"),
    ("ko", "韩语", "Korean"),
    ("yue", "粤语", "Cantonese"),
    ("fr", "法语", "French"),
    ("de", "德语", "German"),
    ("es", "西班牙语", "Spanish"),
    ("ru", "俄语", "Russian"),
    ("pt", "葡萄牙语", "Portuguese"),
    ("it", "意大利语", "Italian"),
    ("ar", "阿拉伯语", "Arabic"),
    ("th", "泰语", "Thai"),
    ("vi", "越南语", "Vietnamese"),
]

# 宽松放行 ISO 639-1/639-2 与地区后缀: ja / eng / fr-CA / zh_CN
_CODE_RE = re.compile(r"^[A-Za-z]{2,3}([_-][A-Za-z]{2,4})?$")


def normalize_hint(value: str):
    """校验并归一化语言提示。

    返回 (ok, stored, error)：空值合法（= 自动），非 ISO 码拒绝。
    """
    v = (value or "").strip()
    if not v:
        return True, "", ""
    if not _CODE_RE.match(v):
        return False, v, "语言提示请填 ISO 码（如 ja / ko / fr），留空=自动"
    return True, v, ""


def display_name(code: str, lang: str = "zh-CN") -> str:
    """ISO 码 -> 可读名（未知代码原样返回）。"""
    for c, zh, en in LANGUAGES:
        if c == code:
            return zh if (lang or "").startswith("zh") else en
    return code
