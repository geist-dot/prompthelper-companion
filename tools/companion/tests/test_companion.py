"""Unit & HTTP/SSE integration tests for PromptHelper Companion (Step 1)."""
from __future__ import annotations

from http.client import HTTPConnection
import os
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

COMPANION_DIR = Path(__file__).resolve().parent.parent
SOURCE_ROOT = COMPANION_DIR.parent.parent
sys.path.insert(0, str(COMPANION_DIR))

from companion_runner import CompanionRunner, process_stamp  # noqa: E402
from companion_server import CompanionHTTPServer  # noqa: E402
from companion_store import CompanionStore, WORK_PROFILE_ID  # noqa: E402

PROXY_EXE = SOURCE_ROOT / "artifacts" / "prompt-proxy-test" / "proxy.exe"
PROXY_EXE = Path(os.environ.get("PROMPT_HELPER_PROXY_EXE", PROXY_EXE))
BLOCKS_JSON = SOURCE_ROOT / "packages" / "explorer-ui" / "src" / "features" / "prompt-profiles" / "native-blocks.json"

FAKE_BACKEND_CS = r"""
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

class FakeAppServer {
  static JavaScriptSerializer Json() { return new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 }; }
  static void Emit(object obj) { Console.Out.WriteLine(Json().Serialize(obj)); Console.Out.Flush(); }
  static int Main(string[] args) {
    Console.InputEncoding = new UTF8Encoding(false);
    Console.OutputEncoding = new UTF8Encoding(false);
    var threads = new Dictionary<string, string>();
    int n = 0;
    string line;
    while ((line = Console.ReadLine()) != null) {
      if (string.IsNullOrWhiteSpace(line)) continue;
      var msg = Json().DeserializeObject(line) as Dictionary<string, object>;
      if (msg == null || !msg.ContainsKey("method")) continue;
      string method = msg["method"] as string;
      object id = msg.ContainsKey("id") ? msg["id"] : null;
      var p = msg.ContainsKey("params") ? msg["params"] as Dictionary<string, object> : new Dictionary<string, object>();
      if (id == null) continue;
      if (method == "initialize") {
        Emit(new Dictionary<string, object> { { "id", id }, { "result", new Dictionary<string, object> { { "userAgent", "fake-codex/1.0" } } } });
      } else if (method == "account/read") {
        Emit(new Dictionary<string, object> { { "id", id }, { "result", new Dictionary<string, object> { { "account", new Dictionary<string, object> { { "type", "chatgpt" } } }, { "requiresOpenaiAuth", true } } } });
      } else if (method == "model/list") {
        Emit(new Dictionary<string, object> { { "id", id }, { "result", new Dictionary<string, object> { { "data", new object[] { new Dictionary<string, object> { { "id", "gpt-5-codex" } } } } } } });
      } else if (method == "thread/start") {
        string tid = "fake-thread-" + (++n);
        string baseInst = p.ContainsKey("baseInstructions") && p["baseInstructions"] != null ? p["baseInstructions"].ToString() : "native";
        threads[tid] = baseInst;
        Emit(new Dictionary<string, object> {
          { "id", id },
          { "result", new Dictionary<string, object> {
            { "model", "gpt-5-codex" },
            { "thread", new Dictionary<string, object> { { "id", tid }, { "originator", "Codex Desktop" } } }
          } }
        });
      } else if (method == "thread/resume") {
        string tid = p["threadId"].ToString();
        if (p.ContainsKey("baseInstructions") && p["baseInstructions"] != null) threads[tid] = p["baseInstructions"].ToString();
        Emit(new Dictionary<string, object> {
          { "id", id },
          { "result", new Dictionary<string, object> { { "thread", new Dictionary<string, object> { { "id", tid }, { "originator", "Codex Desktop" } } } } }
        });
      } else if (method == "turn/start") {
        string tid = p["threadId"].ToString();
        string turnId = "turn-" + (++n);
        string prompt = "";
        var inputs = p["input"] as object[];
        if (inputs != null && inputs.Length > 0) {
          var first = inputs[0] as Dictionary<string, object>;
          if (first != null && first.ContainsKey("text")) prompt = first["text"].ToString();
        }
        Emit(new Dictionary<string, object> { { "id", id }, { "result", new Dictionary<string, object> { { "turn", new Dictionary<string, object> { { "id", turnId }, { "status", "inProgress" } } } } } });
        string baseInst = threads.ContainsKey(tid) ? threads[tid] : "";
        string reply = "[FAKE_OK] base=" + baseInst + " | echo=" + prompt;
        Emit(new Dictionary<string, object> { { "method", "item/agentMessage/delta" }, { "params", new Dictionary<string, object> { { "threadId", tid }, { "delta", reply } } } });
        Emit(new Dictionary<string, object> { { "method", "item/completed" }, { "params", new Dictionary<string, object> { { "threadId", tid }, { "item", new Dictionary<string, object> { { "type", "agentMessage" }, { "text", reply } } } } } });
        Emit(new Dictionary<string, object> { { "method", "thread/tokenUsage/updated" }, { "params", new Dictionary<string, object> { { "threadId", tid }, { "tokenUsage", new Dictionary<string, object> { { "total", 42 } } } } } });
        Emit(new Dictionary<string, object> { { "method", "turn/completed" }, { "params", new Dictionary<string, object> { { "threadId", tid }, { "turn", new Dictionary<string, object> { { "id", turnId }, { "status", "completed" } } } } } });
      } else if (method == "turn/interrupt") {
        Emit(new Dictionary<string, object> { { "id", id }, { "result", new Dictionary<string, object> { { "ok", true } } } });
      } else {
        Emit(new Dictionary<string, object> { { "id", id }, { "result", new Dictionary<string, object>() } });
      }
    }
    return 0;
  }
}
"""


def compile_fake_backend(target_dir: Path) -> Path:
    cs = target_dir / "FakeAppServer.cs"
    exe = target_dir / "fake-app-server.exe"
    cs.write_text(FAKE_BACKEND_CS, encoding="utf-8")
    csc = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    res = subprocess.run(
        [str(csc), "/nologo", "/target:exe", "/optimize+", "/r:System.Web.Extensions.dll", f"/out:{exe}", str(cs)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed to compile fake backend: {res.stdout}\n{res.stderr}")
    return exe


class CompanionStep1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="companion-test-"))
        cls.fake_exe = compile_fake_backend(cls.tmp_root)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def _make_env(self, name: str):
        base = self.tmp_root / name
        data = base / "data"
        proj = base / "sample-project"
        data.mkdir(parents=True, exist_ok=True)
        proj.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BLOCKS_JSON, data / "native-blocks.json")
        store = CompanionStore(data, codex_home=base / "codex-home")
        runner = CompanionRunner(
            store,
            proxy_exe=PROXY_EXE,
            real_codex_exe=str(self.fake_exe),
            codex_home=base / "codex-home",
        )
        return base, data, proj, store, runner

    def test_artifact_refs_merge_and_public_payload(self) -> None:
        _, _, _, store, _ = self._make_env("refs-store")
        def write(refs):
            return store.upsert_artifact("t", "tool", "lookup", artifact_id="self", refs=refs)

        self.assertEqual(write(["", "  ", "self", " a ", "a", "b"])["refs"], ["a", "b"])
        self.assertEqual(write([])["refs"], ["a", "b"])
        record = write(["b", "c", "d", "e", "f", "g"])
        self.assertEqual(record["refs"], list("abcdef"))
        self.assertNotIn("refs_json", record)
        self.assertEqual(store.list_artifacts(), [record])
        self.assertEqual(store.list_artifacts(thread_id="t"), [record])
        event = store.events_since(0)[-1]
        self.assertEqual((event["type"], event["payload"]), ("artifact_updated", record))

    def test_wrapped_command_file_reads_and_stage_summaries(self) -> None:
        _, _, project, store, runner = self._make_env("shell-artifacts")
        folder = project / "backend files"
        folder.mkdir()
        (folder / "companion_store.py").touch()
        store.create_thread_record(thread_id="t", project_path=str(project), profile_id="p",
                                   profile_name="p", origin="codex", sandbox="read-only",
                                   approval_policy="never", title="shell", state="running")

        def notify(command):
            params = {"threadId": "t", "item": {"type": "commandExecution", "command": command}}
            runner._handle_notification("item/started", params)
            runner._handle_notification("item/completed", params)
            stages = [e["payload"] for e in store.events_since(0) if e["type"] == "stage_changed"]
            return stages[-1]["detail"]

        read = r'''"C:\Program Files\PowerShell\7\pwsh.exe" -NoProfile -Command "Get-Content 'backend files/companion_store.py'"'''
        self.assertEqual(notify(read), "读取 companion_store.py")
        self.assertEqual(notify("cmd.exe /c type companion_store.py"), "读取 companion_store.py")
        row, = store.list_artifacts(thread_id="t")
        self.assertEqual((row["kind"], row["detail"], row["group_name"], row["status"]),
                         ("file_read", "backend files/companion_store.py", folder.name, "done"))
        self.assertEqual(notify(["powershell.exe", "-Command", "python -m unittest"]), "执行 python -m unittest")
        mixed = "Get-Content companion_store.py | Set-Content copy.py"
        notify(mixed)
        notify("cmd /c type nonexistent.py")
        commands = [r for r in store.list_artifacts(thread_id="t") if r["kind"] == "command"]
        self.assertEqual({r["label"] for r in commands}, {"python -m unittest", mixed[:32], "type nonexistent.py"})
        self.assertTrue(all(r["group_name"] == "SHELL" for r in commands))

    def test_runner_refs_only_join_earlier_groups_in_same_thread(self) -> None:
        _, _, _, store, runner = self._make_env("refs-runner")
        def item(kind, data, tid="t", status="active"):
            runner._record_item_artifacts(tid, {"type": kind, **data}, status)

        def node(detail):
            return next(row for row in store.list_artifacts(thread_id="t") if row["detail"] == detail)

        def complete(text):
            runner._turn_waiters["t"] = {"final_text": text, "ev": threading.Event()}
            runner._handle_notification("turn/completed", {"threadId": "t", "turn": {"status": "completed"}})

        complete("first")
        self.assertEqual(node("first")["refs"], [])
        item("commandExecution", {"command": "early"})
        self.assertEqual(node("early")["refs"], [])
        for path in ("src/main.py", "src/util.py", "docs/helper.md"):
            item("fileChange", {"path": path})
        item("fileChange", {"path": "other/main.py"}, tid="other")
        item("fileChange", {"changes": [{"path": "trash/main.py", "kind": "delete"}]})
        item("commandExecution", {"command": ["python", "src/main.py"]})
        self.assertEqual(node("python src/main.py")["refs"], [node("src/main.py")["id"]])
        item("mcpToolCall", {"tool": "read", "arguments": {"path": "src/MAIN.py"}})
        self.assertEqual(node("read")["refs"], [node("src/main.py")["id"]])
        item("commandExecution", {"command": "build"})
        self.assertEqual(node("build")["refs"], [node(p)["id"] for p in ("docs/helper.md", "src/util.py")])
        item("fileChange", {"path": "later/new.py"})
        item("commandExecution", {"command": "early"}, status="done")
        self.assertEqual(node("early")["refs"], [])
        complete("result")
        expected = [node(p)["id"] for p in ("later/new.py", "build", "read")]
        self.assertEqual(node("result")["refs"], expected)
        complete("another output")
        self.assertEqual(node("another output")["refs"], expected)

    def test_store_profiles_projects_permissions_and_recovery(self) -> None:
        _, _, proj, store, runner = self._make_env("unit-store")
        try:
            # Built-in Work profile is synthesized automatically
            settings = store.read_profiles_settings()
            ids = [p["id"] for p in settings["profiles"]]
            self.assertIn(WORK_PROFILE_ID, ids)

            # Save custom profile with optional permission preset
            custom = {
                "id": "backend-arch",
                "name": "后端架构副手",
                "origin": "codex",
                "base": {"mode": "replace", "text": "BACKEND_BASE"},
                "developer": {"mode": "native", "text": ""},
                "nontechnical": "native",
                "writing": "native",
                "sandbox": "read-only",
                "approvalPolicy": "never",
            }
            settings["profiles"].append(custom)
            settings["selected"] = "backend-arch"
            saved = store.write_profiles_settings(settings)
            self.assertEqual(saved["selected"], "backend-arch")
            self.assertTrue(any(p["id"] == WORK_PROFILE_ID for p in saved["profiles"]))

            # Project registration & resolution
            p = store.upsert_project(str(proj), "sample-proj")
            pid, ppath = store.resolve_project(p["id"])
            self.assertEqual(pid, p["id"])
            self.assertEqual(Path(ppath), proj.resolve())

            # Three-tier permission precedence: override > profile > global default
            store.set_permissions({"sandbox": "danger-full-access", "approvalPolicy": "on-request"})
            self.assertEqual(runner._effective_permissions(custom, None, None), ("read-only", "never"))
            self.assertEqual(runner._effective_permissions(custom, "workspace-write", None), ("workspace-write", "never"))
            plain = {**custom}
            plain.pop("sandbox")
            plain.pop("approvalPolicy")
            self.assertEqual(runner._effective_permissions(plain, None, None), ("danger-full-access", "on-request"))

            # Crash recovery turns active states into outcome_unknown
            store.create_thread_record(
                thread_id="t-crash-1",
                project_id=p["id"],
                project_path=ppath,
                profile_id="backend-arch",
                profile_name="后端架构副手",
                origin="codex",
                sandbox="read-only",
                approval_policy="never",
                title="crashed",
                state="running",
            )
            recovered = store.recover_incomplete_threads()
            self.assertEqual(recovered, ["t-crash-1"])
            self.assertEqual(store.get_thread("t-crash-1")["state"], "outcome_unknown")
        finally:
            runner.close()

    def test_http_sse_full_lifecycle_and_security(self) -> None:
        _, _, proj, store, runner = self._make_env("http-e2e")
        token = secrets.token_urlsafe(24)
        server = CompanionHTTPServer(("127.0.0.1", 0), store, runner, token=token)
        t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        t.start()
        port = server.server_port

        def req(method: str, path: str, body: dict | None = None, headers: dict | None = None):
            conn = HTTPConnection("127.0.0.1", port, timeout=10)
            hdrs = {"X-Companion-Token": token}
            if headers:
                hdrs.update(headers)
            data = None
            if body is not None:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                hdrs["Content-Type"] = "application/json"
            conn.request(method, path, body=data, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            conn.close()
            return resp.status, (json.loads(raw) if raw.startswith("{") else raw)

        try:
            # 1. Security checks: missing token -> 401; cross-origin -> 403
            st, _ = req("GET", "/api/bootstrap", headers={"X-Companion-Token": ""})
            self.assertEqual(st, 401)
            st, _ = req("GET", "/api/bootstrap", headers={"Origin": "https://evil.example"})
            self.assertEqual(st, 403)

            # 2. Register project & custom profile
            st, pr = req("POST", "/api/projects", {"path": str(proj), "name": "DemoProj"})
            self.assertEqual(st, 201)
            proj_id = pr["project"]["id"]

            st, ps = req("GET", "/api/profiles")
            self.assertEqual(st, 200)
            ps["profiles"].append({
                "id": "p-backend",
                "name": "后端专用",
                "origin": "codex",
                "base": {"mode": "replace", "text": "HTTP_BACKEND_PROMPT"},
                "developer": {"mode": "native", "text": ""},
                "nontechnical": "native",
                "writing": "native",
            })
            ps["selected"] = "p-backend"
            st, _ = req("PUT", "/api/profiles", ps)
            self.assertEqual(st, 200)

            # 3. Start thread via HTTP -> goes through real prompt-proxy.exe -> fake app-server
            st, created = req("POST", "/api/threads", {
                "project": proj_id,
                "profile_id": "p-backend",
                "prompt": "实现健康检查接口",
                "sandbox": "workspace-write",
                "approval_policy": "never",
            })
            self.assertEqual(st, 201)
            self.assertTrue(created["completed"])
            self.assertIn("HTTP_BACKEND_PROMPT", created["reply"])
            self.assertIn("实现健康检查接口", created["reply"])
            tid = created["thread"]["thread_id"]
            proxy_pid = runner._proc.pid
            self.assertIsNotNone(process_stamp(proxy_pid))

            # 4. Verify capture.json recorded real prompt-proxy transformation
            st, cap = req("GET", "/api/capture")
            self.assertEqual(st, 200)
            self.assertEqual(cap["capture"]["outcome"], "returned")
            self.assertEqual(cap["capture"]["after"]["baseInstructions"], "HTTP_BACKEND_PROMPT")

            # 5. Continue thread across a backend restart (forces thread/resume)
            with runner._lock:
                runner._close_locked()
            self.assertIsNone(process_stamp(proxy_pid))

            st, turn2 = req("POST", f"/api/threads/{tid}/turns", {"prompt": "补充错误码说明"})
            self.assertEqual(st, 200)
            self.assertTrue(turn2["completed"])
            self.assertIn("HTTP_BACKEND_PROMPT", turn2["reply"])
            self.assertIn("补充错误码说明", turn2["reply"])

            # 6. Pause blocks new turns until resumed
            st, _ = req("POST", "/api/control", {"action": "pause"})
            self.assertEqual(st, 200)
            st, blocked = req("POST", f"/api/threads/{tid}/turns", {"prompt": "should block"})
            self.assertEqual(st, 400)
            self.assertIn("paused", blocked["error"])
            st, _ = req("POST", "/api/control", {"action": "resume"})
            self.assertEqual(st, 200)

            # 7. Bootstrap & traces reflect full activity
            st, boot = req("GET", "/api/bootstrap")
            self.assertEqual(st, 200)
            self.assertEqual(len(boot["threads"]), 1)
            self.assertGreaterEqual(len(boot["traces"]), 4)
        finally:
            server.shutdown()
            server.server_close()
            runner.close()
            t.join(timeout=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
