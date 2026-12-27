"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

The live bot is python/bot.py and runs on the entrant's own machine against
https://api.predicted.gg; this sandbox is offline and holds no secrets.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import sys


def main() -> int:
    bot_dir = pathlib.Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = pathlib.Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    src = bot_dir / "PREDICTED.json"
    if not src.exists():  # local rehearsal from the repo root
        src = pathlib.Path(__file__).resolve().parent / "PREDICTED.json"
    try:
        shutil.copyfile(src, output_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"PREDICTED.json could not be copied: {exc}", file=sys.stderr)
        return 1
    print("copied PREDICTED.json to", output_dir / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
