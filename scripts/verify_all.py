"""v2.1 全量端到端回归自检：覆盖加强版 Hey Lucy 唤醒、小狗头 UI、软件感知、自适应停顿、正文剥离与 Ollama 规划"""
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
    SEND_ONLY_RE,
    SLEEP_RE,
    START_MENU_RE,
    TYPE_AND_SEND_PATTERNS,
)
from src.llm_editor import LocalLLMEditor
from src.overlay_ui import LucyOverlayUI
from src.speech_profile import AdaptiveSpeechProfile
from src.system_controller import SystemController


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

    print("\n=== 2. 检查萌犬小狗头悬浮窗 UI ===")
    ui = LucyOverlayUI(cfg, on_click_trigger=lambda: None)
    ui.root.update_idletasks()
    ui.root.destroy()
    print("萌犬小狗头 LucyOverlayUI 渲染初始化与销毁通过")

    print("\n=== 3. 检查前台软件感知与自适应语速/过滤 ===")
    sys_ctrl = SystemController(cfg)
    app_name, prof = sys_ctrl.get_active_app_profile()
    print(f"当前前台软件匹配: {app_name} -> send_key={prof.get('send_key')}, search_key={prof.get('search_key')}")

    sp = AdaptiveSpeechProfile(cfg)
    assert sp.is_noise_or_wake_echo(".") is True
    assert sp.is_noise_or_wake_echo("he lucy.") is True
    assert sp.is_noise_or_wake_echo("正常说话") is False
    print(f"自适应停顿阈值: {sp.get_silence_timeout():.2f}s | 杂音与唤醒词回声过滤通过")

    print("\n=== 4. 回归测试：防误关保护 / 清空快通道 / 词典纠偏 / 发送正文剥离 ===")
    assert sp.is_noise_or_wake_echo("hey, lu.") is True
    assert sp.is_noise_or_wake_echo("Huccy.") is True
    assert sp.apply_replacements("同步到get他，打开ent gravity和sri") == "同步到GitHub，打开Antigravity和Siri"
    assert CLEAR_ALL_RE.match("把输入框内的文本删掉") is not None
    assert DELETE_LAST_RE.match("把刚这段删掉") is not None
    assert START_MENU_RE.match("打开windows键") is not None
    # 长吐槽包含“关”字，绝不能命中 EXPLICIT_PLAN_PREFIX_RE
    assert EXPLICIT_PLAN_PREFIX_RE.match("你刚刚成功的把自己关了，但是我不是想要关掉你") is None
    assert EXPLICIT_PLAN_PREFIX_RE.match("他成功的把自己关了，而且现在他的bat启动文件出了问题") is None
    assert SEND_ONLY_RE.match("把刚才输入的这条消息发送出去") is not None
    assert SEND_ONLY_RE.match("发送这条消息") is not None
    assert SLEEP_RE.match("休眠") is not None
    assert SLEEP_RE.match("好了") is not None
    m_body = None
    for p in TYPE_AND_SEND_PATTERNS:
        m_body = p.match("帮我回一个消息，消息的原原文是再帮我测试一下")
        if m_body:
            break
    assert m_body is not None and m_body.group(1).strip() == "再帮我测试一下"
    print("v3.0 全部高危防误触、清空快通道、词典纠偏与正文剥离回归通过！")

    print("\n=== 5. 检查本地 Ollama 自由编辑 + 多步动作/正文规划 ===")
    llm = LocalLLMEditor(cfg)
    llm.ensure_server_running()
    if llm.is_available():
        wins = sys_ctrl.list_window_titles()
        t2 = time.perf_counter()
        edited = llm.edit_text("我觉得每个人今天都应该把前面的每个人这个词操控得更好一点。", "删除掉前面的每个人")
        print(f"Ollama 文本编辑 ({time.perf_counter() - t2:.2f}s) -> {edited}")
        assert edited and "操控" in edited

        t3 = time.perf_counter()
        actions = llm.plan_actions("关闭刚才这个弹窗，打开已经打开的那个浏览器", wins, active_app=app_name)
        print(f"Ollama 多步规划 ({time.perf_counter() - t3:.2f}s) -> {actions}")
        assert len(actions) >= 1
    else:
        print("[警告] Ollama 未在线")
        sys.exit(2)

    print("\n=== v2.1 全部端到端回归自检通过 ===")


if __name__ == "__main__":
    main()
