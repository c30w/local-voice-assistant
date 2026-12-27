"""自适应语速与停顿习惯学习器 + 识别文本清洗与标点智能处理"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from src.config import ROOT_DIR

logger = logging.getLogger("voice_assistant.profile")

PROFILE_PATH = ROOT_DIR / "logs" / "speech_profile.json"

# 误录进正文的唤醒词及残缺半截唤醒词过滤
WAKE_ECHO_RE = re.compile(
    r"^(hey[\s,，.]*lucy|he[\s,，.]*lucy|hi[\s,，.]*lucy|hey[\s,，.]*lu|huccy|t路|"
    r"你好[，,\s]*露西|露西|你好助手)[。！？.!?,\s]*$",
    re.IGNORECASE,
)
# 纯标点/空白过滤（避免孤零零的 '.' 或 '。' 上屏）
ONLY_PUNCT_RE = re.compile(r"^[\s.,，。！？!?、;；:：…~\-_`'\"“”‘’]+$")


class AdaptiveSpeechProfile:
    """
    记录用户的真实说话停顿特征与语速，动态微调静音断句阈值：
      - 若用户经常在句中出现较长思考停顿（如 0.6s~0.9s），自动略微放宽 silence_timeout，防止截断半句话；
      - 若用户语速偏快、句间停顿干脆，自动略微收紧 silence_timeout，让响应更利落。
    """

    def __init__(self, cfg: dict[str, Any]) -> None:
        gen = cfg.get("general", {})
        self.enabled: bool = bool(gen.get("adaptive_profile", True))
        self.base_silence: float = float(gen.get("silence_timeout", 1.15))
        self.replacements: dict[str, str] = cfg.get("replacements") or {}

        self.samples_count: int = 0
        self.ema_mid_pause: float = 0.45  # 句中最大停顿的指数移动平均（秒）
        self.ema_chars_per_sec: float = 4.2  # 语速（字/秒）
        self._load()

    def _load(self) -> None:
        if not PROFILE_PATH.exists():
            return
        try:
            data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            self.samples_count = int(data.get("samples_count", 0))
            self.ema_mid_pause = float(data.get("ema_mid_pause", 0.45))
            self.ema_chars_per_sec = float(data.get("ema_chars_per_sec", 4.2))
        except Exception as e:
            logger.debug("读取语速习惯配置失败: %s", e)

    def _save(self) -> None:
        try:
            PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
            PROFILE_PATH.write_text(
                json.dumps(
                    {
                        "samples_count": self.samples_count,
                        "ema_mid_pause": round(self.ema_mid_pause, 3),
                        "ema_chars_per_sec": round(self.ema_chars_per_sec, 3),
                        "effective_silence_timeout": round(self.get_silence_timeout(), 3),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as e:
            logger.debug("保存语速习惯配置失败: %s", e)

    def get_silence_timeout(self) -> float:
        """返回自适应调整后的静音断句阈值（限制在 0.90s ~ 1.75s 之间）"""
        if not self.enabled or self.samples_count < 2:
            return self.base_silence
        # 句末停顿应明显大于用户的句中思考停顿（留出约 0.55s 余量）
        learned = self.ema_mid_pause + 0.58
        # 语速较慢时再稍微宽容一点
        if self.ema_chars_per_sec < 3.2:
            learned += 0.15
        blended = 0.4 * self.base_silence + 0.6 * learned
        return max(0.90, min(1.75, blended))

    def record_utterance_stats(
        self, speech_seconds: float, max_mid_pause: float, text: str
    ) -> None:
        """根据本次真实说话数据更新个人停顿与语速模型"""
        if not self.enabled:
            return
        clean = re.sub(r"[\s，。！？,.!?]", "", text)
        if speech_seconds < 0.8 or len(clean) < 3:
            return

        alpha = 0.22
        if 0.15 <= max_mid_pause <= 1.4:
            self.ema_mid_pause = (1 - alpha) * self.ema_mid_pause + alpha * max_mid_pause
        cps = len(clean) / max(0.5, speech_seconds)
        if 1.0 <= cps <= 10.0:
            self.ema_chars_per_sec = (1 - alpha) * self.ema_chars_per_sec + alpha * cps
        self.samples_count += 1
        self._save()
        logger.debug(
            "语速习惯已更新 (n=%d): 句中停顿=%.2fs, 语速=%.1f字/s -> 断句阈值=%.2fs",
            self.samples_count,
            self.ema_mid_pause,
            self.ema_chars_per_sec,
            self.get_silence_timeout(),
        )

    @staticmethod
    def is_noise_or_wake_echo(text: str) -> bool:
        """过滤孤立标点或误录的唤醒词"""
        s = text.strip()
        if not s:
            return True
        if ONLY_PUNCT_RE.match(s):
            return True
        if WAKE_ECHO_RE.match(s):
            return True
        return False

    def apply_replacements(self, text: str) -> str:
        """应用 config.yaml 中的个人专有名词与中英混读纠偏词典"""
        s = text
        for src, dst in self.replacements.items():
            if src:
                s = re.sub(re.escape(src), dst, s, flags=re.IGNORECASE)
        return s

    @staticmethod
    def polish_punctuation(text: str, is_continuation: bool = False, strip_period: bool = False) -> str:
        """清理异常标点并优化接续听写时的标点衔接"""
        s = text.strip()
        # 清理连续重复标点（如 "。。" / ",,"）
        s = re.sub(r"([，。！？,.!?])\1+", r"\1", s)
        # 清理开头的孤立句号/逗号
        s = re.sub(r"^[，。,.、]+", "", s)
        # 常见问句语气尾自动补问号
        if re.search(r"(吗|呢|吧|么|是不是|对不对|行不行|好不好|怎么样)$", s):
            if not s.endswith(("？", "?", "！", "!")):
                s += "？"
        if strip_period and s.endswith("。"):
            s = s[:-1]
        return s
