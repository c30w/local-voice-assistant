"""本地 Ollama LLM 客户端：负责文本框自由语义编辑"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger("voice_assistant.llm")

SYSTEM_PROMPT = """你是一个极其精准的中文文本编辑引擎。
用户会提供【当前文本框内容】和一条【语音修改指令】（例如“删除掉前面的每个人”、“把上一句改得更正式”、“去掉最后三个字”、“翻译成英文”）。

你必须严格遵守以下规则：
1. 只输出修改后的最终文本，绝对不要输出任何解释、开场白、Markdown 代码块标记或多余引号。
2. 除了用户指令要求修改的部分外，完整保留原文其余所有文字、标点和换行格式。
3. 如果用户要求清空或全部删除，请直接输出空字符串。"""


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
        """若本地 Ollama 未启动但已安装，尝试静默拉起 ollama serve"""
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
                {"role": "system", "content": SYSTEM_PROMPT},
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
