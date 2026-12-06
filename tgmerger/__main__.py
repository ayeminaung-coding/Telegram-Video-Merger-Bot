"""Entry point: python -m tgmerger"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

from dotenv import load_dotenv

from tgmerger.config import ConfigError, check_binaries, load_config


def main() -> int:
    load_dotenv()
    try:
        cfg = load_config(os.environ)
    except ConfigError as e:
        print("Configuration problems (check your .env file):", file=sys.stderr)
        for line in str(e).splitlines():
            print(f"  - {line}", file=sys.stderr)
        return 2
    missing = check_binaries()
    if missing:
        print(f"Missing: {', '.join(missing)}. Install ffmpeg: see README.", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("telethon").setLevel(logging.WARNING)

    from tgmerger.bot import run  # imported late so config errors print without Telethon

    try:
        asyncio.run(run(cfg))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
