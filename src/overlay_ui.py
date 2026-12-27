"""Siri 风格桌面卡通悬浮球 + 实时声波 + 实时流式字幕卡片（不抢输入焦点）"""
from __future__ import annotations

import ctypes
import logging
import math
import queue
import time
import tkinter as tk
from typing import Any, Callable

logger = logging.getLogger("voice_assistant.ui")

# Win32 窗口扩展样式：置顶、不在任务栏显示、点击/显示时不激活（绝不抢输入框焦点）
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008

TRANSPARENT_KEY = "#010203"


class LucyOverlayUI:
    """
    三态桌面悬浮窗：
      - sleep: 休眠态小卡通球 (76x76)，可自由拖拽，单击直接唤起
      - listening: 唤醒/聆听态展开胶囊 (420x116)，卡通睁眼 + 实时声波 + 实时流式字幕
      - thinking / result: 蓝色思考态 & 执行结果反馈，2.4 秒后自动缩回休眠球
    """

    BALL_W, BALL_H = 76, 76
    CARD_W, CARD_H = 420, 116

    def __init__(
        self,
        cfg: dict[str, Any],
        on_click_trigger: Callable[[], None],
    ) -> None:
        ui_cfg = cfg.get("ui", {})
        self.name: str = str(ui_cfg.get("assistant_name", "Lucy"))
        self.alpha: float = float(ui_cfg.get("alpha", 0.94))
        self.on_click_trigger = on_click_trigger

        self._q: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._state: str = "sleep"  # sleep | listening | thinking | result
        self._status_text: str = f"{self.name} 休眠中"
        self._live_text: str = ""
        self._audio_level: float = 0.0
        self._smooth_level: float = 0.0
        self._tick: int = 0
        self._collapse_at: float = 0.0
        self._wake_enabled: bool = bool(cfg.get("general", {}).get("wake_word_enabled", True))

        # 拖拽状态
        self._drag_x = 0
        self._drag_y = 0
        self._drag_moved = False

        self.root = tk.Tk()
        self.root.title(f"{self.name} Overlay")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", self.alpha)
        self.root.configure(bg=TRANSPARENT_KEY)
        self.root.attributes("-transparentcolor", TRANSPARENT_KEY)

        self.screen_w = self.root.winfo_screenwidth()
        self.screen_h = self.root.winfo_screenheight()

        # 默认锚点在右下角（任务栏上方留出边距）
        self.anchor_right = self.screen_w - 26
        self.anchor_bottom = self.screen_h - 72

        self.canvas = tk.Canvas(
            self.root,
            width=self.BALL_W,
            height=self.BALL_H,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)

        self._apply_geometry(self.BALL_W, self.BALL_H)
        self.root.update_idletasks()
        self._apply_no_activate()

    def _apply_no_activate(self) -> None:
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            if not hwnd:
                hwnd = self.root.winfo_id()
            ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ex_style |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        except Exception as e:
            logger.debug("设置 WS_EX_NOACTIVATE 失败: %s", e)

    def _apply_geometry(self, w: int, h: int) -> None:
        x = max(12, min(self.anchor_right - w, self.screen_w - w - 12))
        y = max(12, min(self.anchor_bottom - h, self.screen_h - h - 48))
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.canvas.config(width=w, height=h)

    def _on_mouse_down(self, event) -> None:
        self._drag_x = event.x_root
        self._drag_y = event.y_root
        self._drag_moved = False

    def _on_mouse_drag(self, event) -> None:
        dx = event.x_root - self._drag_x
        dy = event.y_root - self._drag_y
        if abs(dx) > 4 or abs(dy) > 4:
            self._drag_moved = True
        self._drag_x = event.x_root
        self._drag_y = event.y_root
        self.anchor_right = max(self.BALL_W + 12, min(self.screen_w - 12, self.anchor_right + dx))
        self.anchor_bottom = max(self.BALL_H + 12, min(self.screen_h - 48, self.anchor_bottom + dy))
        w = self.BALL_W if self._state == "sleep" else self.CARD_W
        h = self.BALL_H if self._state == "sleep" else self.CARD_H
        self._apply_geometry(w, h)

    def _on_mouse_up(self, event) -> None:
        if not self._drag_moved:
            self.on_click_trigger()

    # ==================== 线程安全的外部调用接口 ====================
    def set_listening(self, label: str = "正在聆听...") -> None:
        self._q.put(("listening", label))

    def set_partial_text(self, text: str) -> None:
        self._q.put(("partial", text))

    def set_audio_level(self, level: float) -> None:
        self._q.put(("level", max(0.0, min(1.0, float(level)))))

    def set_thinking(self, text: str) -> None:
        self._q.put(("thinking", text))

    def show_result(self, text: str, duration: float = 2.6) -> None:
        self._q.put(("result", (text, duration)))

    def set_sleep(self) -> None:
        self._q.put(("sleep", None))

    def set_wake_enabled(self, enabled: bool) -> None:
        self._q.put(("wake_flag", enabled))

    def close(self) -> None:
        self._q.put(("quit", None))

    # ==================== 主循环与动画渲染 ====================
    def _process_queue(self) -> bool:
        while True:
            try:
                cmd, payload = self._q.get_nowait()
            except queue.Empty:
                break

            if cmd == "quit":
                self.root.destroy()
                return False
            elif cmd == "wake_flag":
                self._wake_enabled = bool(payload)
            elif cmd == "listening":
                self._state = "listening"
                self._status_text = str(payload)
                self._live_text = "请说话，我在听..."
                self._collapse_at = 0.0
                self._apply_geometry(self.CARD_W, self.CARD_H)
                self._apply_no_activate()
            elif cmd == "partial":
                if self._state == "listening" and payload:
                    self._live_text = str(payload)
            elif cmd == "level":
                self._audio_level = float(payload)
            elif cmd == "thinking":
                self._state = "thinking"
                self._status_text = f"{self.name} 正在思考与执行..."
                if payload:
                    self._live_text = str(payload)
                self._audio_level = 0.0
                self._collapse_at = 0.0
                self._apply_geometry(self.CARD_W, self.CARD_H)
            elif cmd == "result":
                text, dur = payload
                self._state = "result"
                self._status_text = f"{self.name} 已完成"
                self._live_text = str(text)
                self._audio_level = 0.0
                self._collapse_at = time.monotonic() + float(dur)
                self._apply_geometry(self.CARD_W, self.CARD_H)
            elif cmd == "sleep":
                self._state = "sleep"
                self._audio_level = 0.0
                self._live_text = ""
                self._collapse_at = 0.0
                self._apply_geometry(self.BALL_W, self.BALL_H)
                self._apply_no_activate()
        return True

    def _draw_rounded_rect(self, x1, y1, x2, y2, r, **kwargs) -> None:
        pts = [
            x1 + r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1,
        ]
        self.canvas.create_polygon(pts, smooth=True, **kwargs)

    def _draw_avatar(self, cx: float, cy: float, radius: float, mode: str) -> None:
        c = self.canvas
        t = self._tick * 0.14

        # 外圈呼吸/声波光环
        if mode == "sleep":
            ring_col = "#38BDF8" if self._wake_enabled else "#64748B"
            pulse = 1.5 * math.sin(t * 0.6)
        elif mode == "listening":
            ring_col = "#10B981"
            pulse = 3.0 + 5.0 * self._smooth_level
        elif mode == "thinking":
            ring_col = "#60A5FA"
            pulse = 2.5 * math.sin(t * 2.0)
        else:
            ring_col = "#A78BFA"
            pulse = 1.0

        c.create_oval(
            cx - radius - pulse - 3, cy - radius - pulse - 3,
            cx + radius + pulse + 3, cy + radius + pulse + 3,
            outline=ring_col, width=2.5,
        )

        # 卡通小机器人圆脸底色
        c.create_oval(
            cx - radius, cy - radius,
            cx + radius, cy + radius,
            fill="#111827", outline="#1F2937", width=1.5,
        )
        # 顶部小天线/耳朵装饰
        c.create_line(cx, cy - radius, cx, cy - radius - 6, fill=ring_col, width=2)
        c.create_oval(cx - 3, cy - radius - 9, cx + 3, cy - radius - 3, fill=ring_col, outline="")

        # 脸部屏幕面罩
        fw, fh = radius * 0.72, radius * 0.50
        self._draw_rounded_rect(
            cx - fw, cy - fh + 1, cx + fw, cy + fh + 2, r=8,
            fill="#0B1220", outline="#1E293B", width=1,
        )

        # 表情绘制
        eye_y = cy - 1
        eye_dx = radius * 0.30
        if mode == "sleep":
            # 闭眼弯弧 + 漂浮 Zzz
            c.create_arc(
                cx - eye_dx - 5, eye_y - 3, cx - eye_dx + 5, eye_y + 5,
                start=195, extent=150, style="arc", outline="#94A3B8", width=2,
            )
            c.create_arc(
                cx + eye_dx - 5, eye_y - 3, cx + eye_dx + 5, eye_y + 5,
                start=195, extent=150, style="arc", outline="#94A3B8", width=2,
            )
            if self._wake_enabled:
                z_off = 3 * math.sin(t * 0.5)
                c.create_text(
                    cx + radius * 0.55, cy - radius * 0.55 + z_off,
                    text="zZ", fill="#38BDF8", font=("Segoe UI", 8, "bold"),
                )
        elif mode == "listening":
            # 睁大发光翠绿大眼 + 微笑
            er = 4.2 + 1.2 * self._smooth_level
            c.create_oval(cx - eye_dx - er, eye_y - er, cx - eye_dx + er, eye_y + er, fill="#34D399", outline="")
            c.create_oval(cx + eye_dx - er, eye_y - er, cx + eye_dx + er, eye_y + er, fill="#34D399", outline="")
            c.create_arc(
                cx - 6, cy + 2, cx + 6, cy + 10,
                start=200, extent=140, style="arc", outline="#34D399", width=2,
            )
        elif mode == "thinking":
            # 蓝色思考眨动眼
            shift = 2.5 * math.sin(t * 2.2)
            c.create_oval(cx - eye_dx - 4 + shift, eye_y - 4, cx - eye_dx + 4 + shift, eye_y + 4, fill="#60A5FA", outline="")
            c.create_oval(cx + eye_dx - 4 + shift, eye_y - 4, cx + eye_dx + 4 + shift, eye_y + 4, fill="#60A5FA", outline="")
            c.create_line(cx - 5, cy + 7, cx + 5, cy + 7, fill="#60A5FA", width=2)
        else:
            # 开心完成笑眼 (^ ^)
            c.create_arc(
                cx - eye_dx - 5, eye_y - 4, cx - eye_dx + 5, eye_y + 4,
                start=15, extent=150, style="arc", outline="#C4B5FD", width=2.2,
            )
            c.create_arc(
                cx + eye_dx - 5, eye_y - 4, cx + eye_dx + 5, eye_y + 4,
                start=15, extent=150, style="arc", outline="#C4B5FD", width=2.2,
            )
            c.create_arc(
                cx - 6, cy + 2, cx + 6, cy + 10,
                start=200, extent=140, style="arc", outline="#C4B5FD", width=2,
            )

    def _draw_wave_bars(self, x0: float, y_mid: float) -> None:
        """Siri 风格 12 根动态彩色声波条"""
        colors = [
            "#34D399", "#2DD4BF", "#38BDF8", "#60A5FA", "#818CF8", "#A78BFA",
            "#A78BFA", "#818CF8", "#60A5FA", "#38BDF8", "#2DD4BF", "#34D399",
        ]
        t = self._tick * 0.28
        for i, col in enumerate(colors):
            wave = abs(math.sin(t + i * 0.65))
            amp = 3 + (14 * self._smooth_level + 4) * wave
            bx = x0 + i * 8
            self.canvas.create_line(
                bx, y_mid - amp, bx, y_mid + amp,
                fill=col, width=4, capstyle="round",
            )

    def _render(self) -> None:
        self._tick += 1
        self._smooth_level = self._smooth_level * 0.65 + self._audio_level * 0.35

        if self._state == "result" and self._collapse_at > 0 and time.monotonic() >= self._collapse_at:
            self._state = "sleep"
            self._collapse_at = 0.0
            self._apply_geometry(self.BALL_W, self.BALL_H)
            self._apply_no_activate()

        self.canvas.delete("all")

        if self._state == "sleep":
            self._draw_avatar(self.BALL_W / 2, self.BALL_H / 2 + 2, 24, "sleep")
            return

        # 展开态暗黑毛玻璃圆角卡片
        self._draw_rounded_rect(
            4, 4, self.CARD_W - 4, self.CARD_H - 4, r=24,
            fill="#0F172A", outline="#334155", width=1.5,
        )
        self._draw_avatar(54, self.CARD_H / 2 + 2, 27, self._state)

        # 顶部状态栏
        self.canvas.create_text(
            100, 26,
            text=self._status_text,
            anchor="w",
            fill="#94A3B8",
            font=("Microsoft YaHei UI", 9, "bold"),
        )

        # 右上角动态声波（聆听态）
        if self._state == "listening":
            self._draw_wave_bars(308, 26)

        # 实时流式字幕 / 执行结果展示区（自动换行、最多展示最后 64 字）
        display = self._live_text.strip()
        if len(display) > 66:
            display = "…" + display[-65:]
        text_color = "#F8FAFC" if self._state != "result" else "#A7F3D0"
        self.canvas.create_text(
            100, 50,
            text=display,
            anchor="nw",
            width=self.CARD_W - 118,
            fill=text_color,
            font=("Microsoft YaHei UI", 11),
        )

    def _loop(self) -> None:
        if not self._process_queue():
            return
        self._render()
        self.root.after(45, self._loop)

    def run_mainloop(self) -> None:
        self._loop()
        self.root.mainloop()
