"""录音模块: 基于 sounddevice, 支持指定麦克风设备。

采样率策略: ASR 要 16kHz, 但 WASAPI 共享模式下设备通常只接受自己的原生采样率
(48kHz), 直接开 16k 会 PaErrorCode -9997。所以启动时先探测 16k 是否可用,
不可用就按设备原生采样率采集, 再在软件里重采样到 16k。
"""
import threading
import numpy as np
import sounddevice as sd

from .dsp import resample
from .log import log


class Recorder:
    # 虚拟/非物理设备特征词(默认选择时要避开, 尤其 Pico 串流麦克风)
    VIRTUAL_MARKERS = ("pico", "steam", "droidcam", "virtual", "虚拟",
                       "wave", "netease", "网易", "nvidia", "loopback", "mix",
                       "sound mapper", "mapper", "主声音", "primary", "混音")

    def __init__(self, sample_rate: int = 16000, device: str = ""):
        self.sample_rate = int(sample_rate or 16000)  # 目标采样率(ASR 需要 16k)
        self.capture_rate = self.sample_rate          # 实际采集采样率(可能被设备抬高)
        self.device = device          # 设备名(空 = 默认设备)
        self._recording = False
        self._chunks = []
        self._lock = threading.Lock()
        self._stream = None

    @staticmethod
    def is_virtual(name: str) -> bool:
        n = (name or "").lower()
        return any(m in n for m in Recorder.VIRTUAL_MARKERS)

    @staticmethod
    def suggest_default_mic() -> str:
        """智能默认麦克风: 系统默认若是虚拟设备(如 Pico 串流麦克风)则选第一个物理输入设备。"""
        try:
            devs = sd.query_devices()
            inputs = [d for d in devs if d["max_input_channels"] > 0]
            if not inputs:
                return ""
            default_idx = sd.default.device[0]
            if default_idx is not None and default_idx >= 0 and default_idx < len(devs):
                name = devs[default_idx]["name"]
                if not Recorder.is_virtual(name):
                    return name
            for d in inputs:
                if not Recorder.is_virtual(d["name"]):
                    return d["name"]
            return inputs[0]["name"]
        except Exception:
            return ""

    @staticmethod
    def list_devices() -> list:
        """返回可用输入设备 [(名称, 是否默认), ...]。

        走 audio_devices: 同名设备跨 host API 去重, 优先 WASAPI(名字完整、无 MME 31 字符截断),
        虚拟声卡排前面。"""
        from .audio_devices import default_input_name, list_inputs
        try:
            default = default_input_name()
            return [(name, name == default) for name, _idx, _rate in list_inputs()]
        except Exception as e:
            print(f"[recorder] 枚举设备失败: {e}")
            return []

    @staticmethod
    def resolve_device(name: str):
        """按名称找设备索引(同名优先 WASAPI); 找不到回默认(None)。"""
        from .audio_devices import resolve_input
        if not name:
            return None
        try:
            return resolve_input(name)
        except Exception:
            return None

    def _pick_capture_rate(self, idx) -> int:
        """挑一个设备真正支持的输入采样率。

        WASAPI 共享模式基本只接受设备原生采样率(多為 48k), 16k 会报 -9997;
        MME 则会自己重采样。这里先试 16k(免重采样、延迟最低), 不行就用设备默认值。
        """
        try:
            sd.check_input_settings(device=idx, channels=1, dtype="float32",
                                    samplerate=self.sample_rate)
            return self.sample_rate
        except Exception as e:
            log(f"[recorder] 设备不接受 {self.sample_rate}Hz({e}), 改用设备默认采样率")
        try:
            info = sd.query_devices(idx, "input") if idx is not None \
                else sd.query_devices(kind="input")
            rate = int(info.get("default_samplerate") or 48000)
            if rate > 0:
                return rate
        except Exception as e:
            log(f"[recorder] 读取设备默认采样率失败: {e}")
        return 48000

    def start(self):
        if self._recording:
            return
        self._recording = True
        self._chunks = []
        idx = self.resolve_device(self.device)
        self.capture_rate = self._pick_capture_rate(idx)
        try:
            self._stream = sd.InputStream(
                samplerate=self.capture_rate,
                channels=1,
                dtype="float32",
                device=idx,
                callback=self._callback,
            )
            self._stream.start()
        except Exception as e:
            print(f"[recorder] 打开麦克风失败({self.device}): {e}")
            self._recording = False
            raise
        if self.capture_rate != self.sample_rate:
            log(f"[recorder] 采集 {self.capture_rate}Hz -> 识别 {self.sample_rate}Hz(软件重采样)")

    def _callback(self, indata, frames, time_info, status):
        if self._recording:
            with self._lock:
                self._chunks.append(indata[:, 0].copy())

    def stop(self):
        if not self._recording:
            return b""
        self._recording = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        data = self._collect()
        with self._lock:
            self._chunks = []
        return data

    def _collect(self):
        """拼接已录音频并统一到目标采样率(ASR 用 16k)。"""
        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32)
            raw = np.concatenate(self._chunks)
        if self.capture_rate == self.sample_rate:
            return raw
        return resample(raw, self.capture_rate, self.sample_rate)

    @property
    def is_recording(self) -> bool:
        return self._recording

    def get_partial(self):
        """当前已录到的音频(用于实时 ASR 喂数据), 已重采样到目标采样率。"""
        return self._collect()
