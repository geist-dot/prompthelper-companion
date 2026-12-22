"""Headless Codex app-server runner via prompt-proxy.exe with Windows Job Object tree ownership."""
from __future__ import annotations

import ctypes
import json
import ntpath
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from companion_store import (
    CompanionStore,
    AUDIT_PROFILE_ID,
    VALID_APPROVALS,
    VALID_ORIGINS,
    VALID_SANDBOXES,
)


_SHELL_PREFIX = re.compile(
    r'''^\s*(?:"([^"]+)"|'([^']+)'|([^\s"']+))\s+'''
    r'''(?:(?:[-/][\w:-]+|bypass|remotesigned|restricted|unrestricted|hidden)\s+)*?'''
    r'''(-command|/c)\s+''', re.IGNORECASE,
)
_READ_COMMANDS = {"get-content", "select-string", "rg", "cat", "type", "head", "tail", "get-childitem"}
_WORDS = re.compile(r'''"[^"]*"|'[^']*'|[|;&]+|[^\s"'|;&]+''')


def _command_body(raw: str | list) -> str:
    if isinstance(raw, list):
        # The shell executable may be a single argv entry containing spaces.
        if not raw:
            return ""
        exe = str(raw[0]).strip('"')
        if ntpath.basename(exe).lower().removesuffix(".exe") in ("pwsh", "powershell", "cmd"):
            text = " ".join([f'"{exe}"', *map(str, raw[1:])])
        else:
            return subprocess.list2cmdline([str(arg) for arg in raw])
    else:
        text = str(raw).strip()
    match = _SHELL_PREFIX.match(text)
    if match:
        exe = ntpath.basename(next(x for x in match.groups()[:3] if x)).lower().removesuffix(".exe")
        switch = match[4].lower()
        if (exe in ("powershell", "pwsh") and switch == "-command") or (exe == "cmd" and switch == "/c"):
            text = text[match.end():].strip()
            if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
                text = text[1:-1].strip()
    return text


def _read_operands(body: str) -> list[str]:
    # Recognize literal read operations only. Unknown stages, redirection and
    # shell expansion stay SHELL nodes; no part of the command is executed.
    if any(c in body for c in ('\n', '\r', '>', '<', '$', chr(96), '(', ')', '{', '}')):
        return []
    stages = [[]]
    for token in _WORDS.findall(body):
        if token in ("|", ";", "&&", "||"):
            stages.append([])
        elif token.startswith(("&", "|", ";")):
            return []
        else:
            stages[-1].append(token.strip("\"'"))

    operands = []
    for stage in stages:
        if not stage:
            return []
        verb = stage[0].lower()
        if verb == "select-object" and len(stages) > 1:
            continue
        if verb not in _READ_COMMANDS:
            return []
        needs_pattern = verb in ("rg", "select-string") and not any(
            arg.lower() in ("-pattern", "-e", "--regexp", "--files") for arg in stage[1:]
        )
        skip_value = False
        for arg in stage[1:]:
            if skip_value:
                skip_value = False
                continue
            if arg.lower() in ("-pattern", "-e", "--regexp"):
                needs_pattern, skip_value = False, True
            elif arg.lower() in ("-g", "--glob", "-totalcount", "-first", "-last", "-encoding",
                                 "-context", "-filter", "-include", "-exclude") or (
                arg == "-n" and verb in ("head", "tail")
            ):
                skip_value = True
            elif arg in ("--pre", "--hostname-bin") or arg.startswith(("--pre=", "--hostname-bin=")):
                return []
            elif arg.lower() in ("-outfile", "-outvariable"):
                return []
            elif arg.startswith("-"):
                continue
            elif needs_pattern:
                needs_pattern = False
            else:
                operands.extend(p for p in arg.split(",") if p)
    return operands


def _project_read_files(project: str, operands: list[str]) -> list[Path]:
    root = Path(project).resolve()
    result = []
    missing = set()
    candidates = []
    for operand in operands:
        if any(c in operand for c in "*?[]") or operand.startswith(("//", "\\\\")):
            continue
        path = Path(operand)
        candidate = root / path
        try:
            relative = candidate.resolve().relative_to(root)
            if candidate.is_file():
                candidates.append(relative)
            elif operand == path.name and not candidate.exists():
                missing.add(path.name)
                candidates.append(path.name)
        except (OSError, ValueError, RuntimeError):
            continue
    # Bare names may refer to nested files. Refuse ambiguous matches.
    matches = {}
    if missing:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", ".venv")]
            for name in missing.intersection(files):
                path = Path(folder) / name
                try:
                    rel = path.resolve().relative_to(root)
                    if path.is_file():
                        matches[name] = rel if name not in matches else None
                except (OSError, ValueError, RuntimeError):
                    continue
    for candidate in candidates:
        rel = matches.get(candidate) if isinstance(candidate, str) else candidate
        if rel is not None and rel not in result:
            result.append(rel)
            if len(result) == 4:
                break
    return result


class ProcessJob:
    """Process-tree ownership: Windows Job Object on NT, process-group signaling on POSIX."""

    def __init__(self, proc: subprocess.Popen[bytes]):
        self.handle: int | None = None
        self.kernel = None
        self.pgid: int | None = None
        if os.name != "nt":
            try:
                self.pgid = os.getpgid(proc.pid)
            except OSError:
                self.pgid = None
            return
        from ctypes import wintypes as w

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, w.LPCWSTR)
        k.CreateJobObjectW.restype = w.HANDLE
        k.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
        k.TerminateJobObject.argtypes = (w.HANDLE, w.UINT)
        k.CloseHandle.argtypes = (w.HANDLE,)
        k.SetInformationJobObject.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)

        class Basic(ctypes.Structure):
            _fields_ = [
                ("process_time", ctypes.c_int64),
                ("job_time", ctypes.c_int64),
                ("flags", w.DWORD),
                ("minimum", ctypes.c_size_t),
                ("maximum", ctypes.c_size_t),
                ("active", w.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", w.DWORD),
                ("scheduling", w.DWORD),
            ]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("basic", Basic),
                ("io", IO),
                ("process_limit", ctypes.c_size_t),
                ("job_limit", ctypes.c_size_t),
                ("process_peak", ctypes.c_size_t),
                ("job_peak", ctypes.c_size_t),
            ]

        handle = k.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = Extended()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)) or not k.AssignProcessToJobObject(
            handle, int(proc._handle)
        ):
            err = ctypes.get_last_error()
            k.CloseHandle(handle)
            raise ctypes.WinError(err)
        self.kernel = k
        self.handle = handle

    def terminate(self) -> None:
        if self.handle and self.kernel:
            self.kernel.TerminateJobObject(self.handle, 1)
        elif self.pgid is not None and os.name != "nt":
            import signal
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.pgid, sig)
                except ProcessLookupError:
                    break
                except OSError:
                    break

    def close(self) -> None:
        if self.handle and self.kernel:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
        self.pgid = None


def process_stamp(pid: int | None) -> str | None:
    """Return OS creation timestamp only if the process is still active (guards against PID reuse)."""
    if not pid:
        return None
    if os.name == "nt":
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:
                return None
            values = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in values)):
                return None
            return str((values[0].dwHighDateTime << 32) | values[0].dwLowDateTime)
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    stat_file = Path(f"/proc/{pid}/stat")
    if stat_file.is_file():
        try:
            raw = stat_file.read_text(encoding="utf-8", errors="ignore")
            after = raw[raw.rfind(")") + 2 :].split()
            if after and after[0] == "Z":
                return None
            if len(after) > 19:
                return f"posix:{pid}:{after[19]}"
        except OSError:
            return None
    try:
        out = subprocess.run(["ps", "-o", "state=,lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
        text = out.stdout.strip()
        if not text or text.startswith("Z"):
            return None
        return f"posix:{pid}:{text}"
    except Exception:
        return f"posix:{pid}"


def discover_codex_executable() -> str:
    env_override = os.environ.get("PROMPT_HELPER_REAL_CODEX")
    if env_override and Path(env_override).exists():
        return str(Path(env_override).resolve())
    if os.name == "nt":
        cmd = (
            "(Get-AppxPackage -Name 'OpenAI.Codex' | Sort-Object Version -Descending | Select-Object -First 1).InstallLocation"
        )
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", cmd],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW, check=True,
            )
            loc = out.stdout.strip()
            if loc:
                candidate = Path(loc) / "app" / "resources" / "codex.exe"
                if candidate.is_file():
                    return str(candidate)
        except Exception:
            pass
    found = shutil.which("codex.exe") or shutil.which("codex")
    if found:
        return found
    if os.name == "nt":
        for root in (Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps", Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "WindowsApps"):
            try:
                candidates = sorted(root.glob("OpenAI.Codex_*/app/resources/codex.exe"), reverse=True)
                for candidate in candidates:
                    if candidate.is_file():
                        return str(candidate)
            except OSError:
                pass
    raise FileNotFoundError("Could not locate official codex.exe runtime")


def app_server_command(proxy_exe: Path) -> list[str]:
    if proxy_exe.suffix.lower() == ".py":
        command = [sys.executable, "-B", "-u", str(proxy_exe)]
    else:
        command = [str(proxy_exe)]
    sandbox = os.environ.get("PROMPT_HELPER_WINDOWS_SANDBOX")
    if os.name == "nt" and sandbox:
        if sandbox not in {"mxc", "elevated", "unelevated"}:
            raise ValueError("Invalid Companion Windows sandbox implementation")
        command += ["-c", f"windows.sandbox={sandbox}"]
    return command + ["app-server", "--listen", "stdio://"]


class CompanionRunner:
    """Manages a persistent headless prompt-proxy -> codex app-server stdio session."""

    def __init__(
        self,
        store: CompanionStore,
        proxy_exe: Path,
        real_codex_exe: str | None = None,
        codex_home: Path | None = None,
        runtime_dir: Path | None = None,
    ):
        self.store = store
        self.proxy_src = Path(proxy_exe).resolve()
        self.real_codex_exe = real_codex_exe
        self._codex_lock = threading.Lock()
        self.codex_home = Path(codex_home).resolve() if codex_home else (Path.home() / ".codex")
        self.runtime_dir = Path(runtime_dir).resolve() if runtime_dir else (store.data_root / "companion-runtime")
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._job: ProcessJob | None = None
        self._stamp: str | None = None
        self._seq = 0
        self._pending: dict[int, dict[str, Any]] = {}
        self._loaded_threads: set[str] = set()
        self._turn_waiters: dict[str, dict[str, Any]] = {}
        self._client_name: str = "Codex Desktop"
        self._initialized = False
        self._stopping = False
        if not real_codex_exe:
            threading.Thread(target=self._prewarm_codex, daemon=True).start()

    def _prewarm_codex(self) -> None:
        try:
            self._resolve_codex()
        except Exception:
            pass

    def _resolve_codex(self) -> str:
        with self._codex_lock:
            if not self.real_codex_exe or not Path(self.real_codex_exe).is_file():
                self.real_codex_exe = discover_codex_executable()
            return self.real_codex_exe

    def _prepare_proxy(self) -> Path:
        target_name = "prompt_proxy.py" if self.proxy_src.suffix.lower() == ".py" else "prompt-proxy.exe"
        target_proxy = self.runtime_dir / target_name
        if not target_proxy.exists() or target_proxy.read_bytes() != self.proxy_src.read_bytes():
            shutil.copy2(self.proxy_src, target_proxy)
        cfg_path = self.runtime_dir / "proxy-config.json"
        cfg_path.write_text(
            json.dumps(
                {"realExecutable": self._resolve_codex(), "dataRoot": str(self.store.data_root)},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return target_proxy

    def is_running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def ensure_started(self, client_name: str = "Codex Desktop") -> None:
        with self._lock:
            if self._stopping:
                raise RuntimeError("Companion runner is shutting down")
            if self._proc is not None and self._proc.poll() is None and self._initialized:
                return
            self._close_locked()
            proxy_exe = self._prepare_proxy()
            env = os.environ.copy()
            env["CODEX_HOME"] = str(self.codex_home)
            env["PYTHONIOENCODING"] = "utf-8"
            popen_kwargs: dict[str, Any] = {
                "cwd": str(self.runtime_dir),
                "env": env,
                "stdin": subprocess.PIPE,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            else:
                popen_kwargs["start_new_session"] = True
            proc = subprocess.Popen(app_server_command(proxy_exe), **popen_kwargs)
            try:
                job = ProcessJob(proc)
            except OSError:
                proc.kill()
                proc.wait()
                raise
            self._proc = proc
            self._job = job
            self._stamp = process_stamp(proc.pid)
            self._loaded_threads.clear()
            self._client_name = client_name
            threading.Thread(target=self._read_stdout, args=(proc,), daemon=True, name="companion-rpc-stdout").start()
            threading.Thread(target=self._read_stderr, args=(proc,), daemon=True, name="companion-rpc-stderr").start()

        # Perform JSON-RPC handshake outside lock
        self.rpc_call(
            "initialize",
            {"clientInfo": {"name": client_name, "version": "0.1.0"}},
            timeout=15.0,
        )
        self.rpc_notify("initialized", {})
        with self._lock:
            self._initialized = True

    def _read_stdout(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "id" in msg and ("result" in msg or "error" in msg):
                with self._lock:
                    entry = self._pending.pop(msg["id"], None)
                if entry:
                    entry["resp"] = msg
                    entry["ev"].set()
            elif "method" in msg:
                self._handle_notification(msg["method"], msg.get("params") or {})
        # Process exited unexpectedly -> wake all pending RPCs and turn waiters
        with self._lock:
            for entry in self._pending.values():
                entry["resp"] = {"error": {"code": -32000, "message": "Backend process exited"}}
                entry["ev"].set()
            self._pending.clear()
            for tid, waiter in list(self._turn_waiters.items()):
                waiter["status"] = "failed"
                waiter["error"] = "Backend process exited"
                waiter["ev"].set()
                self.store.update_thread(tid, state="failed", active_turn_id=None, error_note="Backend process exited")
            self._turn_waiters.clear()
            if self._proc is proc:
                self._initialized = False

    def _read_stderr(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stderr is not None
        for _ in iter(proc.stderr.readline, b""):
            pass

    def _record_item_artifacts(self, tid: str, item: dict[str, Any], status: str) -> str | None:
        itype = str(item.get("type") or "")
        low = itype.lower()
        if "file" in low or "patch" in low:
            project = (self.store.get_thread(tid) or {}).get("project_path")

            def record_file(kind: str, raw: str) -> None:
                is_win_style = ("\\" in raw) or bool(ntpath.splitdrive(raw)[0])
                path_mod = ntpath if (os.name == "nt" or is_win_style) else os.path
                path = path_mod.normpath(raw)
                label = path_mod.basename(path) or "file"
                if path_mod.isabs(path) and project:
                    try:
                        path = path_mod.relpath(path, project)
                    except ValueError:  # Different drive or UNC share
                        path = label
                if path_mod.splitdrive(path)[0] or path_mod.isabs(path) or path.split(path_mod.sep)[0] == "..":
                    path = label
                group = path_mod.basename(path_mod.dirname(path)) or "root"
                rel_path = path.replace(path_mod.sep, "/")
                if status == "active":
                    ctx = self.store.record_context_files(tid, [rel_path], op="edit")
                    self.store.emit("context_read", {**ctx, "file": rel_path, "op": "edit"})
                self.store.upsert_artifact(
                    tid, kind, label, rel_path, status=status,
                    artifact_id=self.store.artifact_id(tid, kind, raw), group_name=group,
                )

            changes = item.get("changes")
            if isinstance(changes, list) and changes:
                for ch in changes[:24]:
                    if not isinstance(ch, dict):
                        continue
                    raw_path = str(ch.get("path") or ch.get("file_path") or "").strip()
                    if not raw_path:
                        continue
                    ck = str(ch.get("kind") or ch.get("type") or "update").lower()
                    kind = "file_add" if "add" in ck or "create" in ck else ("file_del" if "del" in ck else "file_edit")
                    record_file(kind, raw_path)
            else:
                raw_path = str(item.get("path") or item.get("file_path") or "").strip()
                if raw_path:
                    record_file("file_edit", raw_path)
        elif "command" in low or "exec" in low:
            cmd = item.get("command") or item.get("cmd") or ""
            cmd_str = _command_body(cmd)
            if cmd_str:
                operands = _read_operands(cmd_str)
                project = (self.store.get_thread(tid) or {}).get("project_path") if operands else None
                files = _project_read_files(project, operands) if project else []
                if files:
                    if status == "active":
                        paths = [path.as_posix() for path in files]
                        ctx = self.store.record_context_files(tid, paths, op="read")
                        self.store.emit("context_read", {**ctx, "file": paths[-1], "op": "read"})
                    for path in files:
                        self.store.upsert_artifact(
                            tid, "file_read", path.name, path.as_posix(), status=status,
                            group_name=path.parent.name or "root",
                        )
                    return "读取 " + "、".join(path.name for path in files)[:40]
                short = cmd_str.split("\n", 1)[0][:32]
                raw = " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd)
                self.store.upsert_artifact(
                    tid, "command", short, cmd_str, status=status, ref_context=cmd_str,
                    artifact_id=self.store.artifact_id(tid, "command", raw.strip()),
                )
                return f"执行 {short}"
        elif "tool" in low or "mcp" in low:
            name = str(item.get("tool") or item.get("name") or itype).strip()
            if name:
                inputs = [item.get(key) for key in ("arguments", "input", "args", "params") if key in item]
                context = name + " " + json.dumps(inputs, ensure_ascii=False)
                self.store.upsert_artifact(tid, "tool", name[:32], name, status=status, ref_context=context)

    def _handle_notification(self, method: str, params: dict[str, Any]) -> None:
        tid = params.get("threadId")
        if not tid and isinstance(params.get("turn"), dict):
            tid = params["turn"].get("threadId")

        if method == "turn/started" and tid:
            self.store.emit("stage_changed", {"thread_id": tid, "stage": "thinking", "detail": "正在分析任务"})
        elif method == "item/started" and tid:
            item = params.get("item") or {}
            itype = str(item.get("type") or "")
            if itype == "agentMessage":
                self.store.emit("stage_changed", {"thread_id": tid, "stage": "writing", "detail": "正在生成回复"})
            elif itype:
                label = item.get("name") or item.get("command") or itype
                summary = self._record_item_artifacts(tid, item, "active") or f"执行 {str(label)[:40]}"
                self.store.emit("stage_changed", {"thread_id": tid, "stage": "tool", "detail": summary})
        elif method == "item/agentMessage/delta":
            delta = params.get("delta")
            if isinstance(delta, str) and tid:
                with self._lock:
                    waiter = self._turn_waiters.get(tid)
                    if waiter is not None:
                        waiter["deltas"].append(delta)
                self.store.emit("delta", {"thread_id": tid, "delta": delta})
        elif method == "item/completed":
            item = params.get("item") or {}
            itype = str(item.get("type") or "")
            if itype == "agentMessage" and isinstance(item.get("text"), str) and tid:
                with self._lock:
                    waiter = self._turn_waiters.get(tid)
                    if waiter is not None:
                        waiter["final_text"] = item["text"]
            elif itype and tid:
                st = "error" if str(item.get("status") or "").lower() in ("failed", "error") else "done"
                self._record_item_artifacts(tid, item, st)
        elif method == "thread/tokenUsage/updated" and tid:
            usage = params.get("tokenUsage")
            if isinstance(usage, dict):
                self.store.update_thread(tid, token_usage=usage)
        elif method == "turn/completed" and tid:
            turn = params.get("turn") or {}
            turn_status = turn.get("status", "completed")
            with self._lock:
                waiter = self._turn_waiters.pop(tid, None)
            reply = ""
            if waiter:
                reply = waiter["final_text"] if waiter["final_text"] is not None else "".join(waiter["deltas"])
            final_state = "idle" if turn_status == "completed" else ("idle" if turn_status == "interrupted" else "failed")
            err_note = None if turn_status == "completed" else (
                "Turn interrupted" if turn_status == "interrupted" else str(turn.get("error") or turn_status)
            )
            self.store.update_thread(
                tid,
                state=final_state,
                active_turn_id=None,
                last_reply=reply,
                error_note=err_note,
            )
            if self.store.get_context_state()["thread_id"] == tid:
                ctx = self.store.set_context_state(mode="synced")
                self.store.emit("context_sync", ctx)
            preview = reply.strip().replace("\n", " ")[:90]
            if preview:
                self.store.upsert_artifact(
                    tid,
                    "output",
                    preview[:26] + ("…" if len(preview) > 26 else ""),
                    preview,
                    status="done" if turn_status == "completed" else "error",
                    ref_context="",
                )
            self.store.add_trace(
                "codex",
                preview or f"轮次结束 ({turn_status})",
                f"status: {turn_status}",
                thread_id=tid,
            )
            if waiter:
                waiter["status"] = turn_status
                waiter["reply"] = reply
                waiter["ev"].set()

    def rpc_call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None or self._proc.stdin is None:
                raise RuntimeError("Backend app-server is not running")
            self._seq += 1
            req_id = self._seq
            ev = threading.Event()
            entry: dict[str, Any] = {"ev": ev, "resp": None}
            self._pending[req_id] = entry
            payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
            self._proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            self._proc.stdin.flush()
        if not ev.wait(timeout):
            with self._lock:
                self._pending.pop(req_id, None)
            raise TimeoutError(f"RPC timeout: {method}")
        resp = entry["resp"]
        if not resp:
            raise RuntimeError(f"Empty RPC response: {method}")
        if resp.get("error") is not None:
            raise RuntimeError(f"RPC error ({method}): {resp['error']}")
        return resp.get("result")

    def rpc_notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None or self._proc.stdin is None:
                raise RuntimeError("Backend app-server is not running")
            payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
            self._proc.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            self._proc.stdin.flush()

    def _effective_permissions(
        self,
        profile: dict[str, Any],
        sandbox_override: str | None,
        approval_override: str | None,
    ) -> tuple[str, str]:
        if profile.get("id") == AUDIT_PROFILE_ID:
            if sandbox_override not in (None, "read-only") or approval_override not in (None, "never"):
                raise ValueError("Audit profile builtin-audit requires sandbox='read-only' and approval_policy='never'")
            return "read-only", "never"
        defaults = self.store.get_permissions()
        sandbox = sandbox_override or profile.get("sandbox") or defaults["sandbox"]
        approval = approval_override or profile.get("approvalPolicy") or defaults["approvalPolicy"]
        if sandbox not in VALID_SANDBOXES:
            raise ValueError(f"Invalid sandbox: {sandbox}")
        if approval not in VALID_APPROVALS:
            raise ValueError(f"Invalid approvalPolicy: {approval}")
        return sandbox, approval

    def _build_early_origin(self, origin: str) -> dict[str, Any] | None:
        if origin == "work":
            return {
                "before": {"present": False, "serviceName": None},
                "after": {"present": True, "serviceName": "codex_work_desktop"},
            }
        if origin == "codex":
            return {
                "before": {"present": False, "serviceName": None},
                "after": {"present": False, "serviceName": None},
            }
        return None

    def start_thread(
        self,
        *,
        project: str,
        prompt: str,
        profile_id: str | None = None,
        origin: str | None = None,
        sandbox: str | None = None,
        approval_policy: str | None = None,
        model: str | None = None,
        title: str | None = None,
        actor: str = "antigravity",
        wait: bool = True,
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        if self.store.is_paused():
            raise RuntimeError("Codex companion is paused; resume before starting a thread")
        prompt_text = (prompt or "").strip()
        if not prompt_text:
            raise ValueError("prompt is required")

        project_id, project_path = self.store.resolve_project(project)
        profile = dict(self.store.find_profile(profile_id))
        chosen_origin = origin or profile.get("origin") or "codex"
        if chosen_origin not in VALID_ORIGINS:
            raise ValueError(f"Invalid origin: {chosen_origin}")
        profile["origin"] = chosen_origin
        eff_sandbox, eff_approval = self._effective_permissions(profile, sandbox, approval_policy)

        self.ensure_started(client_name="Codex Desktop")

        reserve_params: dict[str, Any] = {"profile": profile}
        early = self._build_early_origin(chosen_origin)
        if early is not None:
            reserve_params["earlyOrigin"] = early
        reservation = self.rpc_call("prompt-helper/creation.reserve", reserve_params)
        ticket = reservation["ticket"]

        start_params: dict[str, Any] = {
            "cwd": project_path,
            "sandbox": eff_sandbox,
            "approvalPolicy": eff_approval,
            "developerInstructions": f"<prompt-helper-reservation>{ticket}</prompt-helper-reservation>",
        }
        if chosen_origin == "work":
            start_params["serviceName"] = "codex_work_desktop"
        resolved_model = (model or "").strip() or "gpt-6.2-sol"
        start_params["model"] = resolved_model

        started = self.rpc_call("thread/start", start_params)
        thread_obj = started["thread"]
        tid = thread_obj["id"]
        with self._lock:
            self._loaded_threads.add(tid)

        short_title = (title or prompt_text.splitlines()[0])[:80]
        self.store.create_thread_record(
            thread_id=tid,
            project_id=project_id,
            project_path=project_path,
            profile_id=profile["id"],
            profile_name=profile["name"],
            origin=chosen_origin,
            sandbox=eff_sandbox,
            approval_policy=eff_approval,
            model=resolved_model or started.get("model"),
            title=short_title,
            state="starting",
            last_prompt=prompt_text,
        )
        ctx = self.store.set_context_state(thread_id=tid, project_path=project_path, profile_name=profile["name"], mode="mount")
        self.store.emit("context_sync", ctx)
        self.store.add_trace(
            actor,
            f"新建副手会话：{short_title}",
            f"profile: {profile['name']} · {eff_sandbox}",
            thread_id=tid,
        )

        return self._run_turn(tid, prompt_text, wait=wait, timeout=timeout)

    def continue_thread(
        self,
        *,
        thread_id: str,
        prompt: str,
        actor: str = "antigravity",
        wait: bool = True,
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        if self.store.is_paused():
            raise RuntimeError("Codex companion is paused; resume before continuing a thread")
        prompt_text = (prompt or "").strip()
        if not prompt_text:
            raise ValueError("prompt is required")
        record = self.store.get_thread(thread_id)
        if not record:
            raise ValueError(f"Thread not found: {thread_id}")
        if record["state"] in ("starting", "running", "interrupting"):
            raise RuntimeError(f"Thread {thread_id} is currently {record['state']}")
        if record["state"] == "outcome_unknown":
            raise RuntimeError(f"Thread {thread_id} is outcome_unknown; resolve before continuing")

        self.ensure_started(client_name="Codex Desktop")
        with self._lock:
            needs_resume = thread_id not in self._loaded_threads
        if needs_resume:
            self.rpc_call("thread/resume", {"threadId": thread_id})
            with self._lock:
                self._loaded_threads.add(thread_id)

        self.store.update_thread(thread_id, state="starting")
        ctx = self.store.set_context_state(thread_id=thread_id, project_path=record["project_path"], profile_name=record["profile_name"], mode="resume")
        self.store.emit("context_sync", ctx)
        self.store.add_trace(actor, f"续接任务：{prompt_text.splitlines()[0][:72]}", f"thread: {thread_id[:12]}", thread_id=thread_id)
        return self._run_turn(thread_id, prompt_text, wait=wait, timeout=timeout)

    def _run_turn(self, thread_id: str, prompt_text: str, *, wait: bool, timeout: float) -> dict[str, Any]:
        ev = threading.Event()
        waiter: dict[str, Any] = {"ev": ev, "deltas": [], "final_text": None, "status": None, "reply": ""}
        with self._lock:
            self._turn_waiters[thread_id] = waiter
        self.store.update_thread(thread_id, state="running", last_prompt=prompt_text, error_note=None)
        try:
            turn_resp = self.rpc_call(
                "turn/start",
                {
                    "threadId": thread_id,
                    "input": [{"type": "text", "text": prompt_text}],
                },
            )
            turn_id = (turn_resp.get("turn") or {}).get("id")
            if not ev.is_set():
                self.store.update_thread(thread_id, active_turn_id=turn_id)
        except Exception as exc:
            with self._lock:
                self._turn_waiters.pop(thread_id, None)
            self.store.update_thread(thread_id, state="failed", active_turn_id=None, error_note=str(exc))
            raise

        if not wait:
            return {"thread": self.store.get_thread(thread_id), "turn_id": turn_id, "completed": False}

        finished = ev.wait(timeout)
        if not finished:
            self.interrupt_thread(thread_id)
            raise TimeoutError(f"Turn timed out after {timeout}s for thread {thread_id}")
        return {
            "thread": self.store.get_thread(thread_id),
            "turn_id": turn_id,
            "completed": True,
            "status": waiter["status"],
            "reply": waiter["reply"],
        }

    def interrupt_thread(self, thread_id: str) -> dict[str, Any]:
        record = self.store.get_thread(thread_id)
        if not record:
            raise ValueError(f"Thread not found: {thread_id}")
        turn_id = record.get("active_turn_id")
        self.store.update_thread(thread_id, state="interrupting")
        soft_ok = False
        if self.is_running() and turn_id:
            try:
                self.rpc_call("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout=5.0)
                soft_ok = True
            except Exception:
                soft_ok = False
        if not soft_ok:
            # Hard fallback via Job Object process-tree cleanup
            with self._lock:
                self._close_locked()
            self.store.update_thread(thread_id, state="idle", active_turn_id=None, error_note="Interrupted via process tree reset")
        self.store.add_trace("system", "已触发副手轮次中断", "soft-interrupt" if soft_ok else "job-reset", thread_id=thread_id)
        return {"thread_id": thread_id, "soft_interrupt": soft_ok}

    def list_models(self) -> list[dict[str, Any]]:
        self.ensure_started(client_name="Codex Desktop")
        res = self.rpc_call("model/list", {})
        return res.get("data") or res.get("models") or []

    def check_account(self) -> dict[str, Any]:
        self.ensure_started(client_name="Codex Desktop")
        res = self.rpc_call("account/read", {})
        acct = res.get("account") or {}
        return {
            "authenticated": bool(acct),
            "auth_type": acct.get("type"),
            "requires_openai_auth": bool(res.get("requiresOpenaiAuth", True)),
        }

    def _close_locked(self) -> None:
        if self._job is not None:
            try:
                self._job.terminate()
            except OSError:
                pass
            self._job.close()
            self._job = None
        if self._proc is not None:
            for pipe in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
        self._stamp = None
        self._initialized = False
        self._loaded_threads.clear()

    def close(self) -> None:
        with self._lock:
            self._stopping = True
            self._close_locked()
