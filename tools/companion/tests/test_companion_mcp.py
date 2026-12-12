"""End-to-end stdio MCP protocol tests for companion_mcp.py (Step 3)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TESTS_DIR = Path(__file__).resolve().parent
COMPANION_DIR = TESTS_DIR.parent
SOURCE_ROOT = COMPANION_DIR.parent.parent
sys.path.insert(0, str(TESTS_DIR))
sys.path.insert(0, str(COMPANION_DIR))

from test_companion import BLOCKS_JSON, PROXY_EXE, compile_fake_backend  # noqa: E402
from companion import cmd_stop  # noqa: E402
import argparse  # noqa: E402


class CompanionMcpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="companion-mcp-test-"))
        cls.fake_exe = compile_fake_backend(cls.tmp)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_stdio_mcp_full_roundtrip(self) -> None:
        data_dir = self.tmp / "data"
        proj_dir = self.tmp / "shared-repo"
        data_dir.mkdir(parents=True, exist_ok=True)
        proj_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BLOCKS_JSON, data_dir / "native-blocks.json")

        env = os.environ.copy()
        env["PROMPT_HELPER_DATA_ROOT"] = str(data_dir)
        env["PROMPT_HELPER_PROXY_EXE"] = str(PROXY_EXE)
        env["PROMPT_HELPER_REAL_CODEX"] = str(self.fake_exe)
        env["PYTHONUTF8"] = "1"
        env["PROMPT_HELPER_COMPANION_PORT"] = "0"

        proc = subprocess.Popen(
            [sys.executable, "-B", str(COMPANION_DIR / "companion_mcp.py")],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )

        seq = 0

        def rpc(method: str, params: dict | None = None) -> dict:
            nonlocal seq
            seq += 1
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": seq, "method": method, "params": params or {}}) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            self.assertTrue(line, f"EOF waiting for {method}")
            return json.loads(line)

        def call_tool(name: str, arguments: dict | None = None) -> dict:
            resp = rpc("tools/call", {"name": name, "arguments": arguments or {}})
            res = resp["result"]
            self.assertFalse(res.get("isError"), f"Tool {name} failed: {res}")
            return json.loads(res["content"][0]["text"])

        try:
            init = rpc("initialize", {"clientInfo": {"name": "antigravity-test", "version": "1.0"}})
            self.assertEqual(init["result"]["serverInfo"]["name"], "codex-companion")

            tools_resp = rpc("tools/list")
            tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
            self.assertEqual(len(tool_names), 16)
            self.assertIn("codex_list_capabilities", tool_names)
            self.assertIn("codex_start_thread", tool_names)
            self.assertIn("codex_continue_thread", tool_names)
            self.assertIn("codex_upsert_profile", tool_names)
            self.assertIn("codex_delete_profile", tool_names)
            self.assertIn("codex_set_permissions", tool_names)

            # First tool call auto-starts Companion background daemon
            status = call_tool("codex_companion_status")
            self.assertTrue(status["ok"])
            self.assertFalse(status["paused"])

            reg = call_tool("codex_register_project", {"path": str(proj_dir), "name": "shared-repo"})
            proj_id = reg["project"]["id"]

            profs = call_tool("codex_list_profiles")
            self.assertTrue(any(p["id"] == "builtin-work" for p in profs["profiles"]))

            self.assertTrue(any(p["id"] == "builtin-audit" for p in profs["profiles"]))
            for name, arguments in [("codex_upsert_profile", {"id": "builtin-audit", "name": "attempt"}), ("codex_delete_profile", {"profile_id": "builtin-audit"})]:
                response = rpc("tools/call", {"name": name, "arguments": arguments})
                self.assertTrue(response["result"].get("isError"), response)

            rejected = rpc("tools/call", {"name": "codex_start_thread", "arguments": {"project": proj_id, "profile_id": "builtin-audit", "sandbox": "workspace-write", "prompt": "audit"}})
            self.assertTrue(rejected["result"].get("isError"), rejected)

            # Agreement gates thread creation and carries the plan across implementation and audit.
            aligned = call_tool("codex_align_start", {"project": str(proj_dir), "topic": "handoff test"})["alignment"]
            aid = aligned["task_id"]
            rejected = rpc("tools/call", {"name": "codex_start_thread", "arguments": {"project": proj_id, "prompt": "early", "align_task_id": aid}})
            self.assertTrue(rejected["result"].get("isError"))
            def action(act, **fields):
                return call_tool("codex_align_action", {"task_id": aid, "action": act, **fields})["alignment"]
            action("draft", side="antigravity", body="draft a")
            action("draft", side="codex", body="draft b")
            proposed = action("propose", side="antigravity", plan="SIGNED PLAN", first_owner="codex")
            action("agree", side="codex", plan_hash=proposed["plan_hash"])
            wrong = self.tmp / "wrong-project"
            wrong.mkdir(exist_ok=True)
            rejected = rpc("tools/call", {"name": "codex_start_thread", "arguments": {"project": str(wrong), "prompt": "wrong", "align_task_id": aid}})
            self.assertTrue(rejected["result"].get("isError"))
            execution = call_tool("codex_start_thread", {"project": proj_id, "prompt": "implement", "align_task_id": aid})
            self.assertIn("SIGNED PLAN", execution["reply"])
            self.assertEqual(action("status")["phase"], "executing")
            execution2 = call_tool("codex_start_thread", {"project": proj_id, "prompt": "implement again", "align_task_id": aid})
            handed = action("handoff", side="codex", summary="BATON SUMMARY", touched_files=["a.py"], verification="checked")
            self.assertTrue(handed["batons"][-1]["snapshot_baseline"])
            audit = call_tool("codex_start_thread", {"project": proj_id, "profile_id": "builtin-audit", "prompt": "review", "align_task_id": aid})
            self.assertIn("SIGNED PLAN", audit["reply"])
            self.assertIn("BATON SUMMARY", audit["reply"])
            self.assertIn("Unverified Builder Handoff Claims", audit["reply"])
            self.assertEqual(action("status")["phase"], "audit_pending")
            implementation_tid = execution["thread"]["thread_id"]
            locked = rpc("tools/call", {"name": "codex_continue_thread", "arguments": {"thread_id": implementation_tid, "prompt": "blocked"}})
            self.assertTrue(locked["result"].get("isError"))
            locked2 = rpc("tools/call", {"name": "codex_continue_thread", "arguments": {"thread_id": execution2["thread"]["thread_id"], "prompt": "blocked"}})
            self.assertTrue(locked2["result"].get("isError"))
            self.assertEqual(action("settle", verdict="FAIL", summary="rework", thread_id=audit["thread"]["thread_id"])["phase"], "executing")
            rejected = rpc("tools/call", {"name": "codex_align_action", "arguments": {"task_id": aid, "action": "settle", "verdict": "PASS", "summary": "too early", "thread_id": audit["thread"]["thread_id"]}})
            self.assertTrue(rejected["result"].get("isError"))
            call_tool("codex_continue_thread", {"thread_id": implementation_tid, "prompt": "rework"})
            audit2 = call_tool("codex_start_thread", {"project": proj_id, "profile_id": "builtin-audit", "prompt": "review again", "align_task_id": aid})
            self.assertNotEqual(audit["thread"]["thread_id"], audit2["thread"]["thread_id"])
            self.assertEqual(action("settle", verdict="PASS", summary="accepted", thread_id=audit2["thread"]["thread_id"])["phase"], "settled")
            locked = rpc("tools/call", {"name": "codex_continue_thread", "arguments": {"thread_id": implementation_tid, "prompt": "blocked"}})
            self.assertTrue(locked["result"].get("isError"))

            # Upsert a custom profile via MCP and verify persistence
            upserted = call_tool("codex_upsert_profile", {
                "name": "MCP 自动后端方案",
                "sandbox": "workspace-write",
                "base_mode": "replace",
                "base_text": "MCP_CUSTOM_BACKEND_BASE",
            })
            custom_pid = upserted["profile"]["id"]
            self.assertEqual(upserted["profile"]["sandbox"], "workspace-write")

            # Update global permissions via MCP
            perm = call_tool("codex_set_permissions", {"sandbox": "workspace-write", "approval_policy": "never"})
            self.assertEqual(perm["sandbox"], "workspace-write")

            started = call_tool("codex_start_thread", {
                "project": proj_id,
                "profile_id": custom_pid,
                "sandbox": "read-only",
                "prompt": "分析后端接口结构",
            })
            self.assertTrue(started["completed"])
            self.assertIn("分析后端接口结构", started["reply"])
            self.assertIn("MCP_CUSTOM_BACKEND_BASE", started["reply"])
            tid = started["thread"]["thread_id"]

            cont = call_tool("codex_continue_thread", {"thread_id": tid, "prompt": "再补一份错误码清单"})
            self.assertTrue(cont["completed"])
            self.assertIn("再补一份错误码清单", cont["reply"])

            cap = call_tool("codex_read_capture")
            self.assertEqual(cap["capture"]["outcome"], "returned")

            # Delete custom profile via MCP
            deleted = call_tool("codex_delete_profile", {"profile_id": custom_pid})
            self.assertEqual(deleted["deleted"], custom_pid)
        finally:
            try:
                cmd_stop(argparse.Namespace(data_root=str(data_dir)))
            except Exception:
                pass
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=5)
            for p in (proc.stdout, proc.stderr):
                if p:
                    p.close()


    def test_list_capabilities_sanitized(self) -> None:
        from companion_mcp import list_codex_capabilities

        with tempfile.TemporaryDirectory(prefix="companion-caps-") as td:
            fake_home = Path(td) / "fake-codex-home"
            (fake_home / "plugins" / "cache" / "openai-curated-remote" / "figma").mkdir(parents=True)
            (fake_home / "skills" / "blender-modeling").mkdir(parents=True)
            (fake_home / "skills" / "blender-modeling" / "SKILL.md").write_text(
                "---\nname: blender-modeling\ndescription: Build parametric 3D meshes in Blender\n---\nBody\n",
                encoding="utf-8",
            )
            (fake_home / "config.toml").write_text(
                '[plugins."documents@openai-primary-runtime"]\n'
                'enabled = true\n'
                '[plugins."browser@openai-bundled"]\n'
                'enabled = true\n'
                '[plugins."legacy@local"]\n'
                'enabled = false\n'
                '[mcp_servers.blender]\n'
                'command = "C:/Tools/blender-mcp.exe"\n'
                '[mcp_servers.blender.env]\n'
                'API_SECRET = "TOP_SECRET_SHOULD_NOT_LEAK"\n',
                encoding="utf-8",
            )
            caps = list_codex_capabilities(fake_home)
            raw_json = json.dumps(caps, ensure_ascii=False)
            self.assertNotIn("TOP_SECRET_SHOULD_NOT_LEAK", raw_json)
            self.assertEqual([p["name"] for p in caps["enabled_plugins"]], ["browser", "documents"])
            self.assertEqual([p["name"] for p in caps["disabled_plugins"]], ["legacy"])
            self.assertEqual([p["name"] for p in caps["cached_inactive_plugins"]], ["figma"])
            self.assertEqual(caps["mcp_servers"][0]["name"], "blender")
            self.assertEqual(caps["mcp_servers"][0]["command_basename"], "blender-mcp.exe")
            self.assertEqual(caps["skills"][0]["name"], "blender-modeling")
            self.assertIn("blender", caps["requires_danger_full_access"])
            self.assertIn("browser", caps["requires_danger_full_access"])
            self.assertNotIn("documents", caps["requires_danger_full_access"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
