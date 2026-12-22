#!/usr/bin/env python3
"""Zero-dependency cross-platform stdio prompt proxy (Python equivalent of PromptProxy.cs).

MIT License. Owned local stdio adapter; never sends a model turn on its own.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any
from uuid import uuid4

WORK_PROFILE_ID = "builtin-work"
AUDIT_PROFILE_ID = "builtin-audit"
VALID_ORIGINS = ("native", "codex", "work")
RESERVATION_RE = re.compile(r"<prompt-helper-reservation>([a-f0-9]{32})</prompt-helper-reservation>")
FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
BLOCK_END_RE = re.compile(
    r"^(#{1,3}\s|</?app-context>|<skills_instructions>|</skills_instructions>|<tools>|<permissions instructions>)"
)
THREAD_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")


class PromptProxy:
    def __init__(self, root: Path, real_executable: Path):
        self.root = root.resolve()
        self.real = real_executable.resolve()
        self.output_lock = threading.Lock()
        self.state_lock = threading.RLock()
        self.pending: dict[str, dict[str, Any]] = {}
        self.reservation: dict[str, Any] | None = None
        self.reserved_at: float = 0.0

    @contextmanager
    def locked(self):
        with self.state_lock:
            self.root.mkdir(parents=True, exist_ok=True)
            key = hashlib.sha256(str(self.root).lower().encode("utf-8")).hexdigest()[:16]
            lock_path = self.root / f".prompt-helper-{key}.lock"
            fp = open(lock_path, "a+b")
            acquired = False
            try:
                if fp.seek(0, os.SEEK_END) == 0:
                    fp.write(b"0")
                    fp.flush()
                deadline = time.monotonic() + 10.0
                while True:
                    try:
                        fp.seek(0)
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise OSError("Prompt settings are busy")
                        time.sleep(0.02)
                yield
            finally:
                if acquired:
                    try:
                        fp.seek(0)
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                fp.close()

    def read_json(self, name: str) -> dict[str, Any]:
        path = self.root / name
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}

    def write_json(self, name: str, value: Any) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
        try:
            tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    @staticmethod
    def is_builtin_id(pid: str | None) -> bool:
        return pid in (WORK_PROFILE_ID, AUDIT_PROFILE_ID)

    @staticmethod
    def binding_name(tid: str | None) -> str:
        if not isinstance(tid, str) or not THREAD_ID_RE.fullmatch(tid):
            raise ValueError("Invalid thread ID")
        return str(Path("bindings") / f"{tid}.json")

    def binding(self, tid: str | None) -> dict[str, Any] | None:
        data = self.read_json(self.binding_name(tid))
        return data or None

    def work_profile(self) -> dict[str, Any]:
        text = self.read_json("native-blocks.json").get("workBase")
        if not isinstance(text, str) or not text:
            raise OSError("Built-in Work instructions are missing")
        return {
            "id": WORK_PROFILE_ID,
            "name": "Work 方案",
            "origin": "codex",
            "base": {"mode": "replace", "text": text},
            "developer": {"mode": "native", "text": ""},
            "nontechnical": "native",
            "writing": "native",
        }

    def audit_profile(self) -> dict[str, Any]:
        text = self.read_json("native-blocks.json").get("auditBase")
        if not isinstance(text, str) or not text:
            raise OSError("Built-in Audit instructions are missing")
        return {
            "id": AUDIT_PROFILE_ID,
            "name": "审查结算方案",
            "origin": "codex",
            "base": {"mode": "replace", "text": text},
            "developer": {"mode": "native", "text": ""},
            "nontechnical": "native",
            "writing": "native",
            "sandbox": "read-only",
            "approvalPolicy": "never",
        }

    def custom_profiles(self, settings: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in settings.get("profiles") or []:
            if isinstance(p, dict) and not self.is_builtin_id(p.get("id")):
                out.append(p)
        return out

    def settings(self) -> dict[str, Any]:
        s = self.read_json("profiles.json")
        if not s:
            s = {
                "version": 1,
                "enabled": False,
                "selected": "default",
                "profiles": [
                    {
                        "id": "default",
                        "name": "自定义 / Custom",
                        "base": {"mode": "native", "text": ""},
                        "developer": {"mode": "native", "text": ""},
                        "nontechnical": "native",
                        "writing": "native",
                    }
                ],
            }
        profiles = list(self.custom_profiles(s))
        profiles.append(self.work_profile())
        profiles.append(self.audit_profile())
        s["profiles"] = profiles
        s["bindings"] = {}
        return s

    @staticmethod
    def validate_profile(p: Any) -> None:
        if not isinstance(p, dict):
            raise ValueError("Invalid profile")
        pid = p.get("id")
        name = p.get("name")
        if not isinstance(pid, str) or not pid.strip() or not isinstance(name, str) or not name.strip():
            raise ValueError("Invalid profile")
        if "origin" in p:
            origin = p.get("origin")
            if not isinstance(origin, str) or origin not in VALID_ORIGINS:
                raise ValueError("Invalid profile origin")
        for key in ("base", "developer"):
            field = p.get(key)
            if not isinstance(field, dict):
                raise ValueError("Invalid instruction field")
            mode = field.get("mode")
            text = field.get("text")
            if mode not in ("native", "replace") or not isinstance(text, str) or len(text) > 200000:
                raise ValueError("Invalid instruction field")
        for key in ("nontechnical", "writing"):
            if p.get(key) not in ("native", "on", "off"):
                raise ValueError("Invalid block choice")

    @classmethod
    def validate_settings(cls, s: Any) -> None:
        if not isinstance(s, dict) or not isinstance(s.get("enabled"), bool) or str(s.get("version")) != "1":
            raise ValueError("Invalid settings")
        profiles = s.get("profiles")
        if not isinstance(profiles, list) or not profiles or len(profiles) > 52:
            raise ValueError("Invalid profile list")
        ids: set[str] = set()
        selected_found = False
        for p in profiles:
            cls.validate_profile(p)
            pid = p["id"]
            if pid in ids:
                raise ValueError("Duplicate profile ID")
            ids.add(pid)
            if pid == s.get("selected"):
                selected_found = True
        if not selected_found:
            raise ValueError("Selected profile missing")

    @staticmethod
    def selected_profile(s: dict[str, Any]) -> dict[str, Any] | None:
        if s.get("enabled") is not True:
            return None
        for p in s.get("profiles") or []:
            if isinstance(p, dict) and p.get("id") == s.get("selected"):
                return copy.deepcopy(p)
        raise ValueError("Selected profile missing")

    @staticmethod
    def missing_block(choice: str) -> str:
        if choice == "on":
            raise OSError("Verified instruction template missing")
        return ""

    @staticmethod
    def apply_block(text: str, title: str, choice: str, body: str) -> str:
        if choice == "native":
            return text
        result: list[str] = []
        inside = False
        fence = ""
        count = 0
        for line in text.split("\n"):
            trim = line.lstrip()
            match = FENCE_RE.match(trim)
            if match:
                ch = match.group(1)[0]
                if not fence:
                    fence = ch
                elif fence == ch:
                    fence = ""
            if not fence and line.strip() == f"### {title}":
                count += 1
                if count > 1:
                    raise ValueError(f"Duplicate block: {title}")
                inside = True
                continue
            if inside and not fence and BLOCK_END_RE.match(trim):
                inside = False
            if not inside:
                result.append(line)
        merged = "\n".join(result)
        if choice == "off":
            return merged
        idx = merged.find("</app-context>")
        if idx < 0:
            return merged.rstrip() + "\n\n" + body + "\n"
        return merged[:idx].rstrip() + "\n\n" + body + "\n" + merged[idx:]

    def transform(self, args: dict[str, Any], profile: dict[str, Any], resume: bool) -> dict[str, Any]:
        self.validate_profile(profile)
        nxt = dict(args)
        base = profile["base"]
        dev = profile["developer"]
        if profile.get("id") == AUDIT_PROFILE_ID:
            nxt["sandbox"] = "read-only"
            nxt["approvalPolicy"] = "never"
        if base["mode"] == "replace":
            nxt["baseInstructions"] = base["text"]
        if dev["mode"] == "replace":
            nxt["developerInstructions"] = dev["text"]
        nt = profile["nontechnical"]
        wr = profile["writing"]
        if nt != "native" or wr != "native":
            existing = nxt.get("developerInstructions")
            if existing is None and resume and dev["mode"] == "native":
                resolved = profile.get("resolved")
                existing = resolved.get("developerInstructions") if isinstance(resolved, dict) else None
            if existing is not None and not isinstance(existing, str):
                raise ValueError("Unsupported developer instructions")
            if existing is None and resume and dev["mode"] == "native":
                raise ValueError("Resume instructions unavailable")
            blocks = self.read_json("native-blocks.json")
            text = existing or ""
            nt_body = blocks.get("nontechnical")
            wr_body = blocks.get("writing")
            text = self.apply_block(text, "Non-technical UI", nt, nt_body if isinstance(nt_body, str) else self.missing_block(nt))
            text = self.apply_block(text, "Writing blocks", wr, wr_body if isinstance(wr_body, str) else self.missing_block(wr))
            nxt["developerInstructions"] = text
        return nxt

    @staticmethod
    def json_id(val: Any) -> str:
        return json.dumps(val, separators=(",", ":"), sort_keys=True)

    def emit(self, line: str) -> None:
        with self.output_lock:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    def emit_error(self, req_id: Any, err: Exception) -> None:
        self.emit(json.dumps({"id": req_id, "error": {"code": -32080, "message": f"PROMPT_HELPER: {err}"}}, ensure_ascii=False))

    def handle_custom(self, request: dict[str, Any]) -> bool:
        method = request.get("method")
        if not isinstance(method, str) or not method.startswith("prompt-helper/"):
            return False
        try:
            with self.locked():
                params = request.get("params") if isinstance(request.get("params"), dict) else {}
                if method == "prompt-helper/ping":
                    result: Any = {"version": 1, "transport": "stdio-final", "scope": "local", "root": str(self.root)}
                elif method == "prompt-helper/settings.read":
                    result = self.settings()
                elif method == "prompt-helper/settings.write":
                    s = params.get("settings")
                    self.validate_settings(s)
                    cleaned = dict(s)
                    cleaned.pop("bindings", None)
                    custom = self.custom_profiles(cleaned)
                    if len(custom) > 50:
                        raise ValueError("Invalid profile list")
                    cleaned["profiles"] = custom
                    self.write_json("profiles.json", cleaned)
                    result = self.settings()
                elif method == "prompt-helper/capture.read":
                    result = self.read_json("capture.json")
                elif method == "prompt-helper/thread.profile":
                    result = self.binding(params.get("threadId"))
                elif method == "prompt-helper/creation.reserve":
                    if self.reservation is not None and (time.monotonic() - self.reserved_at) < 60.0:
                        raise OSError("Another creation is in progress")
                    supplied = params.get("profile") if isinstance(params.get("profile"), dict) else None
                    if supplied is not None:
                        self.validate_profile(supplied)
                        pid = supplied["id"]
                        if self.is_builtin_id(pid):
                            auth = self.work_profile() if pid == WORK_PROFILE_ID else self.audit_profile()
                            s_base = supplied["base"]
                            a_base = auth["base"]
                            s_dev = supplied["developer"]
                            modified = (
                                s_base["mode"] != "replace"
                                or s_base["text"] != a_base["text"]
                                or s_dev["mode"] != "native"
                                or s_dev["text"] != ""
                                or supplied["nontechnical"] != "native"
                                or supplied["writing"] != "native"
                            )
                            if pid == AUDIT_PROFILE_ID:
                                if (
                                    modified
                                    or ("origin" in supplied and supplied.get("origin") != "codex")
                                    or (supplied.get("sandbox") is not None and supplied.get("sandbox") != "read-only")
                                    or (supplied.get("approvalPolicy") is not None and supplied.get("approvalPolicy") != "never")
                                ):
                                    raise ValueError("Built-in Audit profile cannot be modified")
                            else:
                                origin = supplied.get("origin")
                                if modified or origin not in ("codex", "work"):
                                    raise ValueError("Built-in profile instructions cannot be modified")
                                auth["origin"] = origin
                            profile = auth
                        else:
                            profile = copy.deepcopy(supplied)
                    else:
                        profile = self.selected_profile(self.settings())
                    if profile is None:
                        raise ValueError("Enable a profile before reserving creation")
                    early = params.get("earlyOrigin") if isinstance(params.get("earlyOrigin"), dict) else None
                    selected_origin = profile.get("origin") or "native"
                    if early is None and selected_origin != "native":
                        raise ValueError("Explicit origin requires early creation evidence")
                    if early is not None:
                        before = early.get("before")
                        after = early.get("after")
                        for entry in (before, after):
                            if not isinstance(entry, dict) or not isinstance(entry.get("present"), bool):
                                raise ValueError("Invalid origin evidence")
                            sn = entry.get("serviceName")
                            if sn is not None and not isinstance(sn, str):
                                raise ValueError("Invalid origin evidence")
                            if not entry["present"] and sn is not None:
                                raise ValueError("Inconsistent origin evidence")
                        if selected_origin == "codex" and after["present"] is True:
                            raise ValueError("Codex origin must be absent before planning")
                        if selected_origin == "work" and (after["present"] is not True or after.get("serviceName") != "codex_work_desktop"):
                            raise ValueError("Work origin is not set before planning")
                    self.reservation = {"ticket": uuid4().hex, "profile": profile, "earlyOrigin": early}
                    self.reserved_at = time.monotonic()
                    result = self.reservation
                elif method == "prompt-helper/creation.cancel":
                    ticket = params.get("ticket")
                    if self.reservation is not None and self.reservation.get("ticket") == ticket:
                        self.reservation = None
                    result = {"ok": True}
                else:
                    raise ValueError("Unsupported helper method")
            self.emit(json.dumps({"id": request.get("id"), "result": result}, ensure_ascii=False))
        except Exception as exc:
            self.emit_error(request.get("id"), exc)
        return True

    def incoming(self, line: str) -> str | None:
        try:
            req = json.loads(line)
        except Exception:
            return line
        if not isinstance(req, dict):
            return line
        if self.handle_custom(req):
            return None
        method = req.get("method")
        args = req.get("params")
        if not isinstance(args, dict):
            return line
        if method == "turn/start" and "threadId" in args:
            binding = self.binding(args.get("threadId"))
            if binding and binding.get("id") == AUDIT_PROFILE_ID:
                sandbox = args.get("sandbox")
                approval = args.get("approvalPolicy")
                policy = args.get("sandboxPolicy")
                bad_sandbox = sandbox is not None and sandbox != "" and sandbox != "read-only"
                bad_approval = approval is not None and approval != "" and approval != "never"
                bad_policy = policy is not None and policy != "" and (not isinstance(policy, dict) or policy.get("type") != "readOnly")
                if bad_sandbox or bad_approval or bad_policy:
                    raise OSError("Audit thread is locked to read-only sandbox and never approval policy")
            return line
        if method not in ("thread/start", "thread/resume"):
            return line

        with self.locked():
            s = self.settings()
            self.validate_settings(s)
            early_origin: dict[str, Any] | None = None
            if method == "thread/start":
                text = args.get("developerInstructions") if isinstance(args.get("developerInstructions"), str) else ""
                marker = RESERVATION_RE.search(text)
                if not marker:
                    if self.selected_profile(s) is not None:
                        raise OSError(
                            "Creation was not reserved by the prompt helper. No thread was created; use the helper-connected local creation path."
                        )
                    return line
                if (
                    self.reservation is None
                    or self.reservation.get("ticket") != marker.group(1)
                    or (time.monotonic() - self.reserved_at) > 60.0
                ):
                    raise OSError("Creation reservation expired; create a new chat")
                selected_origin = self.reservation["profile"].get("origin") or "native"
                actual_service = args.get("serviceName")
                actual_str = actual_service if isinstance(actual_service, str) else None
                desktop_candidate = actual_service is None or actual_str in ("codex_desktop", "Codex Desktop")
                if (selected_origin == "codex" and not desktop_candidate) or (
                    selected_origin == "work" and actual_str != "codex_work_desktop"
                ):
                    self.reservation = None
                    if "serviceName" not in args:
                        observed = "absent"
                    elif actual_service is None:
                        observed = "null"
                    elif actual_str is None:
                        observed = "non-string"
                    else:
                        observed = json.dumps(actual_str[:128] + ("..." if len(actual_str) > 128 else ""), ensure_ascii=False)
                    raise OSError(
                        f"Request source differs from selected profile ({selected_origin}); serviceName={observed}. thread/start was not forwarded. Open a new draft."
                    )
                profile = self.reservation["profile"]
                early_origin = self.reservation.get("earlyOrigin")
                self.reservation = None
                args = dict(args)
                args["developerInstructions"] = text[: marker.start()] + text[marker.end() :]
            else:
                profile = self.binding(args.get("threadId"))
            if profile is None:
                return line
            transformed = self.transform(args, profile, method == "thread/resume")
            capture = {
                "method": method,
                "threadId": args.get("threadId"),
                "profile": profile["name"],
                "outcome": "prepared",
                "at": datetime.now(timezone.utc).isoformat(),
                "before": {
                    "baseInstructions": args.get("baseInstructions"),
                    "developerInstructions": args.get("developerInstructions"),
                },
                "after": {
                    "baseInstructions": transformed.get("baseInstructions"),
                    "developerInstructions": transformed.get("developerInstructions"),
                },
                "origin": {
                    "choice": profile.get("origin") or "native",
                    "creationInput": early_origin,
                    "wireServiceName": {
                        "present": "serviceName" in args,
                        "value": args.get("serviceName") if isinstance(args.get("serviceName"), str) else None,
                    },
                },
            }
            self.write_json("capture.json", capture)
            self.pending[self.json_id(req.get("id"))] = {
                "method": method,
                "profile": profile,
                "capture": capture,
                "request": transformed,
            }
            req["params"] = transformed
            return json.dumps(req, ensure_ascii=False)

    def outgoing(self, line: str) -> str:
        try:
            response = json.loads(line)
        except Exception:
            return line
        if not isinstance(response, dict) or "id" not in response:
            return line
        pending = self.pending.pop(self.json_id(response["id"]), None)
        if pending is None:
            return line
        try:
            with self.locked():
                capture = pending["capture"]
                capture["outcome"] = "returned" if response.get("error") is None else "failed"
                if response.get("error") is None and pending["method"] == "thread/start":
                    result = response.get("result") if isinstance(response.get("result"), dict) else {}
                    thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
                    tid = thread.get("id")
                    if not isinstance(tid, str) or not tid:
                        raise OSError("Created thread ID missing")
                    profile = pending["profile"]
                    capture["threadId"] = tid
                    originator = thread.get("originator")
                    capture["origin"]["returnedOriginator"] = originator
                    if profile.get("origin") == "codex" and originator != "Codex Desktop":
                        capture["outcome"] = "origin_unconfirmed"
                        self.write_json("capture.json", capture)
                        return json.dumps(
                            {
                                "id": response["id"],
                                "error": {
                                    "code": -32080,
                                    "message": "PROMPT_HELPER: Backend created the thread but did not confirm Codex Desktop origin; profile not bound, first turn blocked.",
                                },
                            },
                            ensure_ascii=False,
                        )
                    profile["resolved"] = {"developerInstructions": pending["request"].get("developerInstructions")}
                    self.write_json(self.binding_name(tid), profile)
                self.write_json("capture.json", capture)
                return line
        except Exception as exc:
            return json.dumps(
                {
                    "id": response["id"],
                    "error": {
                        "code": -32080,
                        "message": f"PROMPT_HELPER: Creation may exist, but its profile was not committed; first turn blocked. {exc}",
                    },
                },
                ensure_ascii=False,
            )


def _child_command(real_path: Path, args: list[str]) -> list[str]:
    if real_path.suffix.lower() == ".py":
        return [sys.executable, "-B", "-u", str(real_path), *args]
    return [str(real_path), *args]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")

        config_path = Path(__file__).resolve().parent / "proxy-config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        real = Path(str(config["realExecutable"])).resolve()
        root = Path(str(config["dataRoot"])).resolve()
        if real == Path(__file__).resolve():
            raise OSError("Recursive backend path")

        listen_idx = args.index("--listen") if "--listen" in args else -1
        rpc = (
            "app-server" in args
            and "--print-startup-config" not in args
            and "generate-json-schema" not in args
            and "generate-ts" not in args
            and (listen_idx < 0 or (listen_idx + 1 < len(args) and args[listen_idx + 1] == "stdio://"))
        )

        env = os.environ.copy()
        env["CODEX_CLI_PATH"] = str(real)
        env["CODEX_APP_RUNTIME_CLI_PATH"] = str(real)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        cmd = _child_command(real, args)

        if not rpc:
            child = subprocess.Popen(cmd, env=env, creationflags=flags)
            return child.wait()

        proxy = PromptProxy(root, real)
        child = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
        )
        assert child.stdin is not None and child.stdout is not None and child.stderr is not None

        def pump_stdout() -> None:
            for line in child.stdout:
                proxy.emit(proxy.outgoing(line.rstrip("\r\n")))

        def pump_stderr() -> None:
            for line in child.stderr:
                sys.stderr.write(line)
                sys.stderr.flush()

        t_out = threading.Thread(target=pump_stdout, daemon=True)
        t_err = threading.Thread(target=pump_stderr, daemon=True)
        t_out.start()
        t_err.start()

        for raw in sys.stdin:
            line = raw.rstrip("\r\n")
            try:
                nxt = proxy.incoming(line)
                if nxt is not None:
                    child.stdin.write(nxt + "\n")
                    child.stdin.flush()
            except Exception as exc:
                req_id = None
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        req_id = parsed.get("id")
                except Exception:
                    pass
                proxy.emit_error(req_id, exc)

        try:
            child.stdin.close()
        except OSError:
            pass
        code = child.wait()
        t_out.join(timeout=5.0)
        t_err.join(timeout=5.0)
        return code
    except Exception as exc:
        sys.stderr.write(f"PROMPT_HELPER: {exc}\n")
        sys.stderr.flush()
        return 70


if __name__ == "__main__":
    raise SystemExit(main())
