"""音频播放: sounddevice OutputStream, 支持"主输出 + 耳机监听"双路与随时打断。

线程模型: 合成线程在本模块里阻塞写(play 一直阻塞到播完或被 stop 打断);
每一路设备一个写线程, 保证两个不同采样率的设备能同时播放。
"""
import threading

import numpy as np
import sounddevice as sd

from ..log import log
from .wav_io import resample


class PlayerError(RuntimeError):
    """播放失败(设备不可用/被占用)。"""


def output_devices():
    """返回 [(名称, 索引, 默认采样率)]。"""
    out = []
    try:
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_output_channels", 0) > 0:
                out.append((d["name"], i, int(d.get("default_samplerate") or 48000)))
    except Exception as e:
        log(f"[tts] 枚举输出设备失败: {e}")
    return out


def resolve_output(name: str):
    """按名称找输出设备索引; 空名返回 None(= 系统默认)。"""
    if not name:
        return None
    try:
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_output_channels", 0) > 0 and d["name"] == name:
                return i
    except Exception:
        pass
    return None


class AudioPlayer:
    def __init__(self):
        self._lock = threading.RLock()
        self._streams = []
        self._stop = threading.Event()
        self._playing = False

    @property
    def is_playing(self) -> bool:
        return self._playing

    def stop(self):
        """打断当前播放(任意线程可调)。

        只置位标记, 绝不从别的线程 abort/close 同一个 stream: 实测跨线程 abort 正在
        write() 的 PortAudio 流会踩堆/访问违例(0xC0000005)。写线程在每个 block 之间
        检查标记, 最多一个 block(默认 100ms)内退出, 由它自己 abort+close。"""
        self._stop.set()

    def reset(self):
        """开始新一轮播放前清掉上一轮的打断标记。"""
        self._stop.clear()

    @staticmethod
    def _open_stream(idx, rate):
        try:
            info = sd.query_devices(idx, "output") if idx is not None else sd.query_devices(kind="output")
        except Exception as e:
            raise PlayerError(f"输出设备不可用: {e}") from e
        dst_rate = int(info.get("default_samplerate") or rate)
        try:
            st = sd.OutputStream(samplerate=dst_rate, channels=1,
                                 dtype="float32", device=idx)
            st.start()
        except Exception as e:
            raise PlayerError(f"无法打开输出设备 {info.get('name', idx)}: {e}") from e
        return st, dst_rate

    def play(self, samples: np.ndarray, rate: int, device: str = "",
             monitor_device=None, volume: float = 1.0, block_sec: float = 0.05) -> bool:
        """阻塞播放到结束。device="" 表示系统默认输出。
        monitor_device: None=不监听; ""=监听系统默认; 其它=设备名。
        返回 True=完整播完, False=被 stop() 打断。"""
        if samples is None or len(samples) == 0 or rate <= 0:
            return True
        targets = [device]
        if monitor_device is not None:
            targets.append(monitor_device)
        seen, uniq = set(), []
        for name in targets:
            idx = resolve_output(name)
            key = idx if idx is not None else -1
            if key in seen:
                continue  # 同一设备不重复打开(否则会叠音)
            seen.add(key)
            uniq.append((name, idx))

        samples = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
        if volume is not None and abs(float(volume) - 1.0) > 1e-3:
            samples = samples * float(volume)

        streams, writers = [], []
        try:
            for pos_i, (name, idx) in enumerate(uniq):
                try:
                    st, dst_rate = self._open_stream(idx, rate)
                except PlayerError:
                    if pos_i == 0:
                        raise  # 主输出打不开就没意义了
                    log(f"[tts] 监听设备打开失败, 跳过: {name}")
                    continue
                streams.append((st, dst_rate, name))
            if not streams:
                raise PlayerError("没有可用的输出设备")
            with self._lock:
                self._streams = [s for s, _r, _n in streams]
                self._playing = True

            def writer(st, buf, block, stop_evt):
                pos = 0
                while pos < len(buf) and not stop_evt.is_set():
                    try:
                        st.write(buf[pos:pos + block])
                    except Exception:
                        return
                    pos += block

            for st, dst_rate, _name in streams:
                buf = resample(samples, rate, dst_rate)
                block = max(256, int(dst_rate * block_sec))
                t = threading.Thread(target=writer,
                                     args=(st, buf, block, self._stop), daemon=True)
                t.start()
                writers.append(t)
            for t in writers:
                t.join()
            return not self._stop.is_set()
        finally:
            interrupted = self._stop.is_set()
            with self._lock:
                self._playing = False
                self._streams = []
            for st, _r, _n in streams:
                try:
                    # 打断: abort 丢掉已排队音频(立刻静音); 正常结束: stop 等缓冲播完, 不截尾
                    st.abort() if interrupted else st.stop()
                except Exception:
                    pass
                try:
                    st.close()
                except Exception:
                    pass
