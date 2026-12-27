"""Siri 风格桌面萌犬小狗头悬浮球 + 实时声波 + 实时流式字幕卡片（绝不抢输入焦点）"""
from __future__ import annotations

import ctypes
import logging
import math
import queue
import time
import tkinter as tk
from typing import Any, Callable

logger = logging.getLogger("voice_assistant.ui")

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008

TRANSPARENT_KEY = "#010203"


class LucyOverlayUI:
    """
    三态桌面悬浮窗（可爱柴犬小狗头 Lucy）：
      - sleep: 休眠态萌犬悬浮球 (82x82)，垂耳闭眼 + 漂浮 zZ，可拖拽，单击唤起/休眠
      - listening: 持续聆听态展开胶囊 (430x120)，竖耳睁大亮晶晶眼睛 + 12 根 Siri 彩色声波 + 实时流式字幕
      - thinking / result: 蓝色思考态 & 执行结果反馈（持续会话期间展示结果后继续保持聆听态）
    """

    BALL_W, BALL_H = 82, 82
    CARD_W, CARD_H = 430, 120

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

        self.anchor_right = self.screen_w - 24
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

    # ==================== 线程安全外部调用接口 ====================
    def set_listening(self, label: str = "正在聆听...", hint: str = "请说话，我在听...") -> None:
        self._q.put(("listening", (label, hint)))

    def set_partial_text(self, text: str) -> None:
        self._q.put(("partial", text))

    def set_audio_level(self, level: float) -> None:
        self._q.put(("level", max(0.0, min(1.0, float(level)))))

    def set_thinking(self, text: str) -> None:
        self._q.put(("thinking", text))

    def show_result(self, text: str, duration: float = 2.4, keep_open: bool = False) -> None:
        self._q.put(("result", (text, duration, keep_open)))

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
                label, hint = payload
                self._state = "listening"
                self._status_text = str(label)
                if hint:
                    self._live_text = str(hint)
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
                self._status_text = f"🐶 {self.name} 正在思考与执行..."
                if payload:
                    self._live_text = str(payload)
                self._audio_level = 0.0
                self._collapse_at = 0.0
                self._apply_geometry(self.CARD_W, self.CARD_H)
            elif cmd == "result":
                text, dur, keep_open = payload
                self._state = "result"
                self._status_text = f"🐶 {self.name} · 继续说即可接续 / 说“休眠”退出" if keep_open else f"🐶 {self.name} 已完成"
                self._live_text = str(text)
                self._audio_level = 0.0
                self._collapse_at = 0.0 if keep_open else (time.monotonic() + float(dur))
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

    def _draw_puppy_avatar(self, cx: float, cy: float, r: float, mode: str) -> None:
        """绘制超萌柴犬卡通小狗头（支持休眠/聆听/思考/开心四态动态表情）"""
        c = self.canvas
        t = self._tick * 0.14

        # 外圈 Siri 光环
        if mode == "sleep":
            ring_col = "#38BDF8" if self._wake_enabled else "#64748B"
            pulse = 1.5 * math.sin(t * 0.6)
        elif mode == "listening":
            ring_col = "#10B981"
            pulse = 2.5 + 5.0 * self._smooth_level
        elif mode == "thinking":
            ring_col = "#60A5FA"
            pulse = 2.5 * math.sin(t * 2.0)
        else:
            ring_col = "#F59E0B"
            pulse = 1.5

        c.create_oval(
            cx - r - pulse - 5, cy - r - pulse - 5,
            cx + r + pulse + 5, cy + r + pulse + 5,
            outline=ring_col, width=2.5,
        )
        # 圆形深色背景底盘
        c.create_oval(
            cx - r - 3, cy - r - 3,
            cx + r + 3, cy + r + 3,
            fill="#111827", outline="#1F2937", width=1,
        )

        # 小狗耳朵（休眠时微微下垂，聆听/开心时警觉竖起随音量微动）
        ear_lift = -2.5 if mode == "sleep" else (2.0 + 2.5 * self._smooth_level)
        # 左耳外轮廓 + 粉色内耳
        c.create_polygon(
            cx - r * 0.72, cy - r * 0.15,
            cx - r * 0.85, cy - r * 0.95 - ear_lift,
            cx - r * 0.18, cy - r * 0.62,
            fill="#D97706", outline="#92400E", width=1.2, smooth=True,
        )
        c.create_polygon(
            cx - r * 0.65, cy - r * 0.25,
            cx - r * 0.74, cy - r * 0.78 - ear_lift * 0.8,
            cx - r * 0.30, cy - r * 0.56,
            fill="#FDBA74", outline="", smooth=True,
        )
        # 右耳外轮廓 + 粉色内耳
        c.create_polygon(
            cx + r * 0.72, cy - r * 0.15,
            cx + r * 0.85, cy - r * 0.95 - ear_lift,
            cx + r * 0.18, cy - r * 0.62,
            fill="#D97706", outline="#92400E", width=1.2, smooth=True,
        )
        c.create_polygon(
            cx + r * 0.65, cy - r * 0.25,
            cx + r * 0.74, cy - r * 0.78 - ear_lift * 0.8,
            cx + r * 0.30, cy - r * 0.56,
            fill="#FDBA74", outline="", smooth=True,
        )

        # 小狗毛茸茸暖橘色头部
        c.create_oval(
            cx - r * 0.82, cy - r * 0.72,
            cx + r * 0.82, cy + r * 0.82,
            fill="#F59E0B", outline="#B45309", width=1.2,
        )
        # 柴犬标志性奶油白下半脸 + 脸颊
        c.create_oval(
            cx - r * 0.68, cy - r * 0.08,
            cx + r * 0.68, cy + r * 0.80,
            fill="#FEF3C7", outline="",
        )
        # 可爱浅黄豆豆眉
        c.create_oval(cx - r * 0.38, cy - r * 0.36, cx - r * 0.18, cy - r * 0.22, fill="#FEF3C7", outline="")
        c.create_oval(cx + r * 0.18, cy - r * 0.36, cx + r * 0.38, cy - r * 0.22, fill="#FEF3C7", outline="")

        # 腮红
        c.create_oval(cx - r * 0.58, cy + r * 0.08, cx - r * 0.36, cy + r * 0.24, fill="#FDA4AF", outline="")
        c.create_oval(cx + r * 0.36, cy + r * 0.08, cx + r * 0.58, cy + r * 0.24, fill="#FDA4AF", outline="")

        # 眼睛
        ey = cy - r * 0.06
        edx = r * 0.30
        if mode == "sleep":
            # 闭眼熟睡弧线 + 飘浮 zZ
            c.create_arc(cx - edx - 4, ey - 2, cx - edx + 4, ey + 4, start=190, extent=160, style="arc", outline="#1F2937", width=2)
            c.create_arc(cx + edx - 4, ey - 2, cx + edx + 4, ey + 4, start=190, extent=160, style="arc", outline="#1F2937", width=2)
            if self._wake_enabled:
                z_off = 3 * math.sin(t * 0.5)
                c.create_text(
                    cx + r * 0.72, cy - r * 0.70 + z_off,
                    text="zZ", fill="#38BDF8", font=("Segoe UI", 8, "bold"),
                )
        elif mode == "listening":
            # 睁大水灵灵大黑眼 + 白色高光点
            er = 3.8 + 0.8 * self._smooth_level
            c.create_oval(cx - edx - er, ey - er, cx - edx + er, ey + er, fill="#111827", outline="")
            c.create_oval(cx + edx - er, ey - er, cx + edx + er, ey + er, fill="#111827", outline="")
            c.create_oval(cx - edx - 1.5, ey - 2.2, cx - edx + 0.5, ey - 0.2, fill="white", outline="")
            c.create_oval(cx + edx - 1.5, ey - 2.2, cx + edx + 0.5, ey - 0.2, fill="white", outline="")
        elif mode == "thinking":
            # 眼珠左右思考晃动
            shift = 2.0 * math.sin(t * 2.4)
            c.create_oval(cx - edx - 3.5 + shift, ey - 3.5, cx - edx + 3.5 + shift, ey + 3.5, fill="#111827", outline="")
            c.create_oval(cx + edx - 3.5 + shift, ey - 3.5, cx + edx + 3.5 + shift, ey + 3.5, fill="#111827", outline="")
        else:
            # 开心完成笑眼 (^ ^)
            c.create_arc(cx - edx - 4.5, ey - 3, cx - edx + 4.5, ey + 4, start=15, extent=150, style="arc", outline="#111827", width=2.2)
            c.create_arc(cx + edx - 4.5, ey - 3, cx + edx + 4.5, ey + 4, start=15, extent=150, style="arc", outline="#111827", width=2.2)

        # 小黑鼻子
        ny = cy + r * 0.16
        c.create_oval(cx - 4.0, ny - 2.8, cx + 4.0, ny + 2.8, fill="#1F2937", outline="")

        # 嘴巴 + 聆听/开心时露出萌萌粉红小舌头
        my = ny + 4.5
        c.create_arc(cx - 7, my - 3, cx, my + 4, start=200, extent=140, style="arc", outline="#1F2937", width=1.6)
        c.create_arc(cx, my - 3, cx + 7, my + 4, start=200, extent=140, style="arc", outline="#1F2937", width=1.6)
        if mode in ("listening", "result"):
            tongue_h = 4.5 + (3.0 * self._smooth_level if mode == "listening" else 1.5)
            c.create_oval(cx - 3.2, my + 1, cx + 3.2, my + 1 + tongue_h, fill="#FB7185", outline="")

    def _draw_wave_bars(self, x0: float, y_mid: float) -> None:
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
            self._draw_puppy_avatar(self.BALL_W / 2, self.BALL_H / 2 + 3, 25, "sleep")
            return

        # 展开态暗黑圆角卡片
        self._draw_rounded_rect(
            4, 4, self.CARD_W - 4, self.CARD_H - 4, r=24,
            fill="#0F172A", outline="#334155", width=1.5,
        )
        self._draw_puppy_avatar(56, self.CARD_H / 2 + 3, 27, self._state)

        self.canvas.create_text(
            104, 26,
            text=self._status_text,
            anchor="w",
            fill="#94A3B8",
            font=("Microsoft YaHei UI", 9, "bold"),
        )

        if self._state == "listening":
            self._draw_wave_bars(318, 26)

        display = self._live_text.strip()
        if len(display) > 68:
            display = "…" + display[-67:]
        text_color = "#F8FAFC" if self._state != "result" else "#A7F3D0"
        self.canvas.create_text(
            104, 50,
            text=display,
            anchor="nw",
            width=self.CARD_W - 122,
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
