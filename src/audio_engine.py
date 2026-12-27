"""本地离线音频引擎：SenseVoice ASR（含实时流式预览）+ Silero VAD + 中文关键词唤醒 (KWS)"""
from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
import sherpa_onnx
import sounddevice as sd

from src.config import MODELS_DIR

logger = logging.getLogger("voice_assistant.audio")


class LocalAudioEngine:
    """封装离线语音唤醒、自动断句录音（带实时音量/实时字幕回调）与 SenseVoice 识别"""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        gen = cfg.get("general", {})
        asr_cfg = cfg.get("asr", {})
        self.sample_rate: int = int(gen.get("sample_rate", 16000))
        self.input_device = gen.get("input_device", None)
        self.silence_timeout: float = float(gen.get("silence_timeout", 1.0))
        self.max_record_seconds: float = float(gen.get("max_record_seconds", 30.0))
        self.partial_interval: float = float(asr_cfg.get("partial_interval", 0.55))

        self.asr_recognizer = self._load_sensevoice()
        self.vad_model_path = MODELS_DIR / "silero_vad.onnx"
        if not self.vad_model_path.exists():
            raise FileNotFoundError(f"缺少 Silero VAD 模型: {self.vad_model_path}")

        self.kws = self._load_kws()
        self._stop_recording_event = threading.Event()
        self._asr_lock = threading.Lock()

    def _load_sensevoice(self) -> sherpa_onnx.OfflineRecognizer:
        sv_dir = MODELS_DIR / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
        model_path = sv_dir / "model.int8.onnx"
        tokens_path = sv_dir / "tokens.txt"
        if not model_path.exists():
            raise FileNotFoundError(f"缺少 SenseVoice 模型: {model_path}")

        asr_cfg = self.cfg.get("asr", {})
        logger.info("正在加载 SenseVoice-Small (INT8) 模型...")
        t0 = time.perf_counter()
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_path),
            tokens=str(tokens_path),
            num_threads=int(asr_cfg.get("num_threads", 4)),
            use_itn=bool(asr_cfg.get("use_itn", True)),
            language=str(asr_cfg.get("language", "auto")),
            debug=False,
        )
        logger.info("SenseVoice 加载完成 (%.2fs)", time.perf_counter() - t0)
        return recognizer

    def _load_kws(self) -> sherpa_onnx.KeywordSpotter | None:
        kws_dir = MODELS_DIR / "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"
        tokens_path = kws_dir / "tokens.txt"
        if not tokens_path.exists():
            logger.warning("未找到 KWS 唤醒模型目录，语音唤醒功能将不可用: %s", kws_dir)
            return None

        def find_onnx(prefix: str) -> Path:
            int8 = list(kws_dir.glob(f"{prefix}*.int8.onnx"))
            if int8:
                return int8[0]
            normal = list(kws_dir.glob(f"{prefix}*.onnx"))
            if normal:
                return normal[0]
            raise FileNotFoundError(f"在 {kws_dir} 中未找到 {prefix}*.onnx")

        kw_cfg = self.cfg.get("wake_word", {})
        keywords_list = kw_cfg.get(
            "keywords",
            [
                "n ǐ h ǎo l ù x ī @你好露西",
                "h ēi l ù x ī @Hey_Lucy",
                "h èi l ù x ī @Hey_Lucy",
            ],
        )
        keywords_file = kws_dir / "custom_keywords.txt"
        keywords_file.write_text("\n".join(keywords_list) + "\n", encoding="utf-8")

        logger.info("正在加载中文离线唤醒模型 (KWS)...")
        t0 = time.perf_counter()
        kws = sherpa_onnx.KeywordSpotter(
            tokens=str(tokens_path),
            encoder=str(find_onnx("encoder")),
            decoder=str(find_onnx("decoder")),
            joiner=str(find_onnx("joiner")),
            num_threads=2,
            keywords_file=str(keywords_file),
            keywords_score=1.5,
            keywords_threshold=float(kw_cfg.get("threshold", 0.30)),
            provider="cpu",
        )
        logger.info("KWS 唤醒模型加载完成 (%.2fs)，唤醒词数: %d", time.perf_counter() - t0, len(keywords_list))
        return kws

    def _create_vad(self) -> sherpa_onnx.VoiceActivityDetector:
        vad_cfg = sherpa_onnx.VadModelConfig()
        vad_cfg.silero_vad.model = str(self.vad_model_path)
        vad_cfg.silero_vad.threshold = 0.50
        vad_cfg.silero_vad.min_silence_duration = self.silence_timeout
        vad_cfg.silero_vad.min_speech_duration = 0.18
        vad_cfg.sample_rate = self.sample_rate
        return sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=self.max_record_seconds + 5)

    def stop_recording(self) -> None:
        self._stop_recording_event.set()

    def transcribe_samples(self, samples: np.ndarray, log_result: bool = True) -> str:
        """对 16kHz float32 单声道音频做离线 SenseVoice 识别（线程安全）"""
        if samples is None or len(samples) < int(self.sample_rate * 0.15):
            return ""
        t0 = time.perf_counter()
        with self._asr_lock:
            stream = self.asr_recognizer.create_stream()
            stream.accept_waveform(self.sample_rate, samples.astype(np.float32))
            self.asr_recognizer.decode_stream(stream)
            text = stream.result.text.strip()
        if log_result:
            logger.info("SenseVoice 识别耗时 %.2fs -> %r", time.perf_counter() - t0, text)
        return text

    def record_utterance(
        self,
        wait_speech_timeout: float = 6.5,
        on_level: Callable[[float], None] | None = None,
        on_partial: Callable[[str], None] | None = None,
    ) -> np.ndarray | None:
        """
        打开麦克风录音，通过 Silero VAD 自动检测开始说话和说完静音停顿。
        录音期间实时回调音量（驱动声波）并定时回调 SenseVoice 流式字幕预览。
        """
        self._stop_recording_event.clear()
        vad = self._create_vad()
        audio_q: queue.Queue[np.ndarray] = queue.Queue()
        chunk_size = 512  # 32ms @ 16kHz

        def callback(indata, frames, time_info, status):
            if status:
                logger.debug("录音状态: %s", status)
            audio_q.put(indata[:, 0].copy())

        collected: list[np.ndarray] = []
        speech_started = False
        last_speech_time = time.monotonic()
        last_partial_time = time.monotonic()
        start_time = time.monotonic()
        partial_busy = threading.Event()

        def run_partial_async(buf_snapshot: np.ndarray) -> None:
            try:
                txt = self.transcribe_samples(buf_snapshot, log_result=False)
                if txt and on_partial:
                    on_partial(txt)
            except Exception:
                pass
            finally:
                partial_busy.clear()

        with sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            blocksize=chunk_size,
            device=self.input_device,
            callback=callback,
        ):
            while not self._stop_recording_event.is_set():
                now = time.monotonic()
                if now - start_time >= self.max_record_seconds:
                    logger.info("达到最大录音时长 %.1fs，自动结束", self.max_record_seconds)
                    break
                if not speech_started and (now - start_time >= wait_speech_timeout):
                    logger.info("等待说话超时 (%.1fs)，取消本次录音", wait_speech_timeout)
                    return None

                try:
                    chunk = audio_q.get(timeout=0.1)
                except queue.Empty:
                    continue

                if on_level:
                    rms = float(np.sqrt(np.mean(chunk * chunk)))
                    # 归一化放大，便于声波视觉跳动自然
                    on_level(min(1.0, rms * 14.0))

                vad.accept_waveform(chunk)
                is_speech = vad.is_speech_detected()
                if is_speech:
                    if not speech_started:
                        speech_started = True
                        logger.debug("VAD 检测到人声开始")
                    last_speech_time = time.monotonic()

                collected.append(chunk)
                if not speech_started and len(collected) > 18:
                    collected.pop(0)

                # 说话过程中定期刷新实时流式字幕预览
                if (
                    speech_started
                    and on_partial
                    and not partial_busy.is_set()
                    and (time.monotonic() - last_partial_time >= self.partial_interval)
                ):
                    last_partial_time = time.monotonic()
                    partial_busy.set()
                    snapshot = np.concatenate(collected, axis=0)
                    threading.Thread(
                        target=run_partial_async, args=(snapshot,), daemon=True
                    ).start()

                if speech_started and (time.monotonic() - last_speech_time >= self.silence_timeout):
                    logger.debug("VAD 检测到说完静音 %.1fs，结束录音", self.silence_timeout)
                    break

        if not collected or not speech_started:
            return None
        return np.concatenate(collected, axis=0)

    def run_wake_word_loop(
        self,
        stop_event: threading.Event,
        pause_event: threading.Event,
        on_wake: Callable[[str], None],
    ) -> None:
        """后台低功耗循环监听唤醒词（你好露西 / Hey Lucy），检测到后回调 on_wake(keyword)"""
        if self.kws is None:
            return

        stream = self.kws.create_stream()
        audio_q: queue.Queue[np.ndarray] = queue.Queue()
        block_size = 1600  # 100ms @ 16kHz

        def callback(indata, frames, time_info, status):
            if not pause_event.is_set():
                audio_q.put(indata[:, 0].copy())

        logger.info("离线语音唤醒监听已启动...")
        while not stop_event.is_set():
            if pause_event.is_set():
                time.sleep(0.15)
                continue

            try:
                with sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="float32",
                    blocksize=block_size,
                    device=self.input_device,
                    callback=callback,
                ):
                    while not stop_event.is_set() and not pause_event.is_set():
                        try:
                            chunk = audio_q.get(timeout=0.2)
                        except queue.Empty:
                            continue
                        stream.accept_waveform(self.sample_rate, chunk)
                        while self.kws.is_ready(stream):
                            self.kws.decode_stream(stream)
                        result = self.kws.get_result(stream)
                        if result:
                            kw = result.strip()
                            logger.info("检测到唤醒词: %s", kw)
                            self.kws.reset_stream(stream)
                            while not audio_q.empty():
                                try:
                                    audio_q.get_nowait()
                                except queue.Empty:
                                    break
                            on_wake(kw)
                            break
            except Exception as e:
                logger.error("唤醒监听麦克风异常: %s", e)
                time.sleep(1.5)
