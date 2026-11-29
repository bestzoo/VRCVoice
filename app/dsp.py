"""轻量 DSP 工具(不依赖 scipy): 线性插值重采样。

录音链路(设备原生采样率 -> ASR 需要的 16kHz)和 TTS 播放链路(TTS 采样率 -> 设备
原生采样率)共用。语音场景线性插值足够, 也避免引入额外依赖。
"""
import numpy as np


def resample(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """线性插值重采样。采样率相同或空数组时原样返回(不复制)。"""
    if src_rate <= 0 or dst_rate <= 0 or src_rate == dst_rate or samples.size == 0:
        return np.asarray(samples, dtype=np.float32)
    arr = np.asarray(samples, dtype=np.float32)
    n = max(1, int(round(arr.size * dst_rate / float(src_rate))))
    src_idx = np.linspace(0.0, arr.size - 1, n, dtype=np.float32)
    out = np.interp(src_idx, np.arange(arr.size, dtype=np.float32), arr)
    return out.astype(np.float32, copy=False)
