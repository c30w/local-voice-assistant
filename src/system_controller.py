"""Windows 系统与应用窗口控制器（打开软件、切换窗口、窗口管理）"""
from __future__ import annotations

import logging
import os
import subprocess
from typing import Any

import win32con
import win32gui
from pynput.keyboard import Controller, Key

logger = logging.getLogger("voice_assistant.system")

# 常见软件中英文别名映射（用于窗口标题模糊匹配）
WINDOW_ALIASES: dict[str, list[str]] = {
    "微信": ["微信", "wechat"],
    "浏览器": ["chrome", "edge", "firefox", "浏览器"],
    "谷歌浏览器": ["chrome", "google chrome"],
    "edge": ["edge", "microsoft edge"],
    "终端": ["powershell", "terminal", "cmd", "windows terminal", "终端"],
    "命令行": ["powershell", "terminal", "cmd"],
    "记事本": ["记事本", "notepad"],
    "vscode": ["visual studio code", "vscode"],
    "资源管理器": ["文件资源管理器", "explorer"],
    "设置": ["设置", "settings"],
    "音乐": ["网易云音乐", "qq音乐", "spotify", "music"],
    "钉钉": ["钉钉", "dingtalk"],
    "飞书": ["飞书", "feishu", "lark"],
}


class SystemController:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.apps: dict[str, str] = {
            k.lower(): v for k, v in (cfg.get("apps") or {}).items()
        }
        self.kb = Controller()

    def open_app(self, name: str) -> bool:
        key = name.strip().lower()
        target = self.apps.get(key)
        if not target:
            # 模糊匹配配置的 apps 键名
            for k, v in self.apps.items():
                if k in key or key in k:
                    target = v
                    break

        if not target:
            target = name.strip()

        logger.info("尝试打开应用: %r -> %r", name, target)
        try:
            if target.endswith(":"):
                os.startfile(target)
                return True
            subprocess.Popen(
                ["cmd", "/c", "start", "", target],
                shell=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return True
        except Exception as e:
            logger.error("打开应用失败 (%s): %s", target, e)
            return False

    def _list_visible_windows(self) -> list[tuple[int, str]]:
        windows: list[tuple[int, str]] = []

        def enum_cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                if title:
                    windows.append((hwnd, title))

        win32gui.EnumWindows(enum_cb, None)
        return windows

    def switch_window(self, query: str) -> bool:
        q = query.strip().lower()
        if not q:
            return False

        candidates = [q]
        for alias_k, alias_vals in WINDOW_ALIASES.items():
            if alias_k in q or q in alias_k:
                candidates.extend(alias_vals)

        windows = self._list_visible_windows()
        matched_hwnd = None
        matched_title = ""
        for hwnd, title in windows:
            tl = title.lower()
            if any(c in tl for c in candidates):
                matched_hwnd = hwnd
                matched_title = title
                break

        if not matched_hwnd:
            logger.info("未找到匹配窗口: %r", query)
            return False

        logger.info("切换至窗口: %r (hwnd=%s)", matched_title, matched_hwnd)
        try:
            if win32gui.IsIconic(matched_hwnd):
                win32gui.ShowWindow(matched_hwnd, win32con.SW_RESTORE)
            # 发送无害 Alt 键绕过 Windows SetForegroundWindow 前台锁限制
            self.kb.press(Key.alt)
            self.kb.release(Key.alt)
            win32gui.SetForegroundWindow(matched_hwnd)
            return True
        except Exception as e:
            logger.error("切换窗口失败: %s", e)
            return False

    def minimize_active(self) -> None:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)

    def maximize_active(self) -> None:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)

    def close_active(self) -> None:
        self.kb.press(Key.alt)
        self.kb.press(Key.f4)
        self.kb.release(Key.f4)
        self.kb.release(Key.alt)

    def show_desktop(self) -> None:
        self.kb.press(Key.cmd)
        self.kb.press("d")
        self.kb.release("d")
        self.kb.release(Key.cmd)
