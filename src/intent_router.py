"""分层意图路由器：规则快通道 (0.2s) -> 本地 LLM 自由编辑通道 -> 默认听写上屏"""
from __future__ import annotations

import logging
import re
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

    def handle(self, raw_text: str) -> str:
        """
        执行语音识别结果的路由，返回简短的执行摘要用于日志/状态展示。
        """
        text = raw_text.strip()
        if not text:
            return "空识别结果"

        cmd = self._clean_cmd(text)

        # ==================== 第 1 层：系统与快捷编辑快通道 ====================
        if cmd in ("撤回", "撤销", "撤销上一步"):
            self.text_ctrl.undo()
            return "快捷指令: 撤销 (Ctrl+Z)"

        if cmd in ("删除上一句", "删掉上一句", "撤回上一句", "删掉刚才那句"):
            if self.text_ctrl.delete_last_utterance():
                return "快捷指令: 删除上一句"
            self.text_ctrl.undo()
            return "快捷指令: 退回撤销"

        if cmd in ("清空", "全部删除", "清空输入框", "全删了"):
            self.text_ctrl.clear_all()
            return "快捷指令: 清空输入框"

        if cmd in ("全选", "全部选中"):
            self.text_ctrl.select_all()
            return "快捷指令: 全选"

        if cmd in ("换行", "回车", "发送"):
            self.text_ctrl.press_enter()
            return f"快捷指令: {cmd}"

        if cmd in ("最小化", "最小化窗口", "最小化当前窗口"):
            self.sys_ctrl.minimize_active()
            return "窗口指令: 最小化"

        if cmd in ("最大化", "最大化窗口", "最大化当前窗口"):
            self.sys_ctrl.maximize_active()
            return "窗口指令: 最大化"

        if cmd in ("关闭窗口", "关闭当前窗口"):
            self.sys_ctrl.close_active()
            return "窗口指令: 关闭当前窗口"

        if cmd in ("显示桌面", "返回桌面", "回到桌面"):
            self.sys_ctrl.show_desktop()
            return "窗口指令: 显示桌面"

        m_open = re.match(r"^(?:请|帮我)?(?:打开|启动)(.+)$", cmd)
        if m_open:
            app_name = m_open.group(1).strip()
            if app_name:
                ok = self.sys_ctrl.open_app(app_name)
                return f"打开应用: {app_name} ({'成功' if ok else '失败'})"

        m_switch = re.match(r"^(?:请|帮我)?(?:切换到|切换|切到|转到)(.+)$", cmd)
        if m_switch:
            win_name = m_switch.group(1).strip()
            if win_name:
                ok = self.sys_ctrl.switch_window(win_name)
                return f"切换窗口: {win_name} ({'成功' if ok else '未找到'})"

        # ==================== 第 2 层：本地 LLM 自由文本编辑通道 ====================
        if self.llm_editor.enabled and any(p.match(cmd) for p in LLM_EDIT_PATTERNS):
            logger.info("命中自由文本编辑指令: %r", cmd)
            original, mode = self.text_ctrl.read_focused_text()
            if mode == "empty" or not original.strip():
                logger.warning("当前文本框为空，无法执行编辑指令")
                return "编辑跳过: 当前文本框为空"

            edited = self.llm_editor.edit_text(original, cmd)
            if edited is not None:
                self.text_ctrl.replace_focused_text(edited, mode)
                return f"AI 自由编辑完成 ({mode}): {cmd}"
            logger.warning("本地 Ollama 不可用或编辑失败，忽略本次编辑指令")
            return "AI 编辑失败: 请检查 Ollama 服务是否运行"

        # ==================== 第 3 层：默认高精度听写上屏 ====================
        output = text
        if self.strip_trailing_period and output.endswith("。"):
            output = output[:-1]
        self.text_ctrl.paste_text(output, remember=True)
        return f"语音上屏: {output}"
