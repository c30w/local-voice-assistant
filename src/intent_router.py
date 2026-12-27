"""分层意图路由器：规则快通道 (0.2s) -> 本地 LLM 多步动作规划 & 自由编辑 -> 默认听写上屏"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from src.llm_editor import LocalLLMEditor
from src.system_controller import SystemController
from src.text_controller import TextController

logger = logging.getLogger("voice_assistant.router")

# 明确指向“修改已有文本框内容”的语音指令模式
LLM_EDIT_PATTERNS = [
    re.compile(r"^(请|帮我)?(删除|删掉|去掉|移除|擦掉)(前面|刚才|上面|里面|这里|所有|最后).+"),
    re.compile(r"^(请|帮我)?把.+(删掉|删除|去掉|改成|换成|替换为|改一下|润色|翻译|缩短|精简|扩写|总结).*"),
    re.compile(r"^(请|帮我)?(润色一下|改正式一点|改口语一点|改得更简洁|翻译成英文|翻译成中文|总结一下|纠错|修正错别字).*"),
    re.compile(r"^(请|帮我)?在.+(前面|后面|开头|结尾)(加上|添加|插入).+"),
]

# 明显带有桌面操控意图（含复合口语指令）的线索词
CONTROL_HINT_RE = re.compile(
    r"(打开|启动|切换|切到|切回|转到|关闭|关掉|最小化|最大化|显示桌面|回到桌面|弹窗|窗口|上一个应用|上一个窗口)"
)


class IntentRouter:
    def __init__(
        self,
        cfg: dict[str, Any],
        text_ctrl: TextController,
        sys_ctrl: SystemController,
        llm_editor: LocalLLMEditor,
    ) -> None:
        self.cfg = cfg
        self.text_ctrl = text_ctrl
        self.sys_ctrl = sys_ctrl
        self.llm_editor = llm_editor
        self.strip_trailing_period = bool(
            cfg.get("general", {}).get("strip_trailing_period", False)
        )

    def _clean_cmd(self, text: str) -> str:
        return re.sub(r"[，。！？、,.!?\s]+$", "", text.strip())

    def _run_llm_text_edit(self, instruction: str) -> str:
        original, mode = self.text_ctrl.read_focused_text()
        if mode == "empty" or not original.strip():
            logger.warning("当前文本框为空，无法执行编辑指令")
            return "⚠️ 当前文本框为空，无法编辑"

        edited = self.llm_editor.edit_text(original, instruction)
        if edited is not None:
            self.text_ctrl.replace_focused_text(edited, mode)
            return f"✏️ AI 已改写文本: {instruction}"
        return "⚠️ 本地 Ollama 不可用，编辑失败"

    def _execute_planned_actions(self, actions: list[dict[str, Any]], raw_text: str) -> str | None:
        results: list[str] = []
        for idx, act in enumerate(actions):
            if not isinstance(act, dict):
                continue
            atype = str(act.get("action", "")).strip().lower()
            target = str(act.get("target", "")).strip()

            if atype == "dictate":
                return None  # 回退普通上屏

            if idx > 0:
                time.sleep(0.25)

            if atype == "close_window":
                self.sys_ctrl.close_active()
                results.append("已关闭窗口")
            elif atype == "switch_prev":
                self.sys_ctrl.switch_previous_window()
                results.append("已切至上一个应用")
            elif atype == "minimize":
                self.sys_ctrl.minimize_active()
                results.append("已最小化")
            elif atype == "maximize":
                self.sys_ctrl.maximize_active()
                results.append("已最大化")
            elif atype == "show_desktop":
                self.sys_ctrl.show_desktop()
                results.append("已显示桌面")
            elif atype == "switch_window" and target:
                ok, title = self.sys_ctrl.switch_window(target)
                results.append(f"切至 {title}" if ok else f"未找到窗口 {target}")
            elif atype == "open_app" and target:
                ok, msg = self.sys_ctrl.open_app(target)
                results.append(msg)
            elif atype == "edit_text":
                instr = str(act.get("instruction") or raw_text)
                results.append(self._run_llm_text_edit(instr))

        if results:
            return "✅ " + " → ".join(results)
        return None

    def handle(self, raw_text: str, mode: str = "dictation") -> str:
        """
        执行语音识别结果的路由，返回简短的执行摘要用于悬浮窗与日志展示。
        mode:
          - "assistant": 通过语音唤醒（你好露西 / Hey Lucy）触发，优先理解复合电脑操控指令
          - "dictation": 通过快捷键触发，专注极速听写与文本框编辑
        """
        text = raw_text.strip()
        if not text:
            return "未检测到有效语音"

        cmd = self._clean_cmd(text)

        # ==================== 第 1 层：单步快捷指令快通道 (0.1s) ====================
        if cmd in ("撤回", "撤销", "撤销上一步"):
            self.text_ctrl.undo()
            return "↩️ 已撤销 (Ctrl+Z)"

        if cmd in ("删除上一句", "删掉上一句", "撤回上一句", "删掉刚才那句"):
            if self.text_ctrl.delete_last_utterance():
                return "⌫ 已删除上一句"
            self.text_ctrl.undo()
            return "↩️ 已撤销上一步"

        if cmd in ("清空", "全部删除", "清空输入框", "全删了"):
            self.text_ctrl.clear_all()
            return "🗑️ 已清空输入框"

        if cmd in ("全选", "全部选中"):
            self.text_ctrl.select_all()
            return "☑️ 已全选"

        if cmd in ("换行", "回车", "发送"):
            self.text_ctrl.press_enter()
            return f"↵ 已执行: {cmd}"

        if re.match(r"^(请|帮我)?(切换到|切换|切到|切回)?(上一个应用|上一个窗口|刚才的应用|刚才的窗口)$", cmd):
            self.sys_ctrl.switch_previous_window()
            return "🔀 已切换到上一个应用"

        if re.match(r"^(请|帮我)?(最小化|最小化窗口|最小化当前窗口)$", cmd):
            self.sys_ctrl.minimize_active()
            return "➖ 已最小化当前窗口"

        if re.match(r"^(请|帮我)?(最大化|最大化窗口|最大化当前窗口)$", cmd):
            self.sys_ctrl.maximize_active()
            return "⬜ 已最大化当前窗口"

        if re.match(r"^(请|帮我)?(关闭|关掉)(当前|这个|刚才这个|刚才那个)?(窗口|弹窗|页面)$", cmd):
            self.sys_ctrl.close_active()
            return "❌ 已关闭当前窗口/弹窗"

        if cmd in ("显示桌面", "返回桌面", "回到桌面"):
            self.sys_ctrl.show_desktop()
            return "🖥️ 已显示桌面"

        # 仅对“不含逗号/复合子句”的单一打开/切换指令走快通道；复合句交由第 2 层 LLM 拆解
        is_compound = bool(re.search(r"[，,、]|然后|再把|并且|接着", cmd))

        if not is_compound:
            m_open = re.match(r"^(?:请|帮我)?(?:打开|启动)(.+)$", cmd)
            if m_open:
                app_name = m_open.group(1).strip()
                if app_name:
                    ok, msg = self.sys_ctrl.open_app(app_name)
                    return ("🚀 " if ok else "⚠️ ") + msg

            m_switch = re.match(r"^(?:请|帮我)?(?:切换到|切换|切到|切回|转到)(.+)$", cmd)
            if m_switch:
                win_name = m_switch.group(1).strip()
                if win_name:
                    ok, title = self.sys_ctrl.switch_window(win_name)
                    return f"🔀 已切换至: {title}" if ok else f"⚠️ 未找到窗口: {win_name}"

        # ==================== 第 2 层：本地 LLM 自由文本编辑 & 复合动作规划 ====================
        if self.llm_editor.enabled and any(p.match(cmd) for p in LLM_EDIT_PATTERNS):
            logger.info("命中自由文本编辑指令: %r", cmd)
            return self._run_llm_text_edit(cmd)

        # 命中复合/口语化桌面操控线索（例如“关闭刚才这个弹窗，打开已经打开的那个浏览器”）
        if self.llm_editor.enabled and (is_compound or mode == "assistant") and CONTROL_HINT_RE.search(cmd):
            logger.info("进入本地 Ollama 复合指令规划: %r", cmd)
            windows = self.sys_ctrl.list_window_titles()
            actions = self.llm_editor.plan_actions(cmd, windows)
            if actions:
                planned_res = self._execute_planned_actions(actions, raw_text)
                if planned_res is not None:
                    return planned_res

        # ==================== 第 3 层：默认高精度无过滤听写上屏 ====================
        output = text
        if self.strip_trailing_period and output.endswith("。"):
            output = output[:-1]
        self.text_ctrl.paste_text(output, remember=True)
        return f"✍️ 已上屏: {output}"
