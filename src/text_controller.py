"""跨应用文本框读写与快捷编辑控制器（不依赖任何输入法）"""
from __future__ import annotations

import logging
import time
from typing import Tuple

import pyperclip
from pynput.keyboard import Controller, Key

logger = logging.getLogger("voice_assistant.text")


class TextController:
    def __init__(self) -> None:
        self.kb = Controller()
        self.last_pasted_text: str = ""

    def _hotkey(self, *keys) -> None:
        for k in keys:
            self.kb.press(k)
        time.sleep(0.03)
        for k in reversed(keys):
            self.kb.release(k)

    def _safe_get_clipboard(self) -> str:
        try:
            return pyperclip.paste() or ""
        except Exception:
            return ""

    def _safe_set_clipboard(self, text: str) -> None:
        try:
            pyperclip.copy(text)
        except Exception as e:
            logger.debug("设置剪贴板失败: %s", e)

    def paste_text(self, text: str, remember: bool = True) -> None:
        """备份原剪贴板 -> 写入文本 -> Ctrl+V 上屏 -> 延迟恢复原剪贴板"""
        if not text:
            return
        old_clip = self._safe_get_clipboard()
        self._safe_set_clipboard(text)
        time.sleep(0.05)
        self._hotkey(Key.ctrl, "v")
        if remember:
            self.last_pasted_text = text
        time.sleep(0.12)
        self._safe_set_clipboard(old_clip)

    def delete_last_utterance(self) -> bool:
        """精准退格删除最近一次上屏的内容"""
        if not self.last_pasted_text:
            return False
        count = len(self.last_pasted_text)
        logger.info("删除上一句 (%d 字): %r", count, self.last_pasted_text)
        for _ in range(count):
            self.kb.press(Key.backspace)
            self.kb.release(Key.backspace)
            time.sleep(0.005)
        self.last_pasted_text = ""
        return True

    def undo(self) -> None:
        self._hotkey(Key.ctrl, "z")

    def select_all(self) -> None:
        self._hotkey(Key.ctrl, "a")

    def clear_all(self) -> None:
        """双保险清空输入框：Ctrl+A 后同时发 Backspace 和 Delete，兼容各类 Electron/浏览器输入框"""
        self._hotkey(Key.ctrl, "a")
        time.sleep(0.06)
        self.kb.press(Key.backspace)
        self.kb.release(Key.backspace)
        time.sleep(0.04)
        self.kb.press(Key.delete)
        self.kb.release(Key.delete)
        self.last_pasted_text = ""

    def press_enter(self) -> None:
        self.kb.press(Key.enter)
        self.kb.release(Key.enter)

    def read_focused_text(self) -> Tuple[str, str]:
        """
        静默读取当前文本框内容：
        1. 先尝试 Ctrl+C 读取用户当前选中的文本；
        2. 若未选中任何内容，则 Ctrl+A + Ctrl+C 读取整个文本框内容。
        返回 (text, mode)，其中 mode 为 'selection' | 'all' | 'empty'。
        """
        sentinel = "__LVA_CLIP_SENTINEL_9f3a__"
        old_clip = self._safe_get_clipboard()
        try:
            self._safe_set_clipboard(sentinel)
            time.sleep(0.04)
            self._hotkey(Key.ctrl, "c")
            time.sleep(0.08)
            copied = self._safe_get_clipboard()
            if copied and copied != sentinel:
                return copied, "selection"

            # 无选中文本，则全选读取整个输入框
            self._safe_set_clipboard(sentinel)
            time.sleep(0.03)
            self._hotkey(Key.ctrl, "a")
            time.sleep(0.05)
            self._hotkey(Key.ctrl, "c")
            time.sleep(0.08)
            copied = self._safe_get_clipboard()
            if copied and copied != sentinel:
                return copied, "all"
            return "", "empty"
        finally:
            self._safe_set_clipboard(old_clip)

    def replace_focused_text(self, new_text: str, mode: str) -> None:
        """将 LLM 修改后的文本写回当前选区或整个文本框"""
        if mode == "all":
            self._hotkey(Key.ctrl, "a")
            time.sleep(0.04)
        if not new_text:
            self.kb.press(Key.backspace)
            self.kb.release(Key.backspace)
            self.last_pasted_text = ""
            return
        self.paste_text(new_text, remember=True)
