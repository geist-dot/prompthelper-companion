"""Report whether the Companion backend and static UI files are present."""

import json
from pathlib import Path


REQUIRED_FILES = (
    "companion_store.py",
    "companion_runner.py",
    "companion_server.py",
    "companion_mcp.py",
    "static/index.html",
    "static/styles.css",
    "static/app.js",
)


def main() -> int:
    root = Path(__file__).resolve().parent
    missing = [name for name in REQUIRED_FILES if not (root / name).is_file()]
    summary = {
        "ok": not missing,
        "checked": len(REQUIRED_FILES),
        "missing": missing,
    }
    print(json.dumps(summary))
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
