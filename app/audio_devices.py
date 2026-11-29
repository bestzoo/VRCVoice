"""音频设备枚举与解析。

PortAudio 会把同一块声卡在 MME / Windows DirectSound / WASAPI / WDM-KS 四个 host API 下
各列一遍 —— 实测本机 61 个"输出设备"其实只有 14 个真实设备。直接塞进下拉框又长又重复，
而且 MME 的设备名还有 31 字符截断。这里统一处理：

- 按名称去重，同名设备优先保留 **WASAPI**（应用实际使用的会话接口，名字完整，
  也是 VoiceMeeter / VB-CABLE 的正常通道）
- 虚拟声卡（VoiceMeeter / VB-CABLE）排在最前，方便挑 TTS 输出
- 按名称解析设备索引，同样优先 WASAPI
"""
import sounddevice as sd

PREFERRED_API = "Windows WASAPI"
VIRTUAL_HINTS = ("voicemeeter", "vb-audio", "cable", "virtual", "虚拟", "steam streaming")


def _is_virtual(name: str) -> bool:
    low = (name or "").lower()
    return any(h in low for h in VIRTUAL_HINTS)


def _api_names():
    try:
        apis = sd.query_hostapis()
    except Exception:
        return {}
    return {i: a.get("name", "") for i, a in enumerate(apis)}


def _channels_key(kind: str) -> str:
    return "max_output_channels" if kind == "output" else "max_input_channels"


def _dedupe(kind: str, preferred_api: str = PREFERRED_API):
    """返回去重后的设备条目(保留 PortAudio 顺序, 虚拟声卡提前)。

    有 WASAPI 时只用 WASAPI: MME/DirectSound 是截断的旧副本, WDM-KS 是内核直通端点
    (会出现 "Output (Voicemeeter Point N)" 这类别名), 混在一起正是列表又长又乱的原因。
    没有 WASAPI 的极端环境才退化为全量枚举 + 按名称去重。

    每项: {"name", "index", "api", "channels", "rate"}
    """
    key = _channels_key(kind)
    try:
        devices = sd.query_devices()
    except Exception:
        return []
    api_name = _api_names()
    entries = []
    for idx, d in enumerate(devices):
        try:
            channels = int(d.get(key, 0) or 0)
        except Exception:
            channels = 0
        if channels <= 0:
            continue
        name = (d.get("name") or "").strip()
        if not name:
            continue
        entries.append({
            "name": name,
            "index": idx,
            "api": api_name.get(int(d.get("hostapi", -1)), ""),
            "channels": channels,
            "rate": int(d.get("default_samplerate") or 48000),
        })

    preferred = [e for e in entries if e["api"] == preferred_api]
    pool = preferred if preferred else entries

    best, order = {}, []
    for e in pool:
        prev = best.get(e["name"])
        if prev is None:
            best[e["name"]] = e
            order.append(e["name"])
            continue
        e_score = (e["channels"], e["rate"])
        p_score = (prev["channels"], prev["rate"])
        if e_score > p_score:
            best[e["name"]] = e
    items = [best[n] for n in order]
    head = [i for i in items if _is_virtual(i["name"])]
    tail = [i for i in items if not _is_virtual(i["name"])]
    return head + tail


def list_outputs(preferred_api: str = PREFERRED_API):
    """[(设备名, 索引, 默认采样率)] —— 已去重, 虚拟声卡在前。"""
    return [(d["name"], d["index"], d["rate"]) for d in _dedupe("output", preferred_api)]


def list_inputs(preferred_api: str = PREFERRED_API):
    """[(设备名, 索引, 默认采样率)] —— 已去重, 虚拟声卡在前。"""
    return [(d["name"], d["index"], d["rate"]) for d in _dedupe("input", preferred_api)]


def _resolve(name: str, kind: str, preferred_api: str = PREFERRED_API):
    """按名称找设备索引; 同名优先 WASAPI, 找不到返回 None。"""
    if not name:
        return None
    key = _channels_key(kind)
    try:
        devices = sd.query_devices()
    except Exception:
        return None
    api_name = _api_names()
    matches = []
    for idx, d in enumerate(devices):
        try:
            if int(d.get(key, 0) or 0) <= 0:
                continue
        except Exception:
            continue
        if (d.get("name") or "").strip() != name:
            continue
        is_preferred = api_name.get(int(d.get("hostapi", -1)), "") == preferred_api
        matches.append((not is_preferred, idx))
    if not matches:
        # 兼容旧配置里保存的 MME 截断名(31 字符): 用前缀匹配兜一次
        for idx, d in enumerate(devices):
            try:
                if int(d.get(key, 0) or 0) <= 0:
                    continue
            except Exception:
                continue
            full = (d.get("name") or "").strip()
            if not full:
                continue
            if full.startswith(name) or name.startswith(full):
                is_preferred = api_name.get(int(d.get("hostapi", -1)), "") == preferred_api
                matches.append((not is_preferred, idx))
    if not matches:
        return None
    matches.sort()
    return matches[0][1]


def resolve_output(name: str):
    return _resolve(name, "output")


def resolve_input(name: str):
    return _resolve(name, "input")


def default_output_name() -> str:
    try:
        idx = sd.default.device[1]
        if idx is not None and idx >= 0:
            return sd.query_devices(idx).get("name", "")
    except Exception:
        pass
    return ""


def default_input_name() -> str:
    try:
        idx = sd.default.device[0]
        if idx is not None and idx >= 0:
            return sd.query_devices(idx).get("name", "")
    except Exception:
        pass
    return ""
