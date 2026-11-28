"""WAV 解析 + 重采样。

为什么不用标准库 wave: 部分云端 TTS(实测硅基流动 CosyVoice2)返回的是**流式占位头**,
RIFF 的 size 字段是 0xFFFFFFxx, wave 模块据此算出的帧数是天文数字(实测 89478 秒),
readframes 会读到 EOF 或抛错。这里手写 chunk 扫描, data 长度一律以实际字节数为准。
"""
import struct

import numpy as np


class WavError(ValueError):
    """WAV 数据不合法。"""


def _fmt_info(fmt: bytes):
    """解析 fmt chunk -> (format_tag, channels, sample_rate, bits)。"""
    if len(fmt) < 16:
        raise WavError("fmt 块不完整")
    tag, channels, rate, _byte_rate, _block_align, bits = struct.unpack("<HHIIHH", fmt[:16])
    if tag == 0xFFFE and len(fmt) >= 26:  # WAVE_FORMAT_EXTENSIBLE: 取子格式
        tag = struct.unpack("<H", fmt[24:26])[0]
    return tag, channels, rate, bits


def _to_mono_float(payload: bytes, tag: int, channels: int, bits: int) -> np.ndarray:
    """把交错的 PCM/float 数据转成 float32 单声道 [-1, 1]。"""
    if channels <= 0:
        raise WavError("声道数不合法")
    if tag == 3:  # IEEE float
        if bits != 32:
            raise WavError(f"不支持的 float 位深: {bits}")
        data = np.frombuffer(payload, dtype="<f4")
    elif bits == 8:
        data = (np.frombuffer(payload, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif bits == 16:
        data = np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0
    elif bits == 24:
        raw = np.frombuffer(payload, dtype=np.uint8)
        usable = (raw.size // 3) * 3
        b = raw[:usable].reshape(-1, 3).astype(np.int32)
        vals = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        vals = np.where(vals & 0x800000, vals - 0x1000000, vals)
        data = vals.astype(np.float32) / 8388608.0
    elif bits == 32:
        data = np.frombuffer(payload, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise WavError(f"不支持的位深: {bits}")
    if channels > 1:
        usable = (data.size // channels) * channels
        data = data[:usable].reshape(-1, channels).mean(axis=1)
    return np.ascontiguousarray(data, dtype=np.float32)


def parse_wav(data: bytes):
    """解析 WAV, 返回 (samples float32 单声道, sample_rate)。

    data chunk 长度不可信时按剩余字节数处理(流式 TTS 常见)。
    """
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise WavError("不是 WAV 数据")
    pos = 12
    fmt = None
    payload = None
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = pos + 8
        if cid == b"fmt ":
            fmt = data[body:body + max(16, min(size, 64))]
        elif cid == b"data":
            # size 为占位值/超出剩余长度时, 用实际剩余字节
            payload = data[body:]
            break
        if size <= 0 or body + size > len(data):
            break  # 后面不可信, 停止扫描
        pos = body + size + (size & 1)
    if fmt is None:
        raise WavError("缺少 fmt 块")
    if payload is None:
        raise WavError("缺少 data 块")
    tag, channels, rate, bits = _fmt_info(fmt)
    samples = _to_mono_float(payload, tag, channels, bits)
    if rate <= 0:
        raise WavError("采样率不合法")
    return samples, rate


def decode_pcm16(payload: bytes, channels: int = 1) -> np.ndarray:
    """裸 PCM16(小端) -> float32 单声道。"""
    data = np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        usable = (data.size // channels) * channels
        data = data[:usable].reshape(-1, channels).mean(axis=1)
    return np.ascontiguousarray(data, dtype=np.float32)


def resample(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """线性插值重采样。语音场景足够, 且不引入额外依赖。"""
    if src_rate <= 0 or dst_rate <= 0 or src_rate == dst_rate or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    n = max(1, int(round(samples.size * dst_rate / float(src_rate))))
    src_idx = np.linspace(0.0, samples.size - 1, n, dtype=np.float32)
    out = np.interp(src_idx, np.arange(samples.size, dtype=np.float32), samples)
    return out.astype(np.float32, copy=False)


def duration_sec(samples: np.ndarray, rate: int) -> float:
    if rate <= 0:
        return 0.0
    return float(samples.size) / float(rate)
