# Local Voice Assistant (本地全离线 AI 语音输入与电脑操控助手)

> **100% 本地运行 · 0 API 费用 · 0 敏感词过滤 · 不依赖微软输入法**  
> 集 **类似 Hey Siri 离线语音唤醒**、**SenseVoice 毫秒级多语听写**、**Windows 窗口/软件语音控制** 与 **本地 Ollama (`Qwen2.5`) 自由语义编辑文本框** 于一体的轻量级 Windows 桌面语音助手。

---

## ✨ 核心特性

- **完全独立于 Windows 输入法**：不依赖微软拼音、不触碰 `TextInputHost.exe`，彻底告别系统语音输入卡顿与“操控 → `****控`”等敏感词误杀。
- **双模式极速唤起**：
  - 🎙️ **离线语音唤醒（Hey Siri 模式）**：基于 `sherpa-onnx` 中文 KWS 模型，默认支持喊 **“你好助手 / 小助手 / 嘿助手”** 唤起（可在 `config.yaml` 自定义任意中文拼音唤醒词）。
  - ⌨️ **全局快捷键**：默认 **`Ctrl + Alt + Space`**，按一次开始说话，说完自动通过 Silero VAD 检测静音并上屏/执行。
- **三层智能路由（兼顾速度与智能）**：
  1. **⚡ 0.2s 规则快通道**（不惊动大模型）：打开软件、切换窗口、最小化/最大化/关窗、撤回、清空、全选、删除上一句、换行/发送。
  2. **🧠 本地 AI 自由操控文本框**：说“**删除掉前面的每个人**”、“**把上一句改得更正式一点**”、“**翻译成英文**”等自然语言指令，自动读取当前聚焦文本框内容，交由本地 Ollama (`qwen2.5:1.5b`) 精准修改并写回。
  3. **✍️ 高精度无过滤听写**：普通说话内容由阿里开源 **SenseVoice-Small (INT8)** 毫秒级转写（支持中/英/日/韩/粤混合，自带标点与数字规范化）并安全上屏（自动备份并恢复原剪贴板）。
- **低资源占用，核显轻薄本友好**：
  - 待机仅占 **~300 MB 内存、1%~3% CPU、0 MB 显存**。
  - 本地 Ollama 默认设置 `keep_alive: "3m"`，空闲 3 分钟自动从内存卸载。

---

## 🏗️ 架构概览

```mermaid
flowchart LR
    A["麦克风 16kHz"] --> B{"唤醒方式"}
    B -->|"离线语音唤醒 (KWS)"| C["Silero VAD 自动断句录音"]
    B -->|"全局热键 Ctrl+Alt+Space"| C
    C --> D["SenseVoice-Small (INT8) 本地识别"]
    D --> E{"三层意图路由"}
    E -->|"1. 规则快通道 (~0.2s)"| F["窗口控制 / 打开应用 / 撤回 / 删上一句"]
    E -->|"2. 编辑指令匹配"| G["读取文本框 -> Ollama Qwen2.5 改写 -> 写回"]
    E -->|"3. 默认听写"| H["安全剪贴板极速上屏 (0敏感词)"]
```

---

## 🚀 一键部署（Windows 10 / 11）

### 前置要求
- Windows 10 / 11 (64-bit)
- Python 3.10+（需加入系统 PATH）
- 内存建议 ≥ 8GB（如需启用本地 Ollama 自由改写，建议 ≥ 16GB）

### 1. 克隆项目并运行一键安装脚本

```powershell
git clone https://github.com/c30w/local-voice-assistant.git
cd local-voice-assistant
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` 会自动完成以下全部步骤：
1. 创建独立的 Python `.venv` 虚拟环境并安装 `requirements.txt`。
2. 自动下载并解压 **SenseVoice-Small**、**Silero VAD** 和 **WenetSpeech 中文唤醒模型** 至 `models/`。
3. 自动检测或通过 `winget` 安装 **Ollama**，并拉取轻量模型 **`qwen2.5:1.5b`**。

### 2. 启动助手
- **前台启动（带控制台日志，适合首次调试）**：双击 `start.bat`
- **静默后台启动（仅显示右下角托盘图标）**：双击 `start_silent.vbs`

托盘图标颜色含义：
- **灰色**：待机中（等待唤醒词或快捷键）
- **绿色**：正在聆听录音
- **蓝色**：正在离线识别或 AI 改写执行

---

## 🗣️ 常用语音指令速查

| 场景 | 语音示例 | 触发通道 |
| :--- | :--- | :--- |
| **日常听写** | 任意自然说话（中英混说、自动加标点、无敏感词星号） | SenseVoice 极速上屏 |
| **快捷文本控制** | “撤回” / “删除上一句” / “清空” / “全选” / “换行” / “发送” | 规则快通道 (0.2s) |
| **打开软件** | “打开微信” / “打开浏览器” / “打开记事本” / “打开终端” | 规则快通道 (0.2s) |
| **窗口管理** | “切换到微信” / “切换到浏览器” / “最小化” / “最大化” / “关闭窗口” / “显示桌面” | 规则快通道 (0.2s) |
| **AI 自由编辑文本框** | “删除掉前面的每个人” / “把刚才那句改成书面语” / “把里面的错别字修一下” / “翻译成英文” | 本地 Ollama (`qwen2.5:1.5b`) |

---

## ⚙️ 自定义配置

所有参数均在 [config.yaml](config.yaml) 中配置（也可创建 `config.local.yaml` 覆盖，不会被 Git 追踪）：
- **自定义快捷键**：修改 `general.hotkey`（如 `"ctrl+alt+space"`、`"alt+q"`）。
- **自定义唤醒词**：修改 `wake_word.keywords`（支持带声调拼音格式，如 `"n ǐ h ǎo zh ù sh ǒu @你好助手"`）。
- **切换本地大模型**：修改 `llm.model`（核显/纯 CPU 推荐 `qwen2.5:1.5b`；有独显可改 `qwen2.5:3b` 或 `qwen2.5:7b`）。
- **自定义常用软件**：在 `apps:` 下自由添加 `中文名: 启动命令/路径`。

---

## 🧪 端到端自检

部署完成后，可运行内置自检脚本验证麦克风、三大本地模型、窗口枚举与 Ollama 改写是否全部就绪：

```powershell
.\.venv\Scripts\python.exe scripts\verify_all.py
```

---

## 📄 开源协议

本项目基于 [MIT License](LICENSE) 开源。语音模型与推理框架鸣谢 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)、[SenseVoice](https://github.com/FunAudioLLM/SenseVoice)、[Silero VAD](https://github.com/snakers4/silero-vad) 与 [Ollama](https://ollama.com)。
