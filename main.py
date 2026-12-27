"""Local Voice Assistant 启动入口"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from src.config import ROOT_DIR, load_config
from src.tray_app import VoiceAssistantApp


def setup_logging() -> None:
    log_dir = ROOT_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    log_file = log_dir / "assistant.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


def main() -> None:
    setup_logging()
    cfg = load_config()
    app = VoiceAssistantApp(cfg)
    app.run()


if __name__ == "__main__":
    main()
