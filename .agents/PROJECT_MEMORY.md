# 项目工作记忆 (PROJECT_MEMORY)
> 自动生成于 2026-12-30 10:23:15 | 新对话优先依据本文件开展工作，避免重复扫盘。

## 1. 最近验证与同步状态
- **验证状态**: 未检测到标准验证脚本（无需验证）
- **GitHub 同步**: 已同步推送到 origin/main（公开库）

## 2. 本轮改动与关注文件
- `.agents/PROJECT_MEMORY.md`
- `C:\Users\Marvin\.gemini\antigravity\brain\1815e303-6e39-4a81-8da2-60ae1de541ac\scratch\.agents\PROJECT_MEMORY.md`

## 3. 最近对话要点
- **项目定位**: Lucy 本地全离线 AI 语音输入与电脑操控助手 (v3.1)，Windows 桌面萌犬小狗头悬浮球 + 实时字幕 + 持续接续对话 + 自适应语速学习 + 前台软件感知 + 本地 Ollama (qwen2.5:1.5b) 多步规划与文本改写。
- **同步策略**: GitHub 公开库 https://github.com/c30w/local-voice-assistant (origin/main)；models/、.venv/、logs/、config.local.yaml 已在 .gitignore 忽略。
- **自检方式**: 本地端到端自检命令：.\.venv\Scripts\python.exe scripts\verify_all.py。

## 4. 目录树（精简）
```text
local-voice-assistant/
├── logs/
│   ├── assistant.log
│   └── speech_profile.json
├── models/
│   ├── llm/
│   │   └── Modelfile
│   ├── sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/
│   │   ├── test_wavs/
│   │   ├── configuration.json
│   │   ├── custom_keywords.txt
│   │   ├── decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx
│   │   ├── decoder-epoch-12-avg-2-chunk-16-left-64.onnx
│   │   ├── decoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx
│   │   ├── decoder-epoch-99-avg-1-chunk-16-left-64.onnx
│   │   ├── encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx
│   │   ├── encoder-epoch-12-avg-2-chunk-16-left-64.onnx
│   │   ├── encoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx
│   │   ├── encoder-epoch-99-avg-1-chunk-16-left-64.onnx
│   │   ├── joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx
│   │   ├── joiner-epoch-12-avg-2-chunk-16-left-64.onnx
│   │   ├── joiner-epoch-99-avg-1-chunk-16-left-64.int8.onnx
│   │   ├── joiner-epoch-99-avg-1-chunk-16-left-64.onnx
│   │   ├── keywords_raw.txt
│   │   ├── keywords.txt
│   │   ├── README.md
│   │   └── tokens.txt
│   ├── sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/
│   │   ├── test_wavs/
│   │   ├── export-onnx.py
│   │   ├── LICENSE
│   │   ├── model.int8.onnx
│   │   ├── model.onnx
│   │   ├── README.md
│   │   └── tokens.txt
│   └── silero_vad.onnx
├── scripts/
│   ├── download_models.py
│   └── verify_all.py
├── src/
│   ├── __init__.py
│   ├── audio_engine.py
│   ├── config.py
│   ├── intent_router.py
│   ├── llm_editor.py
│   ├── overlay_ui.py
│   ├── speech_profile.py
│   ├── system_controller.py
│   ├── text_controller.py
│   ├── tray_app.py
│   └── tts_engine.py
├── .gitignore
├── config.yaml
├── LICENSE
├── main.py
├── README.md
├── requirements.txt
├── setup.ps1
├── start_silent.vbs
└── start.bat
```

## 5. 生产/核心文件清单
- `.gitignore`
- `LICENSE`
- `README.md`
- `config.yaml`
- `main.py`
- `requirements.txt`
- `scripts/download_models.py`
- `scripts/verify_all.py`
- `setup.ps1`
- `src/__init__.py`
- `src/audio_engine.py`
- `src/config.py`
- `src/intent_router.py`
- `src/llm_editor.py`
- `src/overlay_ui.py`
- `src/speech_profile.py`
- `src/system_controller.py`
- `src/text_controller.py`
- `src/tray_app.py`
- `src/tts_engine.py`
- `start.bat`
- `start_silent.vbs`
