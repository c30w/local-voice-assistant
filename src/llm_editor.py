"""本地 Ollama LLM 客户端：文本框自由语义编辑 + 多轮来回对答确认与动作规划"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger("voice_assistant.llm")

EDIT_SYSTEM_PROMPT = """你是一个极其精准的中文文本编辑引擎。
用户会提供【当前文本框内容】和一条【语音修改指令】（例如“删除掉前面的每个人”、“把上一句改得更正式”、“去掉最后三个字”、“翻译成英文”）。

你必须严格遵守以下规则：
1. 只输出修改后的最终文本，绝对不要输出任何解释、开场白、Markdown 代码块标记或多余引号。
2. 除了用户指令要求修改的部分外，完整保留原文其余所有文字、标点和换行格式。
3. 如果用户要求清空或全部删除，请直接输出空字符串。"""

PLAN_SYSTEM_PROMPT = """你是 Windows 桌面语音助手 Lucy（像 Siri / 小爱同学一样自然亲切）的意图规划器。
根据用户的语音指令、【当前前台软件】、【当前已打开窗口列表】（以及可能存在的【上一轮待确认计划】），输出：
1. "reply": 一句极其简短自然的中文口语确认话术（不超过 22 字，例如“你想把当前窗口关掉并切换到浏览器，对吗？”）。
2. "actions": 按顺序执行的 JSON 动作数组。

可用动作类型 (action)：
- "send_message": 把当前输入框里已有的消息发送出去
- "type_and_send": 剥离用户的提示词，只把纯粹正文输入并发送（content 填纯正文）
- "search_in_app": 在当前前台软件内搜索（target 填搜索词）
- "app_shortcut": 触发应用内快捷操作，target 仅限: "new_tab", "close_tab", "refresh", "back", "page_down", "page_up", "save", "copy", "paste"
- "close_window": 关闭当前窗口或弹窗
- "switch_prev": 切换到上一个应用/窗口
- "minimize": 最小化当前窗口
- "maximize": 最大化当前窗口
- "show_desktop": 显示桌面
- "switch_window": 切换到已打开的窗口（target 填最匹配的窗口关键词）
- "open_app": 打开/启动某个应用（target 填应用名）
- "clear_all": 清空当前输入框的全部文字
- "edit_text": 修改当前文本框内容（instruction 填用户的修改指令）
- "sleep": 用户要求助手休眠
- "dictate": 普通说话/打字上屏，不是控制电脑的指令

你必须只输出如下结构的合法 JSON：
{"reply": "...", "actions": [{"action": "...", "target": "...", "content": "..."}]}"""


class LocalLLMEditor:
    def __init__(self, cfg: dict[str, Any]) -> None:
        llm_cfg = cfg.get("llm", {})
        self.enabled: bool = bool(llm_cfg.get("enabled", True))
        self.base_url: str = str(llm_cfg.get("base_url", "http://127.0.0.1:11434")).rstrip("/")
        self.model: str = str(llm_cfg.get("model", "qwen2.5:1.5b"))
        self.keep_alive: str = str(llm_cfg.get("keep_alive", "3m"))
        self.timeout: float = float(llm_cfg.get("timeout", 20))

    def is_available(self) -> bool:
        if not self.enabled:
            return False
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=2)
            return r.status_code == 200
        except Exception:
            return False

    def ensure_server_running(self) -> bool:
        if self.is_available():
            return True
        ollama_bin = shutil.which("ollama")
        if not ollama_bin:
            candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.exists():
                ollama_bin = str(candidate)
        if not ollama_bin:
            return False
        try:
            logger.info("检测到本地 Ollama 服务未运行，正在后台启动 ollama serve...")
            subprocess.Popen(
                [ollama_bin, "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
            )
            for _ in range(10):
                time.sleep(0.5)
                if self.is_available():
                    logger.info("Ollama 后台服务已就绪")
                    return True
        except Exception as e:
            logger.warning("自动拉起 Ollama 服务失败: %s", e)
        return False

    def edit_text(self, original_text: str, instruction: str) -> str | None:
        if not self.enabled:
            return None

        user_prompt = (
            f"【当前文本框内容】\n{original_text}\n\n"
            f"【语音修改指令】\n{instruction}\n\n"
            "请直接输出修改后的最终文本："
        )
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": EDIT_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": 0.1,
                "num_predict": max(256, len(original_text) * 2),
            },
        }
        t0 = time.perf_counter()
        try:
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            result = (data.get("message", {}).get("content") or "").strip()
            logger.info("Ollama (%s) 文本编辑耗时 %.2fs", self.model, time.perf_counter() - t0)
            return result
        except Exception as e:
            logger.error("调用本地 Ollama 编辑失败: %s", e)
            return None

    def plan_actions(
        self,
        utterance: str,
        open_windows: list[str],
        active_app: str = "default",
        previous_context: str = "",
    ) -> dict[str, Any]:
        """
        将口语化/复合电脑操控指令或纠正话语解析为 {"reply": str, "actions": list[dict]}。
        """
        if not self.enabled:
            return {"reply": "", "actions": []}

        win_str = "\n".join(f"- {w}" for w in open_windows[:12]) or "- (无)"
        prev_block = f"【上一轮待确认计划】\n{previous_context}\n\n" if previous_context else ""
        user_prompt = (
            f"【当前前台软件】{active_app}\n\n"
            f"【当前已打开窗口列表】\n{win_str}\n\n"
            f"{prev_block}"
            f"【用户最新语音】\n{utterance}\n\n"
            "请输出 JSON："
        )
        payload = {
            "model": self.model,
            "format": "json",
            "messages": [
                {"role": "system", "content": PLAN_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": 0.0,
                "num_predict": 260,
            },
        }
        t0 = time.perf_counter()
        try:
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            raw = (resp.json().get("message", {}).get("content") or "").strip()
            parsed = json.loads(raw)
            actions = parsed.get("actions", [])
            reply = str(parsed.get("reply") or "").strip()
            if isinstance(actions, list):
                logger.info(
                    "Ollama 意图规划耗时 %.2fs -> reply=%r actions=%s",
                    time.perf_counter() - t0,
                    reply,
                    actions,
                )
                return {"reply": reply, "actions": actions}
        except Exception as e:
            logger.error("Ollama 意图规划失败: %s", e)
        return {"reply": "", "actions": []}
