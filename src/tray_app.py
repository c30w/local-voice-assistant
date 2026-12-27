"""系统托盘 + Siri 风格萌犬悬浮窗主控应用（支持持续接续对话与自适应语速学习）"""
from __future__ import annotations

import logging
import os
import threading
import time
import winsound
from typing import Any

import pystray
from PIL import Image, ImageDraw
from pynput import keyboard

from src.audio_engine import LocalAudioEngine
from src.config import DEFAULT_CONFIG_PATH, ROOT_DIR
from src.intent_router import IntentRouter
from src.llm_editor import LocalLLMEditor
from src.overlay_ui import LucyOverlayUI
from src.speech_profile import AdaptiveSpeechProfile
from src.system_controller import SystemController
from src.text_controller import TextController

logger = logging.getLogger("voice_assistant.app")


def _make_icon(color: str) -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((6, 6, size - 6, size - 6), fill=color)
    draw.rounded_rectangle((25, 16, 39, 38), radius=7, fill="white")
    draw.arc((19, 24, 45, 46), start=0, end=180, fill="white", width=3)
    draw.line((32, 46, 32, 53), fill="white", width=3)
    return img


def _to_pynput_hotkey(hotkey_str: str) -> str:
    parts = [p.strip().lower() for p in hotkey_str.split("+") if p.strip()]
    special = {
        "ctrl", "alt", "shift", "cmd", "win", "space", "enter", "tab", "esc",
        "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
    }
    mapped = []
    for p in parts:
        if p == "win":
            p = "cmd"
        mapped.append(f"<{p}>" if p in special else p)
    return "+".join(mapped)


class VoiceAssistantApp:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        gen = cfg.get("general", {})
        ui_cfg = cfg.get("ui", {})
        self.sound_feedback: bool = bool(gen.get("sound_feedback", True))
        self.wake_enabled: bool = bool(gen.get("wake_word_enabled", True))
        self.hotkey_str: str = str(gen.get("hotkey", "ctrl+alt+space"))
        self.overlay_enabled: bool = bool(ui_cfg.get("overlay_enabled", True))
        self.assistant_name: str = str(ui_cfg.get("assistant_name", "Lucy"))
        self.listen_timeout: float = float(
            cfg.get("wake_word", {}).get("listen_timeout", 7.0)
        )
        self.continuous_timeout: float = float(gen.get("continuous_timeout", 18.0))

        self.profile = AdaptiveSpeechProfile(cfg)
        self.audio = LocalAudioEngine(cfg)
        self.text_ctrl = TextController()
        self.sys_ctrl = SystemController(cfg)
        self.llm_editor = LocalLLMEditor(cfg)
        self.router = IntentRouter(
            cfg, self.text_ctrl, self.sys_ctrl, self.llm_editor, self.profile
        )

        self._stop_event = threading.Event()
        self._wake_pause_event = threading.Event()
        if not self.wake_enabled:
            self._wake_pause_event.set()

        self._session_lock = threading.Lock()
        self._session_active = False
        self._session_stop_event = threading.Event()

        self.icons = {
            "idle": _make_icon("#4B5563"),
            "listening": _make_icon("#10B981"),
            "thinking": _make_icon("#3B82F6"),
        }
        self.tray_icon: pystray.Icon | None = None
        self.hotkey_listener: keyboard.GlobalHotKeys | None = None
        self.overlay: LucyOverlayUI | None = None

    def _beep(self, freq: int, dur_ms: int) -> None:
        if not self.sound_feedback:
            return
        threading.Thread(
            target=lambda: winsound.Beep(freq, dur_ms), daemon=True
        ).start()

    def _set_tray_state(self, state: str, tip: str = "") -> None:
        if self.tray_icon is not None:
            self.tray_icon.icon = self.icons.get(state, self.icons["idle"])
            if tip:
                self.tray_icon.title = f"{self.assistant_name} - {tip}"

    def trigger_session(self, source: str = "hotkey") -> None:
        """
        触发或终止一次“持续接续对话会话”：
          - 空闲时触发：进入持续聆听态，说完一句自动执行/上屏，然后保持清醒继续等你接续说话（最多等 18 秒）。
          - 已在持续聆听中再次点击小狗头/按热键：立刻休眠退出会话。
        """
        if self._session_active:
            logger.info("收到手动结束信号 (%s)，退出持续聆听并休眠", source)
            self._session_stop_event.set()
            self.audio.stop_recording()
            return

        if not self._session_lock.acquire(blocking=False):
            return

        is_wake = source.startswith("wake:")
        mode = "assistant" if is_wake else "dictation"

        def worker():
            prev_wake_paused = self._wake_pause_event.is_set()
            self._session_active = True
            self._session_stop_event.clear()
            turn = 0
            try:
                self._wake_pause_event.set()
                time.sleep(0.08)
                self._beep(880, 85)
                logger.info("[%s] 进入持续聆听会话 (mode=%s)...", source, mode)

                while not self._stop_event.is_set() and not self._session_stop_event.is_set():
                    wait_sec = self.listen_timeout if turn == 0 else self.continuous_timeout
                    eff_silence = self.profile.get_silence_timeout()

                    self._set_tray_state("listening", "持续聆听中...")
                    if self.overlay:
                        if turn == 0:
                            label = f"🐶 {self.assistant_name} 已唤醒，请说话..." if is_wake else f"🐶 {self.assistant_name} 持续听写中..."
                            hint = "说完自动上屏，可直接接续说话；说“休眠”退出"
                        else:
                            label = f"🐶 {self.assistant_name} 继续聆听中..."
                            hint = ""  # 保留上一句的执行结果提示，开口时实时刷新为新字幕
                        self.overlay.set_listening(label, hint)

                    samples, speech_sec, max_mid_pause = self.audio.record_utterance(
                        wait_speech_timeout=wait_sec,
                        silence_timeout=eff_silence,
                        on_level=(self.overlay.set_audio_level if self.overlay else None),
                        on_partial=(self.overlay.set_partial_text if self.overlay else None),
                    )

                    if self._session_stop_event.is_set():
                        if self.overlay:
                            self.overlay.show_result("💤 已手动休眠", duration=1.2)
                        break

                    if samples is None:
                        logger.info("持续等待 %.1fs 无新语音，自动休眠", wait_sec)
                        if self.overlay:
                            msg = "💤 未检测到说话，已休眠" if turn == 0 else "💤 长时间无说话，Lucy 已休眠"
                            self.overlay.show_result(msg, duration=1.5)
                        break

                    self._set_tray_state("thinking", "正在识别与执行...")
                    if self.overlay:
                        self.overlay.set_thinking("正在最终识别...")
                    text = self.audio.transcribe_samples(samples)
                    if not text:
                        continue

                    # 自适应学习用户本次说话停顿与语速
                    self.profile.record_utterance_stats(speech_sec, max_mid_pause, text)

                    if self.overlay:
                        self.overlay.set_thinking(text)
                    summary, should_sleep = self.router.handle(
                        text, mode=mode, is_continuation=(turn > 0)
                    )
                    if summary:
                        logger.info("执行结果: %s", summary)

                    if should_sleep:
                        self._beep(520, 80)
                        if self.overlay:
                            self.overlay.show_result(summary or "💤 Lucy 已休眠", duration=1.6)
                        break

                    if summary and self.overlay:
                        self.overlay.show_result(summary, duration=2.0, keep_open=True)
                    turn += 1
                    # 给用户一个短暂视觉反馈窗口，然后无缝继续等待接续说话
                    time.sleep(0.35)

            except Exception as e:
                logger.exception("持续语音会话异常: %s", e)
                if self.overlay:
                    self.overlay.show_result(f"⚠️ 执行异常: {e}", duration=2.8)
            finally:
                self._session_active = False
                self._session_stop_event.clear()
                self._set_tray_state("idle", "休眠待机中")
                if not prev_wake_paused and self.wake_enabled:
                    self._wake_pause_event.clear()
                self._session_lock.release()

        threading.Thread(target=worker, daemon=True).start()

    def _on_wake_detected(self, kw: str) -> None:
        logger.info("语音唤醒成功 (%s)，进入持续助手模式", kw)
        self.trigger_session(source=f"wake:{kw}")

    def _toggle_wake(self, icon, item) -> None:
        self.wake_enabled = not self.wake_enabled
        if self.wake_enabled:
            self._wake_pause_event.clear()
            logger.info("已开启离线语音唤醒")
        else:
            self._wake_pause_event.set()
            logger.info("已暂停离线语音唤醒")
        if self.overlay:
            self.overlay.set_wake_enabled(self.wake_enabled)

    def _open_config(self, icon, item) -> None:
        os.startfile(str(DEFAULT_CONFIG_PATH))

    def _open_log_dir(self, icon, item) -> None:
        log_dir = ROOT_DIR / "logs"
        log_dir.mkdir(exist_ok=True)
        os.startfile(str(log_dir))

    def _quit(self, icon, item) -> None:
        logger.info("正在退出 %s ...", self.assistant_name)
        self._stop_event.set()
        self._session_stop_event.set()
        self._wake_pause_event.set()
        self.audio.stop_recording()
        if self.hotkey_listener:
            self.hotkey_listener.stop()
        if self.overlay:
            self.overlay.close()
        if self.tray_icon:
            self.tray_icon.stop()

    def run(self) -> None:
        if self.audio.kws is not None:
            threading.Thread(
                target=self.audio.run_wake_word_loop,
                args=(self._stop_event, self._wake_pause_event, self._on_wake_detected),
                daemon=True,
            ).start()

        pynput_hk = _to_pynput_hotkey(self.hotkey_str)
        logger.info("注册全局热键: %s (%s)", self.hotkey_str, pynput_hk)
        self.hotkey_listener = keyboard.GlobalHotKeys(
            {pynput_hk: lambda: self.trigger_session(source="hotkey")}
        )
        self.hotkey_listener.start()

        if self.llm_editor.enabled:
            ok = self.llm_editor.ensure_server_running()
            logger.info(
                "本地 Ollama (%s) 状态: %s",
                self.llm_editor.model,
                "在线就绪" if ok else "未连接（自由文本编辑与复合规划将待机，听写和快捷窗控不受影响）",
            )

        menu = pystray.Menu(
            pystray.MenuItem(f"开启/结束持续聆听 ({self.hotkey_str})", lambda i, it: self.trigger_session("tray")),
            pystray.MenuItem(
                "启用离线语音唤醒 (Hey Lucy / 你好露西)",
                self._toggle_wake,
                checked=lambda item: self.wake_enabled,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开配置文件 (config.yaml)", self._open_config),
            pystray.MenuItem("打开日志目录", self._open_log_dir),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self._quit),
        )
        self.tray_icon = pystray.Icon(
            "LocalVoiceAssistant",
            self.icons["idle"],
            f"{self.assistant_name} ({self.hotkey_str})",
            menu,
        )
        logger.info(
            "%s v2.1 已就绪！可喊“Hey Lucy / 你好露西”或按 %s 进入持续聆听。",
            self.assistant_name,
            self.hotkey_str,
        )

        if self.overlay_enabled:
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
            self.overlay = LucyOverlayUI(
                self.cfg,
                on_click_trigger=lambda: self.trigger_session(source="wake:click"),
            )
            self.overlay.run_mainloop()
        else:
            self.tray_icon.run()
