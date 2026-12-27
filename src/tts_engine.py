"""本地全离线 Windows 中文语音播报引擎（基于 SAPI.SpVoice，零网络、零额外内存）"""
from __future__ import annotations

import logging
import threading
from typing import Any

import pythoncom
import win32com.client

logger = logging.getLogger("voice_assistant.tts")


class LocalTTSEngine:
    def __init__(self, cfg: dict[str, Any]) -> None:
        tts_cfg = cfg.get("tts", {})
        self.enabled: bool = bool(tts_cfg.get("enabled", True))
        self.rate: int = int(tts_cfg.get("rate", 1))
        self.volume: int = int(tts_cfg.get("volume", 95))
        self.voice_keyword: str = str(tts_cfg.get("voice", "Huihui"))
        self.wake_reply: str = str(tts_cfg.get("wake_reply", "我在"))
        self._lock = threading.Lock()

    def _speak_sync_in_thread(self, text: str) -> None:
        pythoncom.CoInitialize()
        try:
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            # 自动匹配中文女声（优先配置的 Huihui / Yaoyao，兜底任意 Chinese 语音）
            voices = speaker.GetVoices()
            chosen = None
            for i in range(voices.Count):
                desc = voices.Item(i).GetDescription()
                if self.voice_keyword.lower() in desc.lower():
                    chosen = voices.Item(i)
                    break
            if chosen is None:
                for i in range(voices.Count):
                    desc = voices.Item(i).GetDescription()
                    if "chinese" in desc.lower() or "zh" in desc.lower():
                        chosen = voices.Item(i)
                        break
            if chosen is not None:
                speaker.Voice = chosen

            speaker.Rate = max(-10, min(10, self.rate))
            speaker.Volume = max(0, min(100, self.volume))
            speaker.Speak(text)
        except Exception as e:
            logger.error("本地 TTS 语音播报失败: %s", e)
        finally:
            pythoncom.CoUninitialize()

    def speak(self, text: str) -> None:
        """
        同步播报语音（在独立 COM 线程中执行并等待播报结束）。
        同步等待可确保播报期间麦克风尚未开启，彻底杜绝助手把自己的声音录进去形成回声循环。
        """
        if not self.enabled or not text or not text.strip():
            return
        clean = text.strip()
        logger.info("Lucy 语音播报: %s", clean)
        with self._lock:
            t = threading.Thread(
                target=self._speak_sync_in_thread, args=(clean,), daemon=True
            )
            t.start()
            t.join(timeout=15.0)
