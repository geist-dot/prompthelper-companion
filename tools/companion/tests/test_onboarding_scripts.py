"""Tests for standalone onboarding scripts: try_injection.py and setup.py."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

COMPANION_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = COMPANION_DIR.parent.parent
TRY_SCRIPT = COMPANION_DIR / "try_injection.py"
SETUP_SCRIPT = COMPANION_DIR / "setup.py"
SOURCE_BLOCKS = REPO_ROOT / "packages" / "explorer-ui" / "src" / "features" / "prompt-profiles" / "native-blocks.json"


class OnboardingScriptsTests(unittest.TestCase):
    def _run_json(self, script: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], dict]:
        proc = subprocess.run(
            [sys.executable, "-B", str(script), *args, "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        data = json.loads(proc.stdout)
        return proc, data

    def test_try_injection_goal_dialogue_mock(self) -> None:
        proc, data = self._run_json(TRY_SCRIPT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "mock")
        self.assertEqual(data["profile"], "goal-dialogue")
        self.assertTrue(data["injected"]["wire_changed"])
        self.assertGreater(data["injected"]["developer_chars"], data["baseline"]["developer_chars"])
        self.assertEqual(data["injected"]["sandbox"], "read-only")
        self.assertEqual(data["injected"]["modified_files"], [])
        self.assertIsNone(data["temp_dir"])

    def test_try_injection_audit_mock(self) -> None:
        proc, data = self._run_json(TRY_SCRIPT, "--profile", "audit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(data["ok"])
        self.assertEqual(data["injected"]["profile_id"], "builtin-audit")
        self.assertEqual(data["injected"]["sandbox"], "read-only")
        self.assertEqual(data["injected"]["modified_files"], [])

    def test_setup_check_is_read_only_and_emits_mcp_config(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="setup-check-"))
        try:
            target = tmp / "never-created-data"
            proc, data = self._run_json(SETUP_SCRIPT, "--check", "--data-root", str(target))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(data["ok"])
            self.assertTrue(data["dry_run"])
            self.assertFalse(target.exists())
            mcp_args = data["mcp_config"]["mcpServers"]["codex-companion"]["args"]
            self.assertTrue(any(str(arg).endswith("companion_mcp.py") for arg in mcp_args))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_setup_yes_initializes_data_without_touching_plugins(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="setup-yes-"))
        try:
            target = tmp / "data"
            proc, data = self._run_json(SETUP_SCRIPT, "--yes", "--data-root", str(target))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(data["ok"])
            self.assertFalse(data["plugin_installed"])
            dst_blocks = target / "native-blocks.json"
            self.assertTrue(dst_blocks.is_file())
            self.assertEqual(dst_blocks.read_bytes(), SOURCE_BLOCKS.read_bytes())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
