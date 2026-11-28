"""TTS (语音合成): 把最终文本合成音频并播放。

模块划分:
  wav_io    WAV 解析(兼容流式占位头) / 重采样
  providers OpenAI 兼容 /v1/audio/speech + Windows SAPI 兜底
  player    sounddevice 播放(主输出 + 监听, 可打断)
  engine    分句 -> 合成 -> 播放 的编排
"""
from .engine import TTSEngine

__all__ = ["TTSEngine"]
