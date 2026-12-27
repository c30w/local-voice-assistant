# Local Voice Assistant - Windows 一键部署脚本
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  Local Voice Assistant 一键部署脚本" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# 1. 检查 Python
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "[错误] 未找到 Python 3.10+，请先安装 Python 并加入 PATH。" -ForegroundColor Red
    exit 1
}
Write-Host "[1/4] 检测到 Python: $(python --version)" -ForegroundColor Green

# 2. 创建虚拟环境并安装依赖
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[2/4] 创建独立虚拟环境 .venv ..." -ForegroundColor Yellow
    python -m venv .venv
}
Write-Host "[2/4] 安装 Python 依赖 ..." -ForegroundColor Yellow
.\.venv\Scripts\python.exe -m pip install --upgrade pip -q
.\.venv\Scripts\pip.exe install -r requirements.txt

# 3. 下载本地语音模型 (SenseVoice + Silero VAD + 中文唤醒 KWS)
Write-Host "[3/4] 检查并下载本地语音模型 (~245MB) ..." -ForegroundColor Yellow
.\.venv\Scripts\python.exe scripts\download_models.py

# 4. 检查/安装 Ollama 与轻量级本地模型 qwen2.5:1.5b
Write-Host "[4/4] 检查本地 Ollama 与 qwen2.5:1.5b ..." -ForegroundColor Yellow
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    $ollamaPath = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
    if (Test-Path $ollamaPath) {
        $env:Path += ";$env:LOCALAPPDATA\Programs\Ollama"
        $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    }
}

if (-not $ollama) {
    Write-Host "      未检测到 Ollama，尝试通过 winget 自动安装..." -ForegroundColor Yellow
    winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements
    $env:Path += ";$env:LOCALAPPDATA\Programs\Ollama"
}

$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if ($ollama) {
    Write-Host "      拉取本地轻量文本编辑模型 qwen2.5:1.5b (~1GB)..." -ForegroundColor Yellow
    $ErrorActionPreference = "Continue"
    ollama pull qwen2.5:1.5b
    if ($LASTEXITCODE -ne 0) {
        Write-Host "      [提示] ollama pull 失败（常见于 Fake-IP 代理环境），改用 ModelScope 直链导入 GGUF..." -ForegroundColor DarkYellow
        $ggufDir = Join-Path $PSScriptRoot "models\llm"
        New-Item -ItemType Directory -Force -Path $ggufDir | Out-Null
        $gguf = Join-Path $ggufDir "qwen2.5-1.5b-instruct-q4_k_m.gguf"
        curl.exe -L --progress-bar -o $gguf "https://modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master/qwen2.5-1.5b-instruct-q4_k_m.gguf"
        $modelfile = Join-Path $ggufDir "Modelfile"
        "FROM $gguf" | Set-Content -Path $modelfile -Encoding UTF8
        ollama create qwen2.5:1.5b -f $modelfile
        Remove-Item $gguf -Force -ErrorAction SilentlyContinue
    }
    $ErrorActionPreference = "Stop"
} else {
    Write-Host "[提示] 未自动找到 ollama 命令，若需自由语义编辑，请手动安装 https://ollama.com 后运行: ollama pull qwen2.5:1.5b" -ForegroundColor DarkYellow
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Green
Write-Host "  部署完成！双击 start.bat 即可启动。" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Green
