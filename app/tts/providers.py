"""TTS 提供方实现。

统一接口: synthesize(text, speed=None) -> (samples float32 单声道, sample_rate)

- OpenAICompatTTS: POST {endpoint}(默认 /v1/audio/speech), 兼容 OpenAI / 硅基流动 /
  各类中转与本地服务(如 openedai-speech)。支持 wav / pcm / mp3 三种返回。
- SapiTTS: Windows 系统语音(pywin32), 零网络依赖, 用作兜底与"试听"对照。
"""
import io
import json
import os
import tempfile

import numpy as np
import requests

from . import wav_io


class TTSError(RuntimeError):
    """合成失败(网络/配置/解码)。"""


def _decode(content: bytes, content_type: str, fmt: str, pcm_rate: int):
    """按内容嗅探解码 -> (samples, rate)。"""
    ctype = (content_type or "").lower()
    fmt = (fmt or "").lower()
    if content[:4] == b"RIFF" or "wav" in ctype or fmt == "wav":
        if content[:4] != b"RIFF":
            raise TTSError("接口返回的不是 WAV 数据")
        return wav_io.parse_wav(content)
    if fmt == "pcm" or "octet-stream" in ctype:
        return wav_io.decode_pcm16(content), int(pcm_rate or 24000)
    if fmt == "mp3" or "mpeg" in ctype or content[:3] == b"ID3" or content[:2] == b"\xff\xfb":
        try:
            import soundfile as sf  # 可选依赖
        except Exception as e:
            raise TTSError("当前环境不支持 mp3 解码, 请把输出格式改成 wav 或 pcm") from e
        data, rate = sf.read(io.BytesIO(content), dtype="float32", always_2d=False)
        if getattr(data, "ndim", 1) > 1:
            data = data.mean(axis=1)
        return np.ascontiguousarray(data, dtype=np.float32), int(rate)
    raise TTSError(f"无法识别的音频格式(content-type={content_type or '空'}, format={fmt or '空'})")


class OpenAICompatTTS:
    """OpenAI 兼容 /v1/audio/speech。"""

    def __init__(self, entry: dict):
        self.name = entry.get("name", "")
        self.endpoint = (entry.get("endpoint") or "").strip()
        self.api_key = (entry.get("api_key") or "").strip()
        self.model = (entry.get("model") or "").strip()
        self.voice = (entry.get("voice") or "").strip()
        self.audio_format = (entry.get("response_format") or "wav").strip().lower()
        self.pcm_rate = int(entry.get("pcm_rate") or 24000)
        self.speed = float(entry.get("speed") or 1.0)
        self.timeout = int(entry.get("timeout_sec") or 30)
        self.custom_body = (entry.get("custom_body") or "").strip()

    # ---------- 请求体 ----------
    def _body(self, text: str, speed: float) -> dict:
        if self.custom_body:
            try:
                raw = self.custom_body.format(
                    text=json.dumps(text, ensure_ascii=False)[1:-1],
                    model=self.model, voice=self.voice,
                    format=self.audio_format, speed=speed)
                return json.loads(raw)
            except Exception as e:
                raise TTSError(f"自定义请求体不是合法 JSON: {e}") from e
        body = {"model": self.model, "input": text}
        if self.voice:
            body["voice"] = self.voice
        if self.audio_format:
            body["response_format"] = self.audio_format
        if speed and abs(speed - 1.0) > 1e-3:
            body["speed"] = round(float(speed), 2)
        return body

    def synthesize(self, text: str, speed: float = None):
        text = (text or "").strip()
        if not text:
            return np.zeros(0, dtype=np.float32), 24000
        if not self.endpoint:
            raise TTSError("未配置 TTS 接口地址")
        if not self.model:
            raise TTSError("未配置 TTS 模型名")
        spd = float(speed if speed is not None else self.speed)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        try:
            resp = requests.post(self.endpoint, json=self._body(text, spd),
                                 headers=headers, timeout=self.timeout)
        except Exception as e:
            raise TTSError(f"请求失败: {e}") from e
        if not 200 <= resp.status_code < 300:
            body = (resp.text or "").replace("\r", " ").replace("\n", " ")[:200]
            raise TTSError(f"接口返回 HTTP {resp.status_code}: {body}")
        if not resp.content:
            raise TTSError("接口返回空音频")
        return _decode(resp.content, resp.headers.get("content-type", ""),
                       self.audio_format, self.pcm_rate)


class SapiTTS:
    """Windows 系统语音(SAPI.SpVoice), 走临时 WAV 文件, 不依赖网络。"""

    def __init__(self, entry: dict = None):
        entry = entry or {}
        self.voice = (entry.get("voice") or "").strip()
        self.speed = float(entry.get("speed") or 1.0)

    def synthesize(self, text: str, speed: float = None):
        text = (text or "").strip()
        if not text:
            return np.zeros(0, dtype=np.float32), 16000
        try:
            import pythoncom
            import win32com.client
        except Exception as e:
            raise TTSError("系统语音不可用(缺少 pywin32)") from e
        spd = float(speed if speed is not None else self.speed)
        rate = max(-10, min(10, int(round((spd - 1.0) * 10))))
        path = os.path.join(tempfile.gettempdir(), "vrcvoice_tts_sapi.wav")
        pythoncom.CoInitialize()
        try:
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            # 44.1kHz / 16bit / 单声道 = SAFT44kHz16BitMono(35)
            stream.Format.Type = 35
            stream.Open(path, 3)  # SSFMCreateForWrite
            voice.AudioOutputStream = stream
            voice.Rate = rate
            if self.voice:
                try:
                    for v in voice.GetVoices():
                        if self.voice.lower() in (v.GetDescription() or "").lower():
                            voice.Voice = v
                            break
                except Exception:
                    pass
            voice.Speak(text, 0)
            stream.Close()
        except Exception as e:
            raise TTSError(f"系统语音合成失败: {e}") from e
        finally:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
        try:
            with open(path, "rb") as f:
                data = f.read()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        return wav_io.parse_wav(data)


def build_provider(entry: dict):
    """按模型库条目构造 provider。provider=sapi 或 capability=tts+kind=local 的兜底走 SAPI。"""
    provider = (entry.get("provider") or "").strip().lower()
    if provider == "sapi" or (entry.get("kind") == "local" and provider == "windows"):
        return SapiTTS(entry)
    return OpenAICompatTTS(entry)


def probe(entry: dict) -> tuple:
    """探活: 真合成一小段, 返回 (ok, 说明)。供模型编辑框"测试连通"用。"""
    try:
        provider = build_provider(entry)
        samples, rate = provider.synthesize("测试", speed=entry.get("speed") or 1.0)
        if samples.size == 0:
            return False, "接口未返回音频"
        return True, f"合成成功 {wav_io.duration_sec(samples, rate):.1f}s / {rate}Hz"
    except Exception as e:
        return False, str(e).replace("\r", " ").replace("\n", " ")[:160]
