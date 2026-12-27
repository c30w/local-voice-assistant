"""分层意图路由器 v3.1：听写直出零打扰 · 电脑操作先语音来回确认再执行 · 支持多轮纠正闭环"""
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

# 0. 休眠 / 确认 / 取消口令
SLEEP_RE = re.compile(
    r"^(?:好的|行|可以)?(?:休眠|退下|休息吧|休息|结束|结束录音|停止聆听|停止录音|闭嘴|暂停|不用了|没了)$"
)
CONFIRM_RE = re.compile(
    r"^(?:确认|确定|对|对的|是的|是|执行|好|好的|可以|没错|行|没问题|嗯|确认执行|就这么办)$"
)
CANCEL_RE = re.compile(
    r"^(?:取消|不对|不是|算了|不要|别执行|不用|停止|错了|不执行)$"
)

# 1. 清空输入框 & 删除上一句
CLEAR_ALL_RE = re.compile(
    r"^(?:请|帮我|给我)?(?:"
    r"清空|全部删除|清空输入框|全删了|全部删掉"
    r"|把(?:当前|这个)?(?:输入框|文本框)(?:内|里|里面)?的(?:文本|文字|内容|字)?(?:全部|都)?(?:删掉|删除|清空|清除)"
    r")$"
)

DELETE_LAST_RE = re.compile(
    r"^(?:请|帮我|给我)?(?:"
    r"(?:删除|删掉|撤回)(?:上一句|刚才那句|刚才这段|刚这段)"
    r"|把(?:上一句|刚才那句|刚才这段|刚这段|刚那段)(?:话|文字|内容)?(?:删掉|删除|撤回)"
    r")$"
)

# 2. 纯发送消息快通道（兼容把字句与动宾语序）
SEND_ONLY_RE = re.compile(
    r"^(?:请|帮我|给我)?(?:"
    r"(?:把)?(?:刚才输入的|刚才的|这条|这段|当前|这个|上面这条|上面这段)*(?:消息|信息|内容|文字|话)?(?:直接)?(?:发送|发出去|发送出去)"
    r"|(?:直接)?(?:发送|发出去)(?:刚才输入的|刚才的|这条|这段|当前|这个|上面这条|上面这段)*(?:消息|信息|内容|文字|话)"
    r")$"
)

# 3. 剥离提示词、只发送正文快通道
TYPE_AND_SEND_PATTERNS = [
    re.compile(r"^(?:请|帮我|给我)?(?:回一个|回复一个|回复|回|发一个|发一条|发送一条|发送)(?:消息|信息)?[，,\s]*(?:消息的|信息)?(?:原*文|内容|正文)(?:是|为)[：:，,\s]*(.+)$"),
    re.compile(r"^(?:请|帮我|给我)?(?:只)?(?:发送|输入并发送|发)(?:正文|内容)[：:，,\s]*(.+)$"),
    re.compile(r"^(?:请|帮我|给我)?(?:回一个|回复|发一个|发一条)(?:消息|信息)?(?:说|内容是)[：:，,\s]*(.+)$"),
]

# 4. 打开开始菜单 / 按 Windows 键
START_MENU_RE = re.compile(
    r"^(?:请|帮我|给我)?(?:打开|按一下|按)(?:开始菜单|windows键|win键|windows)$",
    re.IGNORECASE,
)

# 5. 自由文本编辑指令（仅短句触发）
LLM_EDIT_PATTERNS = [
    re.compile(r"^(?:请|帮我)?(?:删除|删掉|去掉|移除|擦掉)(?:前面|刚才|上面|里面|这里|所有|最后).+"),
    re.compile(r"^(?:请|帮我)?把.+(?:删掉|删除|去掉|改成|换成|替换为|改一下|润色|翻译|缩短|精简|扩写|总结).*"),
    re.compile(r"^(?:请|帮我)?(?:润色一下|改正式一点|改口语一点|改得更简洁|翻译成英文|翻译成中文|总结一下|纠错|修正错别字).*"),
    re.compile(r"^(?:请|帮我)?在.+(?:前面|后面|开头|结尾)(?:加上|添加|插入).+"),
]

# 6. 严格的显式复合操控前缀（只有明确以指令动词开头且 <= 26 字才允许调 LLM 规划）
EXPLICIT_PLAN_PREFIX_RE = re.compile(
    r"^(?:露西[，,\s]*|请|帮我|给我|先)?(?:打开|启动|切换|切到|切回|关闭|关掉|最小化|最大化|搜索|回一个消息|发一条消息)"
)
EXPLICIT_CLOSE_INTENT_RE = re.compile(r"(?:关闭|关掉).*(?:窗口|弹窗|页面)")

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

        conf = cfg.get("confirmation", {})
        self.confirm_enabled: bool = bool(conf.get("enabled", True))
        self.confirm_window: bool = bool(conf.get("confirm_window_actions", True))
        self.confirm_send: bool = bool(conf.get("confirm_send_actions", True))
        self.confirm_edit: bool = bool(conf.get("confirm_edit_actions", True))

        # 多轮确认状态机
        self.pending_actions: list[dict[str, Any]] = []
        self.pending_desc: str = ""
        self.pending_allow_close: bool = False

    def clear_pending(self) -> None:
        self.pending_actions = []
        self.pending_desc = ""
        self.pending_allow_close = False

    def has_pending(self) -> bool:
        return bool(self.pending_actions)

    def _clean_cmd(self, text: str) -> str:
        return re.sub(r"[，。！？、,.!?\s]+$", "", text.strip())

    def _run_llm_text_edit(self, instruction: str) -> str:
        original, mode = self.text_ctrl.read_focused_text()
        if mode == "empty" or not original.strip():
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

    def _queue_for_confirmation(
        self,
        actions: list[dict[str, Any]],
        confirm_reply: str,
        allow_close: bool = False,
    ) -> Tuple[str, bool, str]:
        self.pending_actions = actions
        self.pending_desc = confirm_reply
        self.pending_allow_close = allow_close
        speak = confirm_reply
        if not speak.endswith(("？", "?", "吗", "吗？")):
            speak = f"{speak}，确认执行吗？"
        return f"❓ 待确认: {confirm_reply}（请说“确认”或“取消”）", False, speak

    def _execute_actions(
        self, actions: list[dict[str, Any]], allow_close: bool
    ) -> Tuple[str, bool, str]:
        results: list[str] = []
        should_sleep = False
        for idx, act in enumerate(actions):
            if not isinstance(act, dict):
                continue
            atype = str(act.get("action", "")).strip().lower()
            target = str(act.get("target", "")).strip()
            content = str(act.get("content", "")).strip()

            if idx > 0:
                time.sleep(0.22)

            if atype == "sleep":
                should_sleep = True
                results.append("进入休眠")
            elif atype == "clear_all":
                self.text_ctrl.clear_all()
                results.append("已清空输入框")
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
            elif atype == "start_menu":
                self.sys_ctrl.open_start_menu()
                results.append("已打开开始菜单")
            elif atype == "close_window":
                if not allow_close:
                    logger.warning("安全拦截：未明确要求关闭窗口，跳过 close_window")
                    continue
                _, msg = self.sys_ctrl.close_active()
                results.append(msg)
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
                if "windows键" in target.lower() or "开始菜单" in target:
                    self.sys_ctrl.open_start_menu()
                    results.append("已打开开始菜单")
                else:
                    ok, msg = self.sys_ctrl.open_app(target)
                    results.append(msg)
            elif atype == "edit_text":
                instr = str(act.get("instruction") or content)
                results.append(self._run_llm_text_edit(instr))

        summary = "✅ " + " → ".join(results) if results else "✅ 已完成"
        speak = "好的，先休眠啦" if should_sleep else "好的，已执行完成"
        return summary, should_sleep, speak

    def _dispatch_action(
        self,
        actions: list[dict[str, Any]],
        confirm_reply: str,
        need_confirm: bool,
        allow_close: bool = False,
    ) -> Tuple[str, bool, str]:
        if self.confirm_enabled and need_confirm:
            return self._queue_for_confirmation(actions, confirm_reply, allow_close=allow_close)
        return self._execute_actions(actions, allow_close=allow_close)

    def handle(
        self,
        raw_text: str,
        mode: str = "dictation",
        is_continuation: bool = False,
    ) -> Tuple[str, bool, str]:
        """
        返回 (悬浮窗展示摘要, should_sleep, 语音播报文本 speak_text)：
          - 听写一段话时 speak_text=""，安静极速上屏；
          - 执行电脑操作时先语音来回确认，确认后再执行。
        """
        if self.profile.is_noise_or_wake_echo(raw_text):
            return "", False, ""

        text = self.profile.apply_replacements(raw_text.strip())
        cmd = self._clean_cmd(text)

        # ==================== 优先处理：处于“等待用户确认”状态 ====================
        if self.pending_actions:
            if CONFIRM_RE.match(cmd):
                acts = list(self.pending_actions)
                allow_close = self.pending_allow_close
                self.clear_pending()
                return self._execute_actions(acts, allow_close=allow_close)

            if CANCEL_RE.match(cmd):
                self.clear_pending()
                return "❎ 已取消本次操作", False, "好的，已取消"

            if SLEEP_RE.match(cmd):
                self.clear_pending()
                return "💤 好的，Lucy 先休眠啦", True, "好的，露西先休眠啦"

            # 用户在确认环节补充或纠正需求（例如“不对，我要打开链信不是浏览器”）
            if self.llm_editor.enabled and len(cmd) <= 30:
                active_app, _ = self.sys_ctrl.get_active_app_profile()
                windows = self.sys_ctrl.list_window_titles()
                prev_ctx = f"原计划说明：{self.pending_desc}\n原动作：{self.pending_actions}"
                plan = self.llm_editor.plan_actions(
                    cmd, windows, active_app=active_app, previous_context=prev_ctx
                )
                new_actions = [a for a in plan.get("actions", []) if a.get("action") != "dictate"]
                if new_actions:
                    reply = plan.get("reply") or "我按你的意思调整好了，确认执行吗？"
                    allow_close = self.pending_allow_close or bool(EXPLICIT_CLOSE_INTENT_RE.search(cmd))
                    return self._queue_for_confirmation(new_actions, reply, allow_close=allow_close)

            # 若用户直接开始说一段长正文，自动取消待确认并回归安全听写
            self.clear_pending()

        # ==================== 0. 休眠口令 ====================
        if SLEEP_RE.match(cmd):
            return "💤 好的，Lucy 先休眠啦", True, "好的，露西先休眠啦"

        # ==================== 1. 超安全无害小快捷操作（直接执行不啰嗦） ====================
        if DELETE_LAST_RE.match(cmd):
            if self.text_ctrl.delete_last_utterance():
                return "⌫ 已删除上一句", False, ""
            self.text_ctrl.undo()
            return "↩️ 已撤销上一步", False, ""

        if cmd in ("撤回", "撤销", "撤销上一步"):
            self.text_ctrl.undo()
            return "↩️ 已撤销 (Ctrl+Z)", False, ""

        if cmd in ("全选", "全部选中"):
            self.text_ctrl.select_all()
            return "☑️ 已全选", False, ""

        if cmd in ("换行", "换一行"):
            return self.sys_ctrl.newline_active_app(), False, ""

        if cmd in ("回车",):
            self.text_ctrl.press_enter()
            return "↵ 已回车", False, ""

        if cmd in ("向下翻页", "往下翻", "下一页", "向下滚动"):
            self.sys_ctrl.press_combo("page_down")
            return "⬇️ 已向下翻页", False, ""
        if cmd in ("向上翻页", "往上翻", "向上滚动"):
            self.sys_ctrl.press_combo("page_up")
            return "⬆️ 已向上翻页", False, ""
        if cmd in ("刷新", "刷新页面", "重新加载"):
            self.sys_ctrl.press_combo("f5")
            return "🔄 已刷新", False, ""
        if cmd in ("后退", "返回上一页", "上一页"):
            self.sys_ctrl.press_combo("alt+left")
            return "⬅️ 已返回上一页", False, ""
        if cmd in ("保存", "保存文件"):
            self.sys_ctrl.press_combo("ctrl+s")
            return "💾 已保存 (Ctrl+S)", False, "已保存"

        # ==================== 2. 需确认的高频电脑/文本操作 ====================
        if CLEAR_ALL_RE.match(cmd):
            return self._dispatch_action(
                [{"action": "clear_all"}],
                "你是想清空当前输入框的全部文字，对吗？",
                need_confirm=self.confirm_edit,
            )

        if SEND_ONLY_RE.match(cmd):
            app_name, _ = self.sys_ctrl.get_active_app_profile()
            return self._dispatch_action(
                [{"action": "send_message"}],
                f"你是想把当前 {app_name} 输入框里的消息发出去，对吗？",
                need_confirm=self.confirm_send,
            )

        for pat in TYPE_AND_SEND_PATTERNS:
            m = pat.match(cmd)
            if m:
                body = m.group(1).strip()
                if body:
                    return self._dispatch_action(
                        [{"action": "type_and_send", "content": body}],
                        f"你是想只发送正文“{body}”，对吗？",
                        need_confirm=self.confirm_send,
                    )

        if START_MENU_RE.match(cmd):
            return self._dispatch_action(
                [{"action": "start_menu"}],
                "你是想打开 Windows 开始菜单，对吗？",
                need_confirm=self.confirm_window,
            )

        if cmd in ("新建标签页", "新标签页", "打开新标签"):
            return self._dispatch_action(
                [{"action": "app_shortcut", "target": "new_tab"}],
                "你是想新建一个标签页，对吗？",
                need_confirm=self.confirm_window,
            )
        if cmd in ("关闭标签页", "关掉标签页", "关闭当前标签"):
            return self._dispatch_action(
                [{"action": "app_shortcut", "target": "close_tab"}],
                "你是想关闭当前标签页，对吗？",
                need_confirm=self.confirm_window,
            )

        if len(cmd) <= 18:
            m_search = re.match(r"^(?:请|帮我)?(?:在当前软件里?|在里面)?(?:搜索|搜一下|查找|找一下)(.+)$", cmd)
            if m_search:
                q = m_search.group(1).strip()
                if q:
                    return self._dispatch_action(
                        [{"action": "search_in_app", "target": q}],
                        f"你是想在当前软件里搜索“{q}”，对吗？",
                        need_confirm=self.confirm_window,
                    )

        if re.match(r"^(?:请|帮我)?(?:切换到|切换|切到|切回)?(?:上一个应用|上一个窗口|刚才的应用|刚才的窗口)$", cmd):
            return self._dispatch_action(
                [{"action": "switch_prev"}],
                "你是想切换到上一个应用窗口，对吗？",
                need_confirm=self.confirm_window,
            )

        if re.match(r"^(?:请|帮我)?(?:最小化|最小化窗口|最小化当前窗口)$", cmd):
            return self._dispatch_action(
                [{"action": "minimize"}],
                "你是想最小化当前窗口，对吗？",
                need_confirm=self.confirm_window,
            )

        if re.match(r"^(?:请|帮我)?(?:最大化|最大化窗口|最大化当前窗口)$", cmd):
            return self._dispatch_action(
                [{"action": "maximize"}],
                "你是想最大化当前窗口，对吗？",
                need_confirm=self.confirm_window,
            )

        if re.match(r"^(?:请|帮我)?(?:关闭|关掉)(?:当前|这个|刚才这个|刚才那个)?(?:窗口|弹窗|页面)$", cmd):
            return self._dispatch_action(
                [{"action": "close_window"}],
                "你是想关闭当前窗口，对吗？",
                need_confirm=True,
                allow_close=True,
            )

        if cmd in ("显示桌面", "返回桌面", "回到桌面"):
            return self._dispatch_action(
                [{"action": "show_desktop"}],
                "你是想返回桌面，对吗？",
                need_confirm=self.confirm_window,
            )

        is_compound = bool(re.search(r"[，,、]|然后|再把|并且|接着", cmd))
        if not is_compound and len(cmd) <= 20:
            m_open = re.match(r"^(?:请|帮我|给我)?(?:打开|启动)(.+)$", cmd)
            if m_open:
                app_name = m_open.group(1).strip()
                if app_name:
                    return self._dispatch_action(
                        [{"action": "open_app", "target": app_name}],
                        f"你是想打开“{app_name}”，对吗？",
                        need_confirm=self.confirm_window,
                    )

            m_switch = re.match(r"^(?:请|帮我|给我)?(?:切换到|切换|切到|切回|转到)(.+)$", cmd)
            if m_switch:
                win_name = m_switch.group(1).strip()
                if win_name:
                    return self._dispatch_action(
                        [{"action": "switch_window", "target": win_name}],
                        f"你是想切换到“{win_name}”窗口，对吗？",
                        need_confirm=self.confirm_window,
                    )

        # ==================== 3. 本地 AI 自由编辑 & 复合指令（先语音确认再执行） ====================
        if (
            self.llm_editor.enabled
            and len(cmd) <= 22
            and not is_compound
            and any(p.match(cmd) for p in LLM_EDIT_PATTERNS)
        ):
            return self._dispatch_action(
                [{"action": "edit_text", "instruction": cmd}],
                f"你是想让我按“{cmd}”修改当前文本框，对吗？",
                need_confirm=self.confirm_edit,
            )

        if (
            self.llm_editor.enabled
            and mode == "assistant"
            and len(cmd) <= 26
            and EXPLICIT_PLAN_PREFIX_RE.match(cmd)
        ):
            active_app, _ = self.sys_ctrl.get_active_app_profile()
            windows = self.sys_ctrl.list_window_titles()
            plan = self.llm_editor.plan_actions(cmd, windows, active_app=active_app)
            actions = [a for a in plan.get("actions", []) if a.get("action") != "dictate"]
            if actions:
                reply = plan.get("reply") or f"你是想执行“{cmd}”，对吗？"
                allow_close = bool(EXPLICIT_CLOSE_INTENT_RE.search(cmd))
                return self._dispatch_action(
                    actions, reply, need_confirm=True, allow_close=allow_close
                )

        # ==================== 4. 默认安全自由听写（直接上屏，安静不打扰） ====================
        output = self.profile.polish_punctuation(
            text,
            is_continuation=is_continuation,
            strip_period=self.strip_trailing_period,
        )
        if not output:
            return "", False, ""
        self.text_ctrl.paste_text(output, remember=True)
        return f"✍️ 已上屏: {output}", False, ""
