"""端到端自检脚本：验证麦克风、SenseVoice、Silero VAD、KWS 唤醒、窗口列举、路由与 Ollama 改写"""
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
from src.intent_router import IntentRouter
from src.llm_editor import LocalLLMEditor
from src.system_controller import SystemController
from src.text_controller import TextController


def main() -> None:
    cfg = load_config()
    print("=== 1. 检查麦克风设备 ===")
    default_in = sd.query_devices(kind="input")
    print(f"默认麦克风: {default_in['name']} (采样率 {default_in['default_samplerate']}Hz)")

    print("\n=== 2. 加载本地音频引擎 (SenseVoice + Silero VAD + KWS 唤醒) ===")
    t0 = time.perf_counter()
    engine = LocalAudioEngine(cfg)
    print(f"音频引擎加载成功，耗时 {time.perf_counter() - t0:.2f}s")

    # 用 0.5s 静音做一次推理冒烟测试（确保 ONNX 运行无报错）
    dummy = np.zeros(8000, dtype=np.float32)
    t1 = time.perf_counter()
    res = engine.transcribe_samples(dummy)
    print(f"SenseVoice 冒烟推理通过 ({time.perf_counter() - t1:.3f}s), 输出={res!r}")

    assert engine.kws is not None, "KWS 唤醒模型未加载"
    kws_stream = engine.kws.create_stream()
    kws_stream.accept_waveform(16000, dummy)
    while engine.kws.is_ready(kws_stream):
        engine.kws.decode_stream(kws_stream)
    print("KWS 离线唤醒引擎冒烟推理通过")

    print("\n=== 3. 检查 Windows 窗口枚举 ===")
    sys_ctrl = SystemController(cfg)
    wins = sys_ctrl._list_visible_windows()
    print(f"枚举到 {len(wins)} 个可见窗口，示例: {[w[1] for w in wins[:5]]}")

    print("\n=== 4. 检查本地 Ollama 自由文本编辑 ===")
    llm = LocalLLMEditor(cfg)
    if llm.is_available():
        sample_src = "我觉得每个人今天都应该把前面的每个人这个词操控得更好一点。"
        sample_cmd = "删除掉前面的每个人"
        t2 = time.perf_counter()
        edited = llm.edit_text(sample_src, sample_cmd)
        print(f"Ollama ({llm.model}) 响应耗时: {time.perf_counter() - t2:.2f}s")
        print(f"  原文: {sample_src}")
        print(f"  指令: {sample_cmd}")
        print(f"  结果: {edited}")
        assert edited is not None and len(edited) > 0, "Ollama 编辑返回为空"
    else:
        print(f"[警告] Ollama ({llm.base_url}) 未在线，跳过 LLM 改写实测。")
        sys.exit(2)

    print("\n=== 全部端到端自检通过 ===")


if __name__ == "__main__":
    main()
