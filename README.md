# Local Voice Assistant — Lucy (本地全离线 AI 语音输入与电脑操控助手)

> **100% 本地运行 · 0 API 费用 · 0 敏感词过滤 · 不依赖微软输入法**  
> 集 **Siri 风格卡通悬浮球 + 实时流式字幕**、**Hey Lucy / 你好露西 离线语音唤醒**、**SenseVoice 毫秒级多语听写**、**Windows 智能窗控** 与 **本地 Ollama (`Qwen2.5`) 多步动作规划 & 自由编辑文本框** 于一体的轻量级 Windows 桌面语音助手。

---

## ✨ 核心特性 (v2.0)

- **🤖 Siri 风格桌面卡通悬浮球 + 实时字幕卡片（绝不抢输入框焦点）**：
  - **休眠态**：桌面角落常驻精致的暗黑卡通小机器人悬浮球（闭眼 + `zZ` 呼吸动画，可自由拖拽，单击也可直接唤起）。
  - **聆听态**：唤醒后自动展开为圆角悬浮卡片，卡通形象睁眼响应 + **12 根彩色实时声波动画（随麦克风音量跳动）** + **边说边实时刷新 SenseVoice 字幕预览**。
  - **执行态**：清晰反馈执行结果（如 `✅ 已切到后台窗口: Chrome`、`✏️ AI 已改写文本`），2.5 秒后自动优雅缩回休眠球。
- **🎙️ 双模式唤起（自动区分“助手控制”与“极速听写”）**：
  - **离线语音唤醒（Hey Siri 体验）**：喊 **“Hey Lucy”** 或 **“你好露西”**，优先智能理解你的电脑操控与复合口语指令（可在 `config.yaml` 自定义任意中英文音译唤醒词）。
  - **全局快捷键**：默认 **`Ctrl + Alt + Space`**，专注极速听写与文本框编辑（说完自动通过 Silero VAD 静音断句上屏，再按一次可提前结束）。
- **🧠 三层智能路由（0.2s 快通道 + 本地 Ollama 复合规划）**：
  1. **⚡ 0.2s 规则快通道**：支持 `切换到上一个应用 (Alt+Tab)`、`关闭弹窗/当前窗口`、`最小化/最大化/显示桌面`、`撤回/清空/全选/删除上一句/发送`；打开软件时**先查已打开的后台窗口并自动切到前台**，再检索 `config.yaml` 与 Windows 开始菜单 `.lnk` 快捷方式，**找不到绝不乱弹系统报错框**。
  2. **🤖 本地 Ollama 复合指令规划 & 自由文本编辑**：
     - 复合口语指令（如“**关闭刚才这个弹窗，打开已经打开的那个浏览器**”）自动结合当前已开窗口列表，由 `qwen2.5:1.5b` 拆解为多步 JSON 动作依次执行。
     - 自由修改文本框（如“**删除掉前面的每个人**”、“**把刚才那句改得更正式**”、“**翻译成英文**”）自动读取当前文本框内容，改写后精准写回。
  3. **✍️ 高精度无过滤听写**：普通说话内容由 **SenseVoice-Small (INT8)** 毫秒级转写（支持中/英/日/韩/粤混合，自带标点，**0 敏感词星号过滤**）并安全上屏（自动备份恢复剪贴板）。
- **🪶 低资源占用，核显轻薄本友好**：
  - 待机仅占 **~300 MB 内存、1%~3% CPU、0 MB 显存**。
  - 本地 Ollama 默认设置 `keep_alive: "3m"`，空闲 3 分钟自动从内存卸载。

---

## 🏗️ 架构概览

```mermaid
flowchart LR
    A["麦克风 16kHz"] --> B{"唤起方式"}
    B -->|"离线唤醒: Hey Lucy / 你好露西"| C["Silero VAD 自动断句录音 + 实时字幕/声波 UI"]
    B -->|"全局热键: Ctrl+Alt+Space / 点击悬浮球"| C
    C --> D["SenseVoice-Small (INT8) 本地识别"]
    D --> E{"三层智能路由"}
    E -->|"1. 规则快通道 (~0.2s)"| F["后台切窗 / 开始菜单启动 / Alt+Tab / 撤回 / 删上一句"]
    E -->|"2. 复合操控 / 自由改写"| G["Ollama Qwen2.5 动作规划 or 文本框语义编辑"]
    E -->|"3. 默认听写"| H["安全剪贴板极速上屏 (0敏感词)"]
```

---

## 🚀 一键部署（Windows 10 / 11）

### 前置要求
- Windows 10 / 11 (64-bit)
- Python 3.10+（需加入系统 PATH）
- 内存建议 ≥ 8GB（启用本地 Ollama 自由改写与多步规划建议 ≥ 16GB）

### 1. 克隆项目并运行一键安装脚本

```powershell
git clone https://github.com/c30w/local-voice-assistant.git
cd local-voice-assistant
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` 会自动完成：
1. 创建独立 Python `.venv` 并安装 `requirements.txt`。
2. 自动下载并解压 **SenseVoice-Small**、**Silero VAD** 和 **WenetSpeech 中文唤醒模型** 至 `models/`。
3. 自动安装 **Ollama** 并拉取 **`qwen2.5:1.5b`**（内置 ModelScope GGUF 兜底，兼容代理 Fake-IP 环境）。

### 2. 启动 Lucy
- **前台启动（带控制台日志，适合首次调试）**：双击 `start.bat`
- **静默后台启动（仅显示桌面卡通悬浮球 + 托盘图标）**：双击 `start_silent.vbs`

---

## 🗣️ 常用语音指令速查

| 场景 | 语音示例 | 触发通道 |
| :--- | :--- | :--- |
| **唤醒 Lucy** | 喊 **“Hey Lucy”** 或 **“你好露西”**（或直接单击悬浮球） | 离线 KWS 唤醒 |
| **日常听写** | 按 `Ctrl+Alt+Space` 任意自然说话（边说边看实时字幕，无敏感词星号） | SenseVoice 极速上屏 |
| **快捷文本控制** | “撤回” / “删除上一句” / “清空” / “全选” / “换行” / “发送” | 规则快通道 (0.1s) |
| **智能打开/切窗** | “打开微信” / “打开后台的 Antigravity” / “切换到上一个应用” / “关闭这个弹窗” | 规则快通道 + 后台窗口优先 |
| **复合多步操控** | “关闭刚才这个弹窗，打开已经打开的那个浏览器” | 本地 Ollama 多步规划 |
| **AI 自由编辑文本框** | “删除掉前面的每个人” / “把刚才那句改成书面语” / “翻译成英文” | 本地 Ollama (`qwen2.5:1.5b`) |

---

## ⚙️ 自定义配置

所有参数均在 [config.yaml](config.yaml) 中配置（也可新建 `config.local.yaml` 覆盖，不会被 Git 追踪）：
- **桌面悬浮窗**：`ui.overlay_enabled`、`ui.assistant_name`、`ui.alpha`。
- **自定义唤醒词**：修改 `wake_word.keywords`（支持带声调拼音格式）。
- **自定义快捷键**：修改 `general.hotkey`（默认 `"ctrl+alt+space"`）。
- **切换本地大模型**：修改 `llm.model`（纯 CPU 推荐 `qwen2.5:1.5b`；有独显可改 `qwen2.5:3b` 或 `qwen2.5:7b`）。
- **常用软件映射**：在 `apps:` 下自由添加 `中文名: 启动命令/路径`。

---

## 🧪 端到端自检

```powershell
.\.venv\Scripts\python.exe scripts\verify_all.py
```

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。语音模型与推理框架鸣谢 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)、[SenseVoice](https://github.com/FunAudioLLM/SenseVoice)、[Silero VAD](https://github.com/snakers4/silero-vad) 与 [Ollama](https://ollama.com)。
