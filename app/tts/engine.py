"""TTS 编排: 最终文本 -> 分句 -> 合成 -> 播放。

设计约束:
- 全部在后台线程做(HTTP + 播放都阻塞), 绝不占用 GUI / 触发线程。
- 一轮 = 一个线程; 新触发调用 stop() 让上一轮尽快退出(播放会被 abort)。
- 合成失败按设置回退系统语音(SAPI), 再失败只报错, 绝不把错误文本念出来。
"""
import re
import threading

from ..log import log
from .player import AudioPlayer, PlayerError
from .providers import SapiTTS, TTSError, build_provider

_DELIM = "。！？!?；;\n"
_DELIM_RE = re.compile(r"(?<=[。！？!?；;\n])")


def split_sentences(text: str, max_chars: int = 60):
    """按句末标点切句; 单句过长再硬切(尽量在逗号处断)。返回非空块列表。"""
    text = (text or "").strip()
    if not text:
        return []
    parts = [p.strip() for p in _DELIM_RE.split(text)]
    out = []
    for p in parts:
        if not p:
            continue
        while len(p) > max_chars:
            cut = max(p.rfind("，", 0, max_chars), p.rfind(",", 0, max_chars),
                      p.rfind("、", 0, max_chars), p.rfind(" ", 0, max_chars))
            cut = cut + 1 if cut > max_chars // 3 else max_chars
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return [p for p in out if p.strip(_DELIM + " \t\r\n") or p.strip()]


class TTSEngine:
    def __init__(self, settings, on_state=None):
        self.settings = settings
        self.player = AudioPlayer()
        self.on_state = on_state          # (speaking: bool, text: str)
        self.last_error = ""
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._speaking = False
        self._thread = None

    # ---------- 配置 ----------
    def entry(self):
        """当前选中的 TTS 模型库条目(必须 capability=tts)。"""
        name = (self.settings.get("tts", "use_model") or "").strip()
        if not name:
            return None
        for m in self.settings.ai_models():
            if (m.get("name") == name
                    and (m.get("capability") or "text") == "tts"):
                return m
        return None

    def available(self) -> bool:
        return self.entry() is not None

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def reload(self):
        """设置变更后无需缓存清理: provider 每次按条目重建。保留接口供 controller.refresh 调用。"""

    # ---------- 播放参数 ----------
    def _play_args(self):
        s = self.settings
        volume = float(s.get("tts", "volume") or 1.0)
        device = s.get("tts", "output_device") or ""
        monitor = (s.get("tts", "monitor_device") or "") if s.get("tts", "monitor") else None
        return device, monitor, volume

    def _set_state(self, speaking: bool, text: str):
        if self.on_state:
            try:
                self.on_state(speaking, text)
            except Exception as e:
                log(f"[tts] 状态回调异常: {e}")

    # ---------- 对外 ----------
    def stop(self):
        """打断朗读(任意线程可调)。"""
        self._stop.set()
        self.player.stop()

    def shutdown(self, timeout: float = 0.8):
        """退出前调用: 停播并等朗读线程退出, 避免 PortAudio 在解释器析构时被踩。"""
        self.stop()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout)

    def speak(self, text: str) -> bool:
        """开始朗读(异步)。返回 False 表示没配置好, 调用方应回退文字输出。"""
        text = (text or "").strip()
        if not text:
            return False
        entry = self.entry()
        if entry is None:
            self.last_error = "未选择 TTS 模型"
            log("[tts] 未选择 TTS 模型, 跳过语音输出")
            return False
        max_chars = int(self.settings.get("tts", "max_chars") or 300)
        text = text[:max_chars]
        self.stop()          # 打断上一轮(引擎标记 + 播放器 abort)
        self._stop.clear()   # 新一轮从干净状态开始; 之后的 stop() 才有效
        self.player.reset()
        self._thread = threading.Thread(target=self._worker, args=(text, entry),
                                        daemon=True, name="tts-worker")
        self._thread.start()
        return True

    # ---------- 内部 ----------
    def _worker(self, text: str, entry: dict):
        chunks = split_sentences(text, 60)
        if not chunks:
            return
        device, monitor, volume = self._play_args()
        fallback = (self.settings.get("tts", "fallback") or "sapi").lower()
        provider = build_provider(entry)
        speed = entry.get("speed") or 1.0
        err = ""
        with self._lock:
            self._speaking = True
        self._set_state(True, text)
        log(f"[tts] 开始朗读 {len(chunks)} 句, 设备={device or '默认'}, 监听={'开' if monitor is not None else '关'}")
        try:
            for i, chunk in enumerate(chunks):
                if self._stop.is_set():
                    break
                samples, rate = self._synth(provider, chunk, speed, fallback, i, len(chunks))
                if samples is None:
                    err = self.last_error
                    break
                if samples.size == 0:
                    continue
                try:
                    finished = self.player.play(samples, rate, device=device,
                                                monitor_device=monitor, volume=volume)
                except PlayerError as e:
                    err = str(e)
                    log(f"[tts] 播放失败: {e}")
                    break
                if not finished:
                    log("[tts] 播放被打断")
                    break
        finally:
            with self._lock:
                self._speaking = False
            self.last_error = err
            self._set_state(False, text)
            if err:
                log(f"[tts] 本轮结束(有错误): {err}")
            else:
                log("[tts] 本轮结束")

    def _synth(self, provider, chunk: str, speed: float, fallback: str,
               idx: int, total: int):
        """合成一句; 失败按设置回退 SAPI。返回 (samples, rate) 或 (None, 0)。"""
        try:
            return provider.synthesize(chunk, speed=speed)
        except Exception as e:
            log(f"[tts] 合成失败({idx + 1}/{total}): {e}")
            self.last_error = str(e)
            if fallback != "sapi":
                return None, 0
            log("[tts] 回退系统语音(SAPI)")
            try:
                return SapiTTS().synthesize(chunk)
            except Exception as e2:
                log(f"[tts] 系统语音也失败: {e2}")
                self.last_error = f"{self.last_error}; 系统语音失败: {e2}"
                return None, 0

    def preview(self, text: str = "你好，这是一次语音合成试听。"):
        """试听(同步, 调用方放后台线程)。返回 (ok, 错误描述)。"""
        entry = self.entry()
        if entry is None:
            return False, "未选择 TTS 模型"
        device, monitor, volume = self._play_args()
        try:
            provider = build_provider(entry)
            samples, rate = provider.synthesize(text, speed=entry.get("speed") or 1.0)
            if samples.size == 0:
                return False, "接口未返回音频"
            self.player.play(samples, rate, device=device,
                             monitor_device=monitor, volume=volume)
            return True, ""
        except (TTSError, PlayerError) as e:
            return False, str(e)
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"
