"""Start the configured bridge without a console at Windows sign-in."""

from datetime import datetime
from pathlib import Path
import subprocess
import sys
import traceback


def main():
    root = Path(__file__).resolve().parent
    with (root / "bridge.login.log").open("a", encoding="utf-8", buffering=1) as log:
        print(datetime.now().isoformat(timespec="seconds"), "Starting MCP bridge", file=log)
        try:
            command = [root / ".venv/Scripts/python.exe", "-X", "utf8", "-u", root / "bridge.py"]
            if (root / "cloudflared.yml").is_file():
                command.extend(["--tunnel-config", root / "cloudflared.yml"])
            subprocess.Popen(
                [*command, *sys.argv[1:]], cwd=root, creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            )
        except OSError:
            traceback.print_exc(file=log)
            raise SystemExit(1)


if __name__ == "__main__":
    main()
