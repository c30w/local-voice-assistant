"""v2.0 端到端自检脚本：验证麦克风、SenseVoice、Silero VAD、Hey Lucy/你好露西 唤醒、悬浮窗、窗控与 Ollama 多步规划"""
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
from src.llm_editor import LocalLLMEditor
from src.overlay_ui import LucyOverlayUI
from src.system_controller import SystemController


def main() -> None:
    cfg = load_config()
    print("=== 1. 检查麦克风设备 ===")
    default_in = sd.query_devices(kind="input")
    print(f"默认麦克风: {default_in['name']} (采样率 {default_in['default_samplerate']}Hz)")

    print("\n=== 2. 加载本地音频引擎 (SenseVoice + Silero VAD + Hey Lucy / 你好露西 唤醒) ===")
    t0 = time.perf_counter()
    engine = LocalAudioEngine(cfg)
    print(f"音频引擎加载成功，耗时 {time.perf_counter() - t0:.2f}s")

    dummy = np.zeros(8000, dtype=np.float32)
    t1 = time.perf_counter()
    res = engine.transcribe_samples(dummy)
    print(f"SenseVoice 冒烟推理通过 ({time.perf_counter() - t1:.3f}s), 输出={res!r}")

    assert engine.kws is not None, "KWS 唤醒模型未加载"
    kws_stream = engine.kws.create_stream()
    kws_stream.accept_waveform(16000, dummy)
    while engine.kws.is_ready(kws_stream):
        engine.kws.decode_stream(kws_stream)
    print("KWS 离线唤醒引擎 (Hey Lucy / 你好露西) 冒烟推理通过")

    print("\n=== 3. 检查 Siri 风格卡通悬浮窗 UI 初始化 ===")
    ui = LucyOverlayUI(cfg, on_click_trigger=lambda: None)
    ui.root.update_idletasks()
    ui.root.destroy()
    print("LucyOverlayUI 渲染初始化与销毁通过")

    print("\n=== 4. 检查 Windows 窗口枚举与别名纠偏 ===")
    sys_ctrl = SystemController(cfg)
    wins = sys_ctrl.list_window_titles()
    print(f"枚举到 {len(wins)} 个可见窗口，示例: {wins[:5]}")
    print("口语别名展开测试:")
    print("  '在后台的ant gravity软件' ->", sys_ctrl._expand_candidates("在后台的ant gravity软件")[:4])
    print("  '电信' ->", sys_ctrl._expand_candidates("电信")[:4])

    print("\n=== 5. 检查本地 Ollama 自由文本编辑 + 复合多步指令规划 ===")
    llm = LocalLLMEditor(cfg)
    llm.ensure_server_running()
    if llm.is_available():
        sample_src = "我觉得每个人今天都应该把前面的每个人这个词操控得更好一点。"
        sample_cmd = "删除掉前面的每个人"
        t2 = time.perf_counter()
        edited = llm.edit_text(sample_src, sample_cmd)
        print(f"Ollama 文本编辑耗时: {time.perf_counter() - t2:.2f}s")
        print(f"  结果: {edited}")
        assert edited is not None and len(edited) > 0, "Ollama 编辑返回为空"

        t3 = time.perf_counter()
        actions = llm.plan_actions("关闭刚才这个弹窗，打开已经打开的那个浏览器", wins)
        print(f"Ollama 复合指令规划耗时: {time.perf_counter() - t3:.2f}s")
        print(f"  动作序列: {actions}")
        assert len(actions) >= 1, "Ollama 动作规划返回为空"
    else:
        print(f"[警告] Ollama ({llm.base_url}) 未在线，跳过 LLM 实测。")
        sys.exit(2)

    print("\n=== v2.0 全部端到端自检通过 ===")


if __name__ == "__main__":
    main()
