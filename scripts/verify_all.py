"""v3.1 全量端到端回归自检：覆盖本地 TTS 语音播报、多轮来回确认状态机、防误关保护与 Ollama 规划"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import numpy as np
import sounddevice as sd

from src.audio_engine import LocalAudioEngine
from src.config import load_config
from src.intent_router import (
    CLEAR_ALL_RE,
    DELETE_LAST_RE,
    EXPLICIT_PLAN_PREFIX_RE,
    IntentRouter,
    SEND_ONLY_RE,
    SLEEP_RE,
    START_MENU_RE,
    TYPE_AND_SEND_PATTERNS,
)
from src.llm_editor import LocalLLMEditor
from src.overlay_ui import LucyOverlayUI
from src.speech_profile import AdaptiveSpeechProfile
from src.system_controller import SystemController
from src.text_controller import TextController
from src.tts_engine import LocalTTSEngine


def main() -> None:
    cfg = load_config()
    print("=== 1. 检查麦克风与音频引擎 (SenseVoice + VAD + 强化版 Hey Lucy / 你好露西) ===")
    default_in = sd.query_devices(kind="input")
    print(f"默认麦克风: {default_in['name']}")
    t0 = time.perf_counter()
    engine = LocalAudioEngine(cfg)
    print(f"音频引擎加载成功 ({time.perf_counter() - t0:.2f}s)")

    dummy = np.zeros(8000, dtype=np.float32)
    t1 = time.perf_counter()
    res = engine.transcribe_samples(dummy)
    print(f"SenseVoice 冒烟通过 ({time.perf_counter() - t1:.3f}s), 输出={res!r}")

    assert engine.kws is not None
    kws_stream = engine.kws.create_stream()
    kws_stream.accept_waveform(16000, dummy)
    while engine.kws.is_ready(kws_stream):
        engine.kws.decode_stream(kws_stream)
    print("KWS 离线唤醒引擎 (7组变体加权) 冒烟通过")

    print("\n=== 2. 检查萌犬小狗头悬浮窗 UI & 本地离线中文 TTS ===")
    ui = LucyOverlayUI(cfg, on_click_trigger=lambda: None)
    ui.root.update_idletasks()
    ui.root.destroy()
    tts = LocalTTSEngine(cfg)
    tts.speak("露西语音播报已就绪")
    print("萌犬 UI 与本地 SAPI 中文语音播报通过")

    print("\n=== 3. 检查前台软件感知、词典纠偏与多轮确认状态机 ===")
    sys_ctrl = SystemController(cfg)
    text_ctrl = TextController()
    llm = LocalLLMEditor(cfg)
    sp = AdaptiveSpeechProfile(cfg)
    router = IntentRouter(cfg, text_ctrl, sys_ctrl, llm, sp)

    app_name, prof = sys_ctrl.get_active_app_profile()
    print(f"当前前台软件匹配: {app_name} -> send_key={prof.get('send_key')}")
    assert sp.apply_replacements("同步到get他，打开ent gravity和sri") == "同步到GitHub，打开Antigravity和Siri"
    assert EXPLICIT_PLAN_PREFIX_RE.match("你刚刚成功的把自己关了，但是我不是想要关掉你") is None
    assert CLEAR_ALL_RE.match("把输入框内的文本删掉") is not None
    assert DELETE_LAST_RE.match("把刚这段删掉") is not None
    assert START_MENU_RE.match("打开windows键") is not None
    assert SEND_ONLY_RE.match("把刚才输入的这条消息发送出去") is not None
    assert SEND_ONLY_RE.match("发送这条消息") is not None
    assert SLEEP_RE.match("休眠") is not None

    # 测试多轮来回确认状态机（请求 -> 待确认语音 -> 取消）
    s1, sl1, spk1 = router.handle("打开微信", mode="assistant")
    assert router.has_pending() and "待确认" in s1 and "微信" in spk1 and not sl1
    s2, sl2, spk2 = router.handle("取消", mode="assistant")
    assert not router.has_pending() and "已取消" in s2 and "已取消" in spk2

    s3, _, spk3 = router.handle("帮我回一个消息，消息的原原文是再帮我测试一下", mode="assistant")
    assert router.has_pending() and "再帮我测试一下" in spk3
    router.clear_pending()
    print(f"多轮确认状态机闭环通过！示例确认话术: {spk3!r}")

    print("\n=== 4. 检查本地 Ollama 自由编辑 + 带口语回复的多步规划 ===")
    llm.ensure_server_running()
    if llm.is_available():
        wins = sys_ctrl.list_window_titles()
        t2 = time.perf_counter()
        edited = llm.edit_text("我觉得每个人今天都应该把前面的每个人这个词操控得更好一点。", "删除掉前面的每个人")
        print(f"Ollama 文本编辑 ({time.perf_counter() - t2:.2f}s) -> {edited}")
        assert edited and "操控" in edited

        t3 = time.perf_counter()
        plan = llm.plan_actions("关闭刚才这个弹窗，打开已经打开的那个浏览器", wins, active_app=app_name)
        print(f"Ollama 多步规划 ({time.perf_counter() - t3:.2f}s) -> reply={plan.get('reply')!r}, actions={plan.get('actions')}")
        assert len(plan.get("actions", [])) >= 1
    else:
        print("[警告] Ollama 未在线")
        sys.exit(2)

    print("\n=== v3.1 全部端到端回归自检通过 ===")


if __name__ == "__main__":
    main()
