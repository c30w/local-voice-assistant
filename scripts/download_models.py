"""自动下载本地语音模型（SenseVoice-Small + Silero VAD + 中文离线唤醒 KWS）"""
from __future__ import annotations

import os
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT_DIR / "models"

MODELS = {
    "sensevoice": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2",
        "archive": MODELS_DIR / "sensevoice.tar.bz2",
        "target_dir": MODELS_DIR / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
        "check_file": "model.int8.onnx",
        "desc": "SenseVoice-Small (中/英/日/韩/粤 多语高精度 ASR, INT8 ~228MB)",
    },
    "kws": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01.tar.bz2",
        "archive": MODELS_DIR / "kws.tar.bz2",
        "target_dir": MODELS_DIR / "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01",
        "check_file": "tokens.txt",
        "desc": "Sherpa-ONNX WenetSpeech 3.3M 中文自定义语音唤醒 (~15MB)",
    },
    "vad": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
        "target_file": MODELS_DIR / "silero_vad.onnx",
        "desc": "Silero VAD 语音活动检测 (~2MB)",
    },
}


def download_file(url: str, dest: Path, desc: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"[下载] {desc}\n       URL: {url}")

    def reporthook(block_num: int, block_size: int, total_size: int) -> None:
        if total_size <= 0:
            return
        downloaded = min(block_num * block_size, total_size)
        pct = downloaded * 100.0 / total_size
        mb_done = downloaded / (1024 * 1024)
        mb_total = total_size / (1024 * 1024)
        sys.stdout.write(f"\r       进度: {pct:5.1f}% ({mb_done:.1f} / {mb_total:.1f} MB)")
        sys.stdout.flush()

    req = urllib.request.Request(url, headers={"User-Agent": "LocalVoiceAssistant/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length", "0"))
        block_size = 256 * 1024
        block_num = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(block_size)
                if not chunk:
                    break
                f.write(chunk)
                block_num += 1
                reporthook(block_num, block_size, total)
    print()
    os.replace(tmp, dest)


def ensure_models() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Silero VAD
    vad = MODELS["vad"]
    if vad["target_file"].exists() and vad["target_file"].stat().st_size > 100_000:
        print(f"[跳过] 已存在: {vad['target_file'].name}")
    else:
        download_file(vad["url"], vad["target_file"], vad["desc"])

    # 2. SenseVoice & KWS archives
    for key in ("kws", "sensevoice"):
        item = MODELS[key]
        check = item["target_dir"] / item["check_file"]
        if check.exists():
            print(f"[跳过] 已存在: {item['target_dir'].name}")
            continue
        archive = item["archive"]
        download_file(item["url"], archive, item["desc"])
        print(f"[解压] {archive.name} -> {MODELS_DIR}")
        with tarfile.open(archive, "r:bz2") as tar:
            tar.extractall(path=MODELS_DIR)
        archive.unlink(missing_ok=True)
        if not check.exists():
            raise RuntimeError(f"解压后未找到预期文件: {check}")
        print(f"[完成] {item['target_dir'].name}")

    print("\n[全部模型就绪] 存放路径:", MODELS_DIR)


if __name__ == "__main__":
    ensure_models()
