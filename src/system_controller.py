"""Windows 系统与应用窗口控制器（按前台软件自动适配快捷键、应用内操控、防误弹窗）"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pyperclip
import win32api
import win32con
import win32gui
import win32process
from pynput.keyboard import Controller, Key

logger = logging.getLogger("voice_assistant.system")

WINDOW_ALIASES: dict[str, list[str]] = {
    "antigravity": ["antigravity", "ant gravity", "anti gravity", "ent gravity", "反重力"],
    "微信": ["微信", "wechat"],
    "链信": ["链信", "电信", "练信", "qkpay"],
    "telegram": ["telegram", "电报"],
    "浏览器": ["chrome", "google chrome", "edge", "firefox", "浏览器", "crome"],
    "谷歌浏览器": ["chrome", "google chrome", "crome"],
    "chrome": ["chrome", "google chrome", "crome", "谷歌浏览器"],
    "edge": ["edge", "microsoft edge"],
    "终端": ["powershell", "terminal", "cmd", "windows terminal", "终端"],
    "命令行": ["powershell", "terminal", "cmd"],
    "记事本": ["记事本", "notepad"],
    "vscode": ["visual studio code", "vscode", "code"],
    "资源管理器": ["文件资源管理器", "explorer"],
    "设置": ["设置", "settings"],
    "音乐": ["网易云音乐", "qq音乐", "spotify", "music"],
    "钉钉": ["钉钉", "dingtalk"],
    "飞书": ["飞书", "feishu", "lark"],
}

NOISE_WORDS_RE = re.compile(
    r"(在后台的|已经打开的|后台的|刚才那个|刚才的|那个|这个|一下|软件|程序|应用|窗口|客户端)"
)

SPECIAL_KEYS = {
    "ctrl": Key.ctrl,
    "alt": Key.alt,
    "shift": Key.shift,
    "cmd": Key.cmd,
    "win": Key.cmd,
    "enter": Key.enter,
    "return": Key.enter,
    "tab": Key.tab,
    "esc": Key.esc,
    "space": Key.space,
    "backspace": Key.backspace,
    "delete": Key.delete,
    "left": Key.left,
    "right": Key.right,
    "up": Key.up,
    "down": Key.down,
    "page_up": Key.page_up,
    "page_down": Key.page_down,
    "home": Key.home,
    "end": Key.end,
    "f1": Key.f1, "f2": Key.f2, "f3": Key.f3, "f4": Key.f4,
    "f5": Key.f5, "f6": Key.f6, "f7": Key.f7, "f8": Key.f8,
    "f9": Key.f9, "f10": Key.f10, "f11": Key.f11, "f12": Key.f12,
}


def _normalize(text: str) -> str:
    s = NOISE_WORDS_RE.sub("", text.strip().lower())
    s = re.sub(r"[\s\-_]+", "", s)
    return s


class SystemController:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.apps: dict[str, str] = {
            k.lower(): v for k, v in (cfg.get("apps") or {}).items()
        }
        self.app_profiles: dict[str, dict[str, Any]] = cfg.get("app_profiles") or {}
        self.kb = Controller()
        self._shortcut_index: dict[str, Path] = self._build_start_menu_index()

    def _build_start_menu_index(self) -> dict[str, Path]:
        index: dict[str, Path] = {}
        roots = [
            Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
            Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        ]
        for root in roots:
            if not root.exists():
                continue
            for lnk in root.rglob("*.lnk"):
                stem = lnk.stem.lower()
                compact = re.sub(r"[\s\-_]+", "", stem)
                index[stem] = lnk
                index[compact] = lnk
        return index

    # ==================== 前台软件感知与应用内快捷键适配 ====================
    def get_foreground_app_info(self) -> tuple[str, str]:
        """返回当前前台窗口的 (进程名小写, 窗口标题)"""
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return "", ""
        title = win32gui.GetWindowText(hwnd).strip()
        proc_name = ""
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid:
                hproc = win32api.OpenProcess(
                    win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
                )
                try:
                    exe_path = win32process.GetModuleFileNameEx(hproc, 0)
                    proc_name = Path(exe_path).stem.lower()
                finally:
                    win32api.CloseHandle(hproc)
        except Exception:
            pass
        return proc_name, title

    def get_active_app_profile(self) -> tuple[str, dict[str, Any]]:
        """根据当前前台进程名/窗口标题自动匹配对应的快捷键配置"""
        proc, title = self.get_foreground_app_info()
        haystack = f"{proc} {title}".lower()
        default_prof = self.app_profiles.get("default", {"send_key": "enter", "newline_key": "shift+enter", "search_key": "ctrl+f"})

        for prof_name, prof in self.app_profiles.items():
            if prof_name == "default" or not isinstance(prof, dict):
                continue
            matches = prof.get("match") or []
            if any(str(m).lower() in haystack for m in matches):
                merged = dict(default_prof)
                merged.update(prof)
                return prof_name, merged
        return (proc or "default"), dict(default_prof)

    def press_combo(self, combo: str) -> None:
        """发送组合键，如 'enter'、'ctrl+enter'、'ctrl+f'、'alt+left'"""
        parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
        keys = [SPECIAL_KEYS.get(p, p) for p in parts]
        for k in keys:
            self.kb.press(k)
        time.sleep(0.04)
        for k in reversed(keys):
            self.kb.release(k)

    def send_message_active_app(self) -> str:
        """按当前前台软件专属的 send_key 发送消息"""
        app_name, prof = self.get_active_app_profile()
        send_key = str(prof.get("send_key", "enter"))
        logger.info("前台应用 [%s] 使用发送键: %s", app_name, send_key)
        self.press_combo(send_key)
        return f"📨 已发送 ({app_name}: {send_key})"

    def newline_active_app(self) -> str:
        app_name, prof = self.get_active_app_profile()
        nl_key = str(prof.get("newline_key", "shift+enter"))
        self.press_combo(nl_key)
        return f"↵ 已换行 ({app_name}: {nl_key})"

    def search_in_active_app(self, query: str) -> str:
        app_name, prof = self.get_active_app_profile()
        search_key = str(prof.get("search_key", "ctrl+f"))
        self.press_combo(search_key)
        time.sleep(0.15)
        if query:
            old = ""
            try:
                old = pyperclip.paste() or ""
                pyperclip.copy(query)
                time.sleep(0.05)
                self.press_combo("ctrl+v")
                time.sleep(0.08)
                self.press_combo("enter")
            finally:
                try:
                    pyperclip.copy(old)
                except Exception:
                    pass
        return f"🔍 已在 {app_name} 中搜索: {query}"

    # ==================== 窗口查找、切换与安全启动 ====================
    def _expand_candidates(self, query: str) -> list[str]:
        raw = query.strip().lower()
        clean = _normalize(query)
        candidates: list[str] = []
        for s in (raw, clean):
            if s and s not in candidates:
                candidates.append(s)

        for alias_k, alias_vals in WINDOW_ALIASES.items():
            norm_vals = [_normalize(v) for v in alias_vals]
            if (
                clean == alias_k
                or clean in norm_vals
                or any(v and (v in clean or clean in v) for v in norm_vals if len(v) >= 2)
            ):
                if alias_k not in candidates:
                    candidates.append(alias_k)
                for v in alias_vals:
                    vl = v.lower()
                    if vl not in candidates:
                        candidates.append(vl)
        return candidates

    def list_visible_windows(self) -> list[tuple[int, str]]:
        windows: list[tuple[int, str]] = []

        def enum_cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                if title and title not in ("Program Manager", "Lucy Overlay"):
                    windows.append((hwnd, title))

        win32gui.EnumWindows(enum_cb, None)
        return windows

    def list_window_titles(self, limit: int = 15) -> list[str]:
        return [title for _, title in self.list_visible_windows()[:limit]]

    def _activate_hwnd(self, hwnd: int) -> bool:
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            self.kb.press(Key.alt)
            self.kb.release(Key.alt)
            win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception as e:
            logger.error("激活窗口失败: %s", e)
            return False

    def switch_window(self, query: str) -> tuple[bool, str]:
        candidates = self._expand_candidates(query)
        if not candidates:
            return False, ""

        windows = self.list_visible_windows()
        for hwnd, title in windows:
            # 剔除类似 C:\WINDOWS\system32\ 的系统路径干扰，避免把 cmd.exe 误匹配成 "windows"
            tl_clean = re.sub(r"[a-z]:\\windows\\system32\\", "", title.lower())
            tl_compact = re.sub(r"[\s\-_]+", "", tl_clean)
            if any(c in tl_clean or c in tl_compact for c in candidates if len(c) >= 2):
                logger.info("切换至窗口: %r (hwnd=%s)", title, hwnd)
                ok = self._activate_hwnd(hwnd)
                return ok, title

        logger.info("未找到匹配窗口: %r (candidates=%s)", query, candidates)
        return False, ""

    def switch_previous_window(self) -> None:
        self.press_combo("alt+tab")

    def open_app(self, name: str) -> tuple[bool, str]:
        ok, win_title = self.switch_window(name)
        if ok:
            return True, f"已切到后台窗口: {win_title}"

        candidates = self._expand_candidates(name)

        target: str | None = None
        for c in candidates:
            if c in self.apps:
                target = self.apps[c]
                break
        if not target:
            for k, v in self.apps.items():
                if any(c in k or k in c for c in candidates if len(c) >= 2):
                    target = v
                    break

        if target:
            try:
                if target.endswith(":"):
                    os.startfile(target)
                    return True, f"已打开 {target}"
                if Path(target).exists() or shutil.which(target):
                    subprocess.Popen(
                        [target],
                        shell=False,
                        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                    )
                    return True, f"已启动 {target}"
                candidates.insert(0, target.lower())
            except Exception as e:
                logger.error("按配置启动失败 (%s): %s", target, e)

        for c in candidates:
            if len(c) < 2:
                continue
            if c in self._shortcut_index:
                lnk = self._shortcut_index[c]
                os.startfile(str(lnk))
                return True, f"已启动 {lnk.stem}"
        for c in candidates:
            if len(c) < 2:
                continue
            for stem, lnk in self._shortcut_index.items():
                if c in stem:
                    os.startfile(str(lnk))
                    return True, f"已启动 {lnk.stem}"

        for c in candidates:
            exe = shutil.which(c)
            if exe:
                subprocess.Popen(
                    [exe],
                    shell=False,
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                )
                return True, f"已启动 {Path(exe).stem}"

        logger.info("安全拒绝启动未知应用（防弹窗）: %r", name)
        return False, f"未找到应用或窗口: {name}"

    def minimize_active(self) -> None:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)

    def maximize_active(self) -> None:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)

    def open_start_menu(self) -> None:
        """按 Windows 键打开开始菜单"""
        self.kb.press(Key.cmd)
        time.sleep(0.04)
        self.kb.release(Key.cmd)

    def close_active(self) -> tuple[bool, str]:
        """关闭当前前台窗口，但内置自保护：绝不允许误关 Lucy 自身或其控制台窗口"""
        hwnd = win32gui.GetForegroundWindow()
        proc, title = self.get_foreground_app_info()
        title_l = title.lower()
        if (
            proc in ("python", "pythonw")
            or "lucy" in title_l
            or "local-voice-assistant" in title_l
            or (proc == "cmd" and ("start.bat" in title_l or "main.py" in title_l or title_l.endswith("cmd.exe")))
        ):
            logger.warning("自保护拦截：拒绝关闭 Lucy 自身或控制台窗口 (%s / %r)", proc, title)
            return False, "🛡️ 已拦截：不能关闭 Lucy 自身窗口"
        self.press_combo("alt+f4")
        return True, f"已关闭窗口 ({title or proc})"

    def show_desktop(self) -> None:
        self.press_combo("win+d")
