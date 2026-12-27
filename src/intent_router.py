"""分层意图路由器 v2.1：持续对话休眠 + 按软件适配发送键 + 正文剥离发送 + 应用内操控 + 本地 LLM 规划"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Tuple

from src.llm_editor import LocalLLMEditor
from src.speech_profile import AdaptiveSpeechProfile
from src.system_controller import SystemController
from src.text_controller import TextController

logger = logging.getLogger("voice_assistant.router")

# 休眠口令
SLEEP_RE = re.compile(
    r"^(好的|行|可以)?(休眠|退下|休息吧|休息|结束|结束录音|停止聆听|停止录音|闭嘴|暂停|不用了|没了|好了)$"
)

# 纯发送消息快通道（同时支持“把这条消息发出去”和“发送这条消息”两种语序）
SEND_ONLY_RE = re.compile(
    r"^(?:请|帮我|给我)?(?:"
    r"(?:把)?(?:刚才输入的|刚才的|这条|这段|当前|这个|上面这条|上面这段)*(?:消息|信息|内容|文字|话)?(?:直接)?(?:发送|发出去|发送出去)"
    r"|(?:直接)?(?:发送|发出去)(?:刚才输入的|刚才的|这条|这段|当前|这个|上面这条|上面这段)*(?:消息|信息|内容|文字|话)"
    r")$"
)

# 剥离提示词、只发送正文快通道（0.1s 精准提取，覆盖常见中文口语）
TYPE_AND_SEND_PATTERNS = [
    re.compile(r"^(?:请|帮我|给我)?(?:回一个|回复一个|回复|回|发一个|发一条|发送一条|发送)(?:消息|信息)?[，,\s]*(?:消息的|信息)?(?:原*文|内容|正文)(?:是|为)[：:，,\s]*(.+)$"),
    re.compile(r"^(?:请|帮我|给我)?(?:只)?(?:发送|输入并发送|发)(?:正文|内容)[：:，,\s]*(.+)$"),
    re.compile(r"^(?:请|帮我|给我)?(?:回一个|回复|发一个|发一条)(?:消息|信息)?(?:说|内容是)[：:，,\s]*(.+)$"),
]

# 明确指向“修改已有文本框内容”的语音指令模式
LLM_EDIT_PATTERNS = [
    re.compile(r"^(请|帮我)?(删除|删掉|去掉|移除|擦掉)(前面|刚才|上面|里面|这里|所有|最后).+"),
    re.compile(r"^(请|帮我)?把.+(删掉|删除|去掉|改成|换成|替换为|改一下|润色|翻译|缩短|精简|扩写|总结).*"),
    re.compile(r"^(请|帮我)?(润色一下|改正式一点|改口语一点|改得更简洁|翻译成英文|翻译成中文|总结一下|纠错|修正错别字).*"),
    re.compile(r"^(请|帮我)?在.+(前面|后面|开头|结尾)(加上|添加|插入).+"),
]

# 明显带有桌面/应用内操控或发消息意图的线索词
CONTROL_HINT_RE = re.compile(
    r"(打开|启动|切换|切到|切回|转到|关闭|关掉|最小化|最大化|显示桌面|回到桌面|弹窗|窗口|上一个应用|上一个窗口|"
    r"发送|发出去|回一个消息|发一条消息|回复消息|只发正文|搜索|搜一下|新建标签|关闭标签|刷新|翻页|后退|保存)"
)

APP_SHORTCUT_MAP = {
    "new_tab": ("ctrl+t", "新建标签页"),
    "close_tab": ("ctrl+w", "关闭标签页"),
    "refresh": ("f5", "刷新页面"),
    "back": ("alt+left", "返回上一页"),
    "page_down": ("page_down", "向下翻页"),
    "page_up": ("page_up", "向上翻页"),
    "save": ("ctrl+s", "保存"),
    "copy": ("ctrl+c", "复制"),
    "paste": ("ctrl+v", "粘贴"),
}


class IntentRouter:
    def __init__(
        self,
        cfg: dict[str, Any],
        text_ctrl: TextController,
        sys_ctrl: SystemController,
        llm_editor: LocalLLMEditor,
        speech_profile: AdaptiveSpeechProfile,
    ) -> None:
        self.cfg = cfg
        self.text_ctrl = text_ctrl
        self.sys_ctrl = sys_ctrl
        self.llm_editor = llm_editor
        self.profile = speech_profile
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

    def _type_and_send(self, content: str) -> str:
        clean_body = self.profile.polish_punctuation(
            content, strip_period=self.strip_trailing_period
        )
        if not clean_body:
            return "⚠️ 未提取到有效正文"
        self.text_ctrl.paste_text(clean_body, remember=True)
        time.sleep(0.10)
        send_res = self.sys_ctrl.send_message_active_app()
        return f"📨 已发正文「{clean_body}」 ({send_res})"

    def _execute_planned_actions(
        self, actions: list[dict[str, Any]], raw_text: str
    ) -> Tuple[str | None, bool]:
        results: list[str] = []
        should_sleep = False
        for idx, act in enumerate(actions):
            if not isinstance(act, dict):
                continue
            atype = str(act.get("action", "")).strip().lower()
            target = str(act.get("target", "")).strip()
            content = str(act.get("content", "")).strip()

            if atype == "dictate":
                return None, False

            if idx > 0:
                time.sleep(0.22)

            if atype == "sleep":
                should_sleep = True
                results.append("进入休眠")
            elif atype == "send_message":
                results.append(self.sys_ctrl.send_message_active_app())
            elif atype == "type_and_send" and content:
                results.append(self._type_and_send(content))
            elif atype == "search_in_app" and target:
                results.append(self.sys_ctrl.search_in_active_app(target))
            elif atype == "app_shortcut" and target in APP_SHORTCUT_MAP:
                combo, label = APP_SHORTCUT_MAP[target]
                self.sys_ctrl.press_combo(combo)
                results.append(f"已{label}")
            elif atype == "close_window":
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
            return "✅ " + " → ".join(results), should_sleep
        return None, False

    def handle(
        self,
        raw_text: str,
        mode: str = "dictation",
        is_continuation: bool = False,
    ) -> Tuple[str, bool]:
        """
        返回 (执行摘要, should_sleep)：
          - should_sleep=True 表示用户主动要求 Lucy 休眠
          - should_sleep=False 表示保持持续监听等待下一句
        """
        if self.profile.is_noise_or_wake_echo(raw_text):
            logger.debug("过滤无意义标点或唤醒词回声: %r", raw_text)
            return "", False

        text = raw_text.strip()
        cmd = self._clean_cmd(text)

        # ==================== 0. 休眠口令 ====================
        if SLEEP_RE.match(cmd):
            return "💤 好的，Lucy 先休眠啦", True

        # ==================== 1. 发送消息 & 正文剥离快通道 ====================
        if SEND_ONLY_RE.match(cmd):
            return self.sys_ctrl.send_message_active_app(), False

        for pat in TYPE_AND_SEND_PATTERNS:
            m = pat.match(cmd)
            if m:
                body = m.group(1).strip()
                if body:
                    return self._type_and_send(body), False

        # ==================== 2. 文本与应用内高频快捷指令快通道 ====================
        if cmd in ("撤回", "撤销", "撤销上一步"):
            self.text_ctrl.undo()
            return "↩️ 已撤销 (Ctrl+Z)", False

        if cmd in ("删除上一句", "删掉上一句", "撤回上一句", "删掉刚才那句"):
            if self.text_ctrl.delete_last_utterance():
                return "⌫ 已删除上一句", False
            self.text_ctrl.undo()
            return "↩️ 已撤销上一步", False

        if cmd in ("清空", "全部删除", "清空输入框", "全删了"):
            self.text_ctrl.clear_all()
            return "🗑️ 已清空输入框", False

        if cmd in ("全选", "全部选中"):
            self.text_ctrl.select_all()
            return "☑️ 已全选", False

        if cmd in ("换行", "换一行"):
            return self.sys_ctrl.newline_active_app(), False

        if cmd in ("回车",):
            self.text_ctrl.press_enter()
            return "↵ 已回车", False

        # 应用内常用操作（标签页 / 刷新 / 翻页 / 搜索 / 保存）
        if cmd in ("新建标签页", "新标签页", "打开新标签"):
            self.sys_ctrl.press_combo("ctrl+t")
            return "📑 已新建标签页", False
        if cmd in ("关闭标签页", "关掉标签页", "关闭当前标签"):
            self.sys_ctrl.press_combo("ctrl+w")
            return "📑 已关闭标签页", False
        if cmd in ("刷新", "刷新页面", "重新加载"):
            self.sys_ctrl.press_combo("f5")
            return "🔄 已刷新", False
        if cmd in ("后退", "返回上一页", "上一页"):
            self.sys_ctrl.press_combo("alt+left")
            return "⬅️ 已返回上一页", False
        if cmd in ("向下翻页", "往下翻", "下一页", "向下滚动"):
            self.sys_ctrl.press_combo("page_down")
            return "⬇️ 已向下翻页", False
        if cmd in ("向上翻页", "往上翻", "向上滚动"):
            self.sys_ctrl.press_combo("page_up")
            return "⬆️ 已向上翻页", False
        if cmd in ("保存", "保存文件"):
            self.sys_ctrl.press_combo("ctrl+s")
            return "💾 已保存 (Ctrl+S)", False

        m_search = re.match(r"^(?:请|帮我)?(?:在当前软件里?|在里面)?(?:搜索|搜一下|查找|找一下)(.+)$", cmd)
        if m_search:
            q = m_search.group(1).strip()
            if q:
                return self.sys_ctrl.search_in_active_app(q), False

        # 系统窗口控制快通道
        if re.match(r"^(请|帮我)?(切换到|切换|切到|切回)?(上一个应用|上一个窗口|刚才的应用|刚才的窗口)$", cmd):
            self.sys_ctrl.switch_previous_window()
            return "🔀 已切换到上一个应用", False

        if re.match(r"^(请|帮我)?(最小化|最小化窗口|最小化当前窗口)$", cmd):
            self.sys_ctrl.minimize_active()
            return "➖ 已最小化当前窗口", False

        if re.match(r"^(请|帮我)?(最大化|最大化窗口|最大化当前窗口)$", cmd):
            self.sys_ctrl.maximize_active()
            return "⬜ 已最大化当前窗口", False

        if re.match(r"^(请|帮我)?(关闭|关掉)(当前|这个|刚才这个|刚才那个)?(窗口|弹窗|页面)$", cmd):
            self.sys_ctrl.close_active()
            return "❌ 已关闭当前窗口/弹窗", False

        if cmd in ("显示桌面", "返回桌面", "回到桌面"):
            self.sys_ctrl.show_desktop()
            return "🖥️ 已显示桌面", False

        is_compound = bool(re.search(r"[，,、]|然后|再把|并且|接着", cmd))
        if not is_compound:
            m_open = re.match(r"^(?:请|帮我|给我)?(?:打开|启动)(.+)$", cmd)
            if m_open:
                app_name = m_open.group(1).strip()
                if app_name:
                    ok, msg = self.sys_ctrl.open_app(app_name)
                    return ("🚀 " if ok else "⚠️ ") + msg, False

            m_switch = re.match(r"^(?:请|帮我|给我)?(?:切换到|切换|切到|切回|转到)(.+)$", cmd)
            if m_switch:
                win_name = m_switch.group(1).strip()
                if win_name:
                    ok, title = self.sys_ctrl.switch_window(win_name)
                    return (f"🔀 已切换至: {title}" if ok else f"⚠️ 未找到窗口: {win_name}"), False

        # ==================== 3. 本地 LLM 自由文本编辑 & 多步动作规划 ====================
        if self.llm_editor.enabled and any(p.match(cmd) for p in LLM_EDIT_PATTERNS):
            logger.info("命中自由文本编辑指令: %r", cmd)
            return self._run_llm_text_edit(cmd), False

        if self.llm_editor.enabled and (is_compound or mode == "assistant") and CONTROL_HINT_RE.search(cmd):
            logger.info("进入本地 Ollama 智能指令规划: %r", cmd)
            active_app, _ = self.sys_ctrl.get_active_app_profile()
            windows = self.sys_ctrl.list_window_titles()
            actions = self.llm_editor.plan_actions(cmd, windows, active_app=active_app)
            if actions:
                planned_res, should_sleep = self._execute_planned_actions(actions, raw_text)
                if planned_res is not None:
                    return planned_res, should_sleep

        # ==================== 4. 默认高精度无过滤听写上屏 ====================
        output = self.profile.polish_punctuation(
            text,
            is_continuation=is_continuation,
            strip_period=self.strip_trailing_period,
        )
        if not output:
            return "", False
        self.text_ctrl.paste_text(output, remember=True)
        return f"✍️ 已上屏: {output}", False
