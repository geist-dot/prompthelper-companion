"""Isolated startup and event cursor regressions; never contacts the default service."""
import json
import gc
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from http.client import HTTPConnection
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import companion
import companion_mcp
import companion_runner
from companion_store import CompanionStore

class StartupRegression(unittest.TestCase):
    def test_stale_pid_skips_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = companion.state_file_path(root)
            path.parent.mkdir()
            path.write_text(json.dumps({"pid": 2147483647, "port": 1, "token": "x"}))
            with mock.patch.object(companion_mcp, "HTTPConnection", side_effect=AssertionError("network probe")):
                self.assertIsNone(companion_mcp._probe_server(root))

    def test_discovery_timeout_falls_back(self):
        with mock.patch.object(companion_runner.os, "name", "nt"), mock.patch.object(companion_runner.subprocess, "CREATE_NO_WINDOW", 0, create=True), mock.patch.object(companion_runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("ps", 1)), mock.patch.object(companion_runner.shutil, "which", return_value="fallback"), mock.patch.dict(os.environ, {"PROMPT_HELPER_REAL_CODEX": ""}):
            self.assertEqual(companion_runner.discover_codex_executable(), "fallback")

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell & Win32 launcher regression test")
    def test_powershell_start_stale_state_and_launcher_exit(self):
        import shutil
        with tempfile.TemporaryDirectory(prefix="companion launch space ") as tmp:
            base = Path(tmp)
            root = base / "data with spaces"
            state = companion.state_file_path(root)
            state.parent.mkdir(parents=True)
            state.write_text(json.dumps({"pid": 2147483647, "port": 1, "token": "x"}))
            env = os.environ.copy()
            env["PROMPT_HELPER_PROXY_EXE"] = sys.executable
            cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "Start-Companion.ps1"), "-DataRoot", str(root), "-Port", "0", "-NoWindow"]
            start = time.monotonic()
            with (base / "test-output.log").open("wb") as output, (base / "test-error.log").open("wb") as error:
                result = subprocess.run(cmd, stdout=output, stderr=error, timeout=15, env=env)
            elapsed = time.monotonic() - start
            info = None
            try:
                self.assertEqual(result.returncode, 0, (base / "test-error.log").read_text(errors="replace"))
                info = json.loads(state.read_text())
                self.assertTrue(companion.pid_alive(info["pid"]))
                print("TIMINGS stale_powershell=%.3f" % elapsed, flush=True)
            finally:
                if info:
                    conn = HTTPConnection("127.0.0.1", info["port"], timeout=2)
                    conn.request("POST", "/api/control", body=b'{"action":"stop"}', headers={"X-Companion-Token": info["token"], "Content-Type": "application/json"})
                    conn.getresponse().read(); conn.close()
                    for _ in range(100):
                        if not companion.pid_alive(info["pid"]): break
                        time.sleep(.05)
            outputs_dir = ROOT.parents[3] / "outputs" if len(ROOT.parents) > 3 else None
            prebuilt = None
            if outputs_dir and outputs_dir.is_dir():
                prebuilt = next((x / "PromptHelperCompanion.exe" for x in outputs_dir.iterdir() if (x / "PromptHelperCompanion.exe").exists()), None)
            launcher_exe = base / "PromptHelperCompanion.exe"
            if prebuilt is not None:
                shutil.copy2(prebuilt, launcher_exe)
            else:
                launcher_cs = ROOT.parent / "prompt-proxy" / "PromptHelperCompanionLauncher.cs"
                csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
                compile_res = subprocess.run(
                    [str(csc), "/nologo", "/codepage:65001", "/target:winexe", f"/out:{launcher_exe}", str(launcher_cs)],
                    capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(compile_res.returncode, 0, compile_res.stdout + compile_res.stderr)
            (base / "companion").mkdir()
            child_file = base / "child.pid"
            script = "Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile -Command Start-Sleep -Seconds 20' -PassThru | ForEach-Object { $_.Id | Set-Content -LiteralPath '" + str(child_file).replace("'", "''") + "' }; exit 0\n"
            (base / "companion" / "Start-Companion.ps1").write_text(script)
            t = time.monotonic()
            try:
                process = subprocess.run([str(base / "PromptHelperCompanion.exe")], timeout=5)
                self.assertEqual(process.returncode, 0)
                child_pid = int(child_file.read_text().strip())
                self.assertTrue(companion.pid_alive(child_pid))
                print("TIMINGS launcher_exit_with_live_child=%.3f" % (time.monotonic() - t), flush=True)
            finally:
                if child_file.exists():
                    child_pid = int(child_file.read_text().strip())
                    if companion.pid_alive(child_pid):
                        os.kill(child_pid, 15)
                        for _ in range(40):
                            if not companion.pid_alive(child_pid):
                                break
                            time.sleep(.05)

    def test_signal_shutdown_releases_instance_lock(self):
        with tempfile.TemporaryDirectory(prefix="companion-signal-") as tmp:
            root = Path(tmp) / "data"
            args = [sys.executable, "-B", str(ROOT / "companion.py"), "--data-root", str(root), "serve", "--port", "0", "--proxy-exe", sys.executable, "--real-codex", sys.executable, "--codex-home", tmp]
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            first = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
            second = None
            def wait_healthy(proc):
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    if proc.poll() is not None: self.fail("server exited before readiness")
                    info = companion.healthy_server(root)
                    if info and info["pid"] == proc.pid: return info
                    time.sleep(.05)
                self.fail("isolated server did not start")
            try:
                wait_healthy(first)
                first.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                self.assertEqual(first.wait(timeout=5), 0)
                self.assertFalse(companion.state_file_path(root).exists())
                second = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
                wait_healthy(second)
                second.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                self.assertEqual(second.wait(timeout=5), 0)
            finally:
                for proc in (first, second):
                    if proc is not None and proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)

    def test_concurrent_start_cursor_and_recovery_isolation(self):
        with tempfile.TemporaryDirectory(prefix="companion-regression-") as tmp:
            root = Path(tmp) / "data"
            store = CompanionStore(root, codex_home=Path(tmp))
            with store._connect() as db:
                db.executemany("INSERT INTO events(type,payload_json,created_at) VALUES (?,?,?)", [("old", "{}", 0)] * 40000)
            db.close()
            args = [sys.executable, "-B", str(ROOT / "companion.py"), "--data-root", str(root), "serve", "--port", "0", "--proxy-exe", sys.executable, "--real-codex", sys.executable, "--codex-home", tmp]
            start = time.monotonic()
            procs = [subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for _ in range(4)]
            state = companion.state_file_path(root)
            try:
                while time.monotonic() - start < 12:
                    if state.exists():
                        info = companion.healthy_server(root)
                        if info: break
                    time.sleep(.03)
                else: self.fail("service failed to start")
                cold = time.monotonic() - start
                for proc in procs:
                    if proc.pid != info["pid"]:
                        self.assertEqual(proc.wait(timeout=5), 0, proc.stderr.read().decode(errors="replace"))
                initial = state.read_bytes()
                t = time.monotonic()
                duplicate = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5)
                hot = time.monotonic() - t
                self.assertEqual(duplicate.returncode, 0, duplicate.stderr)
                self.assertEqual(initial, state.read_bytes())
                headers = {"X-Companion-Token": info["token"]}
                conn = HTTPConnection("127.0.0.1", info["port"], timeout=3)
                t = time.monotonic(); conn.request("GET", "/api/bootstrap", headers=headers)
                resp = conn.getresponse(); boot = json.loads(resp.read()); bootstrap = time.monotonic() - t
                self.assertEqual(boot["latest_event_seq"], 0)
                with store._connect() as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
                db.close()
                conn.close(); conn = HTTPConnection("127.0.0.1", info["port"], timeout=3)
                payload = json.dumps({"path": tmp})
                conn.request("POST", "/api/projects", body=payload, headers={**headers, "Content-Type": "application/json"})
                self.assertEqual(conn.getresponse().status, 201)
                conn.close(); conn = HTTPConnection("127.0.0.1", info["port"], timeout=3)
                t = time.monotonic(); conn.request("GET", "/api/events?since=0", headers=headers)
                resp = conn.getresponse(); lines = [resp.readline() for _ in range(4)]; sse = time.monotonic() - t
                self.assertIn(b"projects_updated", b"".join(lines)); self.assertNotIn(b"old", b"".join(lines)); conn.close()
                store.create_thread_record(thread_id="active", project_path=tmp, profile_id="p", profile_name="p", origin="codex", sandbox="read-only", approval_policy="never", title="active", state="running")
                duplicate = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5)
                self.assertEqual(duplicate.returncode, 0)
                self.assertEqual(store.get_thread("active")["state"], "running")
                print("TIMINGS cold=%.3f hot=%.3f bootstrap_40k=%.3f sse_increment=%.3f" % (cold, hot, bootstrap, sse), flush=True)
            finally:
                for proc in procs:
                    if proc.poll() is None: proc.kill()
                for proc in procs:
                    proc.wait(timeout=5)
                    if proc.stderr: proc.stderr.close()
                gc.collect()

if __name__ == "__main__": unittest.main()
