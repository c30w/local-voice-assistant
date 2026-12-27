"""Windows 系统与应用窗口控制器（智能查找后台窗口、开始菜单索引、防误弹窗）"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import win32con
import win32gui
from pynput.keyboard import Controller, Key

logger = logging.getLogger("voice_assistant.system")

# 常见软件中英文别名 & 语音近音词纠偏表
WINDOW_ALIASES: dict[str, list[str]] = {
    "antigravity": ["antigravity", "ant gravity", "anti gravity", "反重力"],
    "微信": ["微信", "wechat"],
    "链信": ["链信", "电信", "练信"],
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

# 口语中常夹杂的无意义修饰词，清洗后再做应用/窗口匹配
NOISE_WORDS_RE = re.compile(
    r"(在后台的|已经打开的|后台的|刚才那个|刚才的|那个|这个|一下|软件|程序|应用|窗口|客户端)"
)


def _normalize(text: str) -> str:
    s = NOISE_WORDS_RE.sub("", text.strip().lower())
    s = re.sub(r"[\s\-_]+", "", s)
    return s


class SystemController:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.apps: dict[str, str] = {
            k.lower(): v for k, v in (cfg.get("apps") or {}).items()
        }
        self.kb = Controller()
        self._shortcut_index: dict[str, Path] = self._build_start_menu_index()

    def _build_start_menu_index(self) -> dict[str, Path]:
        """扫描 Windows 开始菜单快捷方式（仅启动时扫一次，用于安全精准启动任意已装软件）"""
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
        logger.debug("已索引 %d 条开始菜单快捷方式", len(index))
        return index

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
            # 发送无害 Alt 键绕过 Windows SetForegroundWindow 前台锁限制
            self.kb.press(Key.alt)
            self.kb.release(Key.alt)
            win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception as e:
            logger.error("激活窗口失败: %s", e)
            return False

    def switch_window(self, query: str) -> tuple[bool, str]:
        """模糊匹配已打开的可见窗口并置顶激活，返回 (是否成功, 匹配窗口名)"""
        candidates = self._expand_candidates(query)
        if not candidates:
            return False, ""

        windows = self.list_visible_windows()
        for hwnd, title in windows:
            tl = title.lower()
            tl_compact = re.sub(r"[\s\-_]+", "", tl)
            if any(c in tl or c in tl_compact for c in candidates if len(c) >= 2):
                logger.info("切换至窗口: %r (hwnd=%s)", title, hwnd)
                ok = self._activate_hwnd(hwnd)
                return ok, title

        logger.info("未找到匹配窗口: %r (candidates=%s)", query, candidates)
        return False, ""

    def switch_previous_window(self) -> None:
        """切换到上一个应用 (Alt + Tab)"""
        self.kb.press(Key.alt)
        self.kb.press(Key.tab)
        time.sleep(0.05)
        self.kb.release(Key.tab)
        self.kb.release(Key.alt)

    def open_app(self, name: str) -> tuple[bool, str]:
        """
        安全智能打开应用（绝不盲目 cmd /c start 弹系统报错框）：
        1. 若后台已有匹配窗口，直接切换到前台置顶；
        2. 匹配 config.yaml 的 apps 映射；
        3. 匹配 Windows 开始菜单 .lnk 快捷方式；
        4. 匹配系统 PATH 可执行文件；
        找不到则返回 (False, 提示信息)。
        """
        # 1. 优先切后台已开窗口
        ok, win_title = self.switch_window(name)
        if ok:
            return True, f"已切到后台窗口: {win_title}"

        candidates = self._expand_candidates(name)

        # 2. 查 config.yaml 映射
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
                # 映射名本身也去查一次开始菜单
                candidates.insert(0, target.lower())
            except Exception as e:
                logger.error("按配置启动失败 (%s): %s", target, e)

        # 3. 查开始菜单 .lnk 快捷方式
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

        # 4. 查 PATH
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
