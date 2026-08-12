from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from garage_logger.app import run_forever, run_once, run_scan_ble
from garage_logger.config import Config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ioniq 5 garage arrival logger")
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="Path to config.yaml (default: ./config.yaml)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one arrival snapshot immediately (skip presence wait)",
    )
    parser.add_argument(
        "--scan-ble",
        action="store_true",
        help="Scan for BLE devices (find Ohmmu MAC) and exit",
    )
    parser.add_argument(
        "--webui",
        action="store_true",
        help="Run LAN web UI for classic Bluetooth OBD scan/pair",
    )
    parser.add_argument(
        "--webui-port",
        type=int,
        default=8080,
        help="Port for --webui (default: 8080)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Debug logging",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.scan_ble:
        asyncio.run(run_scan_ble())
        return 0

    config_path = Path(args.config)

    if args.webui:
        from garage_logger.webui import run_webui

        if not config_path.exists():
            example = Path("config.example.yaml")
            if example.exists():
                config_path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
                logging.info("Created %s from example", config_path)
        run_webui(config_path, port=args.webui_port)
        return 0

    if not config_path.exists():
        example = Path("config.example.yaml")
        logging.error(
            "Missing %s — copy %s to config.yaml and edit MACs / alerts.",
            config_path,
            example if example.exists() else "config.example.yaml",
        )
        return 1

    cfg = Config.load(config_path)

    if args.once:
        arrival_id = asyncio.run(run_once(cfg))
        print(f"Stored arrival id={arrival_id}")
        return 0

    asyncio.run(run_forever(cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
