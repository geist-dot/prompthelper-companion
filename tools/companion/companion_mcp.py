"""Zero-dependency stdio MCP Server bridging Antigravity to PromptHelper Companion."""
from __future__ import annotations

from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import tomllib
from typing import Any

COMPANION_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(COMPANION_DIR))

from companion import DEFAULT_PORT, default_data_root, state_file_path, pid_alive  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "codex-companion", "version": "0.1.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "codex_companion_status",
        "description": "Check PromptHelper Companion health, pause state, active work mode, global default permissions, and backend status.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "codex_list_projects",
        "description": "List registered local project directories shared with the Codex companion.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "codex_register_project",
        "description": "Register a local project directory so both Antigravity and the Codex companion can reference it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute local directory path of the project."},
                "name": {"type": "string", "description": "Optional display name for the project."},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_list_profiles",
        "description": "List all PromptHelper instruction profiles (including built-in Work profile and custom profiles) available for Codex companion threads.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "codex_start_thread",
        "description": "Start a new headless Codex companion thread via prompt-proxy.exe with a chosen project, PromptHelper profile, optional origin/permissions, and initial backend task prompt. Project review/final audit and settlement requires a new thread with profile_id='builtin-audit'. Returns thread_id and Codex reply.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Registered project ID or absolute local directory path."},
                "prompt": {"type": "string", "description": "Initial task instruction for the Codex backend companion."},
                "align_task_id": {"type": "string", "description": "Pass an agreed alignment task_id to include its plan and latest handoffs automatically."},
                "profile_id": {"type": "string", "description": "Optional PromptHelper profile ID (defaults to currently selected profile); project review/final audit and settlement must start a new thread with profile_id='builtin-audit'."},
                "origin": {"type": "string", "enum": ["native", "codex", "work"], "description": "Optional origin override."},
                "sandbox": {"type": "string", "enum": ["read-only", "workspace-write", "danger-full-access"], "description": "Optional per-thread sandbox permission override."},
                "approval_policy": {"type": "string", "enum": ["never", "on-request"], "description": "Optional approval policy override."},
                "model": {"type": "string", "description": "Optional model identifier override."},
                "title": {"type": "string", "description": "Optional short title shown in the companion sidebar."},
                "wait": {"type": "boolean", "description": "Whether to wait for the first turn to complete (default true)."},
                "timeout": {"type": "number", "description": "Timeout in seconds when waiting (default 180)."},
            },
            "required": ["project", "prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_continue_thread",
        "description": "Send a follow-up turn to an existing headless Codex companion thread, preserving its real multi-turn context and bound PromptHelper profile (auto-resuming across restarts).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string", "description": "Existing Codex thread ID."},
                "prompt": {"type": "string", "description": "Follow-up task or feedback message."},
                "wait": {"type": "boolean", "description": "Whether to wait for completion (default true)."},
                "timeout": {"type": "number", "description": "Timeout in seconds when waiting (default 180)."},
            },
            "required": ["thread_id", "prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_list_threads",
        "description": "List recent headless Codex companion threads with their states, bound projects, profiles, permissions, and latest replies.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "codex_get_thread",
        "description": "Get detailed status, latest reply, bound profile, and activity traces for a specific Codex companion thread.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string", "description": "Codex thread ID to inspect."},
            },
            "required": ["thread_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_interrupt_thread",
        "description": "Interrupt a running Codex companion turn (soft JSON-RPC turn/interrupt with Windows Job Object fallback).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string", "description": "Codex thread ID to interrupt."},
            },
            "required": ["thread_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_read_capture",
        "description": "Read the latest prompt-proxy.exe capture.json record to audit the actual baseInstructions, developerInstructions, and origin forwarded to Codex.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "codex_upsert_profile",
        "description": "Create or update a custom PromptHelper instruction profile in shared data/profiles.json (built-in Work profile is read-only). Immediately synced to both the Companion sidebar and PromptHelper Desktop.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Optional profile ID to update; omit to create a new profile."},
                "name": {"type": "string", "description": "Display name of the profile."},
                "origin": {"type": "string", "enum": ["native", "codex", "work"], "description": "Origin choice (default codex)."},
                "base_mode": {"type": "string", "enum": ["native", "replace"], "description": "Base instructions mode (default native)."},
                "base_text": {"type": "string", "description": "Base instructions text when base_mode is replace."},
                "developer_mode": {"type": "string", "enum": ["native", "replace"], "description": "Developer instructions mode (default native)."},
                "developer_text": {"type": "string", "description": "Developer instructions text when developer_mode is replace."},
                "nontechnical": {"type": "string", "enum": ["native", "on", "off"], "description": "Non-technical UI block choice (default native)."},
                "writing": {"type": "string", "enum": ["native", "on", "off"], "description": "Writing blocks choice (default native)."},
                "sandbox": {"type": "string", "enum": ["read-only", "workspace-write", "danger-full-access"], "description": "Optional default sandbox preset for this profile."},
                "approval_policy": {"type": "string", "enum": ["never", "on-request"], "description": "Optional default approval policy preset for this profile."},
                "select": {"type": "boolean", "description": "Whether to set this profile as the currently selected profile (default false)."},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_delete_profile",
        "description": "Delete a custom PromptHelper profile by ID (cannot delete the built-in Work profile).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile_id": {"type": "string", "description": "Custom profile ID to delete."},
            },
            "required": ["profile_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_set_permissions",
        "description": "Update global default sandbox and approval policy for Codex companion threads.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sandbox": {"type": "string", "enum": ["read-only", "workspace-write", "danger-full-access"]},
                "approval_policy": {"type": "string", "enum": ["never", "on-request"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_list_capabilities",
        "description": "Read a sanitized inventory of local Codex capabilities (~/.codex): enabled/disabled plugins, cached inactive plugins, configured MCP servers (secrets/env stripped), installed skills, and which active plugins/MCPs require danger-full-access sandbox.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "codex_align_start",
        "description": "Start a pre-task blind cross-planning alignment session (align_blind -> align_discuss -> agreed/needs_user) for complex, multi-turn, or spec-driven tasks in Codex mode. Stores blind drafts isolated until both sides submit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Absolute local project directory path."},
                "topic": {"type": "string", "description": "Consolidated task brief, spec summary, or path+key constraints of a spec/任务书.md."},
                "task_id": {"type": "string", "description": "Optional lowercase slug task_id (a-z0-9-)."},
                "baseline": {"type": "string", "description": "Optional explicit snapshot baseline identifier."},
            },
            "required": ["project", "topic"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_align_action",
        "description": "Advance or inspect a blind cross-planning session: status, draft (blind), propose (round 1), counter (round 2 max), agree (with 64-char SHA-256 plan_hash), escalate (to user), resolve (user ruling), handoff (execution baton), or settle (audit verdict).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Alignment task_id returned by codex_align_start."},
                "action": {"type": "string", "enum": ["status", "draft", "propose", "counter", "agree", "escalate", "resolve", "handoff", "settle"]},
                "side": {"type": "string", "enum": ["antigravity", "codex", "deepseek"], "description": "Acting side (required for draft/propose/counter/agree/escalate)."},
                "revision": {"type": "integer", "description": "Expected current revision for optimistic concurrency check."},
                "body": {"type": "string", "description": "Blind draft text (for action=draft)."},
                "plan": {"type": "string", "description": "Full proposed/countered plan text (for action=propose/counter)."},
                "first_owner": {"type": "string", "enum": ["antigravity", "codex"], "description": "Who executes the first step once agreed."},
                "reason": {"type": "string", "description": "Trade-off rationale (for action=counter)."},
                "plan_hash": {"type": "string", "description": "Full 64-char SHA-256 hex digest of plan (for action=agree)."},
                "issue": {"type": "string", "description": "Unresolved divergence/options for user ruling (for action=escalate)."},
                "ruling": {"type": "string", "description": "User ruling text (for action=resolve)."},
                "next_owner": {"type": "string", "enum": ["antigravity", "codex", "deepseek"]},
                "next_phase": {"type": "string", "enum": ["executing", "audit_pending"]},
                "summary": {"type": "string"},
                "completed_steps": {"type": "array", "items": {"type": "string"}},
                "next_steps": {"type": "array", "items": {"type": "string"}},
                "touched_files": {"type": "array", "items": {"type": "string"}},
                "verification": {"type": "string"},
                "thread_id": {"type": "string"},
                "verdict": {"type": "string", "enum": ["PASS", "FAIL", "PENDING_EVIDENCE"]},
                "skip_alignment": {"type": "boolean", "description": "Skip re-proposing after user ruling (for action=resolve)."},
            },
            "required": ["task_id", "action"],
            "additionalProperties": False,
        },
    },
]


def _probe_server(data_root: Path, timeout: float = 0.8) -> dict[str, Any] | None:
    sf = state_file_path(data_root)
    if not sf.exists():
        return None
    try:
        info = json.loads(sf.read_text(encoding="utf-8"))
        if not pid_alive(int(info["pid"])):
            return None
        conn = HTTPConnection("127.0.0.1", int(info["port"]), timeout=max(0.01, timeout))
        try:
            conn.request("GET", "/api/health", headers={"X-Companion-Token": info["token"]})
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            if resp.status == 200 and body.get("ok"):
                return info
        finally:
            conn.close()
    except Exception:
        return None
    return None


def ensure_companion_server(data_root: Path) -> dict[str, Any]:
    deadline = time.monotonic() + 12.0
    info = _probe_server(data_root, min(0.8, max(0.01, deadline - time.monotonic())))
    if info:
        return info
    py_exe = sys.executable
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    cmd = [py_exe, "-B", str(COMPANION_DIR / "companion.py"), "--data-root", str(data_root), "serve", "--port", os.environ.get("PROMPT_HELPER_COMPANION_PORT", str(DEFAULT_PORT))]
    host = COMPANION_DIR / "PromptHelperSide.exe"
    if os.name == "nt" and host.is_file():
        cmd.insert(0, str(host))
    proxy_override = os.environ.get("PROMPT_HELPER_PROXY_EXE")
    if proxy_override:
        cmd += ["--proxy-exe", proxy_override]
    real_override = os.environ.get("PROMPT_HELPER_REAL_CODEX")
    if real_override:
        cmd += ["--real-codex", real_override]
    log_dir = data_root / "companion-runtime"
    log_dir.mkdir(parents=True, exist_ok=True)
    err_path = log_dir / "mcp-server.err.log"
    with err_path.open("ab") as err:
        process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, creationflags=flags)
    while time.monotonic() < deadline:
        time.sleep(0.25)
        info = _probe_server(data_root, min(0.8, max(0.01, deadline - time.monotonic())))
        if info:
            return info
        if process.poll() is not None:
            detail = err_path.read_text(encoding="utf-8", errors="replace") if err_path.exists() else ""
            raise RuntimeError(f"Companion exited early ({process.returncode}): {detail}")
    raise RuntimeError("Failed to start PromptHelper Companion background service within 12s")


def call_companion(data_root: Path, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 200.0) -> Any:
    info = ensure_companion_server(data_root)
    conn = HTTPConnection("127.0.0.1", int(info["port"]), timeout=timeout)
    try:
        headers = {"X-Companion-Token": info["token"]}
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip().startswith("{") else {"raw": raw}
        if resp.status >= 400:
            raise RuntimeError(data.get("error") or f"HTTP {resp.status}: {raw}")
        return data
    finally:
        conn.close()


_FULL_ACCESS_PLUGIN_NAMES = {
    "browser", "chrome", "computer-use", "unified-computer-use",
    "figma", "canva", "github", "gmail", "pages", "sites",
}


def _parse_skill_frontmatter(skill_md: Path) -> tuple[str, str]:
    """Extract name and short description from a SKILL.md YAML frontmatter without external deps."""
    name = skill_md.parent.name
    desc = ""
    try:
        text = skill_md.read_text(encoding="utf-8", errors="ignore")[:2048]
    except OSError:
        return name, desc
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---", text, re.DOTALL)
    if not m:
        return name, desc
    for line in m.group(1).splitlines():
        if line.startswith("name:"):
            val = line.split(":", 1)[1].strip().strip("\"'")
            if val:
                name = val
        elif line.startswith("description:"):
            val = line.split(":", 1)[1].strip().strip("\"'")
            if val:
                desc = val[:180]
    return name, desc


def list_codex_capabilities(codex_home: Path | None = None) -> dict[str, Any]:
    """Return a sanitized inventory of local Codex plugins, MCP servers, and skills (no secrets/env)."""
    home = Path(codex_home) if codex_home else Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    config_path = home / "config.toml"
    cfg: dict[str, Any] = {}
    config_present = config_path.exists()
    if config_present:
        try:
            cfg = tomllib.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}

    enabled_plugins: list[dict[str, str]] = []
    disabled_plugins: list[dict[str, str]] = []
    enabled_names: set[str] = set()
    raw_plugins = cfg.get("plugins") or {}
    if isinstance(raw_plugins, dict):
        for full_id, meta in sorted(raw_plugins.items()):
            if not isinstance(meta, dict):
                continue
            pname, _, market = full_id.partition("@")
            entry = {"id": full_id, "name": pname, "marketplace": market}
            if meta.get("enabled", True):
                enabled_plugins.append(entry)
                enabled_names.add(pname)
            else:
                disabled_plugins.append(entry)

    cached_inactive: list[dict[str, str]] = []
    cache_dir = home / "plugins" / "cache"
    if cache_dir.is_dir():
        for market_dir in sorted(cache_dir.iterdir()):
            if not market_dir.is_dir() or market_dir.name.startswith("."):
                continue
            for plug_dir in sorted(market_dir.iterdir()):
                if not plug_dir.is_dir() or plug_dir.name.startswith("."):
                    continue
                if plug_dir.name not in enabled_names:
                    cached_inactive.append({"name": plug_dir.name, "marketplace": market_dir.name})

    mcp_servers: list[dict[str, Any]] = []
    raw_mcps = cfg.get("mcp_servers") or {}
    if isinstance(raw_mcps, dict):
        for srv_name, meta in sorted(raw_mcps.items()):
            if not isinstance(meta, dict):
                continue
            is_enabled = bool(meta.get("enabled", True))
            transport = "http" if "url" in meta else "stdio"
            cmd = meta.get("command")
            cmd_base = Path(str(cmd)).name if cmd else None
            mcp_servers.append({
                "name": srv_name,
                "enabled": is_enabled,
                "transport": transport,
                "command_basename": cmd_base,
                "requires_danger_full_access": True,
            })

    skills: list[dict[str, str]] = []
    skills_dir = home / "skills"
    if skills_dir.is_dir():
        for sdir in sorted(skills_dir.iterdir()):
            if not sdir.is_dir() or sdir.name.startswith("."):
                continue
            smd = sdir / "SKILL.md"
            if smd.is_file():
                sname, sdesc = _parse_skill_frontmatter(smd)
                skills.append({"name": sname, "description": sdesc})

    needs_full_access = sorted(
        [p["name"] for p in enabled_plugins if p["name"] in _FULL_ACCESS_PLUGIN_NAMES]
        + [m["name"] for m in mcp_servers if m["enabled"]]
    )

    return {
        "codex_home": str(home),
        "config_present": config_present,
        "enabled_plugins": enabled_plugins,
        "disabled_plugins": disabled_plugins,
        "cached_inactive_plugins": cached_inactive,
        "mcp_servers": mcp_servers,
        "skills": skills,
        "requires_danger_full_access": needs_full_access,
        "note": "Plugins/MCPs in requires_danger_full_access (and OAuth remote plugins) typically require sandbox='danger-full-access' when invoked via headless Codex Companion.",
    }


def dispatch_tool(data_root: Path, name: str, args: dict[str, Any]) -> Any:
    if name == "codex_companion_status":
        boot = call_companion(data_root, "GET", "/api/bootstrap")
        eng = boot.get("engine_config") or {"engine": "codex", "dshTheme": "amber"}
        dsh_active = eng.get("engine") == "deepseek"
        out = {
            "ok": boot["ok"],
            "paused": boot["paused"],
            "engine": eng.get("engine", "codex"),
            "dsh_fallback_active": dsh_active,
            "backend_running": boot["backend_running"],
            "data_root": boot["data_root"],
            "permissions": boot["permissions"],
            "mode_config": boot["mode_config"],
            "projects_count": len(boot["projects"]),
            "profiles_count": len(boot["profiles_settings"]["profiles"]),
            "threads_count": int(boot.get("threads_count", len(boot["threads"]))),
        }
        if dsh_active:
            out["note"] = "DeepSeek Harness fallback mode is active; Codex is paused to preserve quota. Delegate engineering tasks via deepseek-harness MCP instead."
        return out
    if name == "codex_list_projects":
        return call_companion(data_root, "GET", "/api/projects")
    if name == "codex_register_project":
        return call_companion(data_root, "POST", "/api/projects", {"path": args["path"], "name": args.get("name")})
    if name == "codex_list_profiles":
        ps = call_companion(data_root, "GET", "/api/profiles")
        return {
            "enabled": ps["enabled"],
            "selected": ps["selected"],
            "profiles": [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "origin": p.get("origin", "codex"),
                    "base_mode": p["base"]["mode"],
                    "developer_mode": p["developer"]["mode"],
                    "sandbox": p.get("sandbox"),
                    "approvalPolicy": p.get("approvalPolicy"),
                }
                for p in ps["profiles"]
            ],
        }
    if name == "codex_start_thread":
        payload = {
            "project": args["project"],
            "prompt": args["prompt"],
            "actor": "antigravity",
            "wait": args.get("wait", True),
            "timeout": args.get("timeout", 180.0),
        }
        for k in ("profile_id", "origin", "sandbox", "approval_policy", "model", "title", "align_task_id"):
            if k in args and args[k] is not None:
                payload[k] = args[k]
        align_task_id = args.get("align_task_id")
        upgrade_error = "Companion daemon does not support align_task_id; restart Companion daemon to upgrade"
        if align_task_id:
            health = call_companion(data_root, "GET", "/api/health")
            if "align_handoff_v2" not in health.get("capabilities", []):
                raise RuntimeError(upgrade_error)
        result = call_companion(data_root, "POST", "/api/threads", payload, timeout=float(payload["timeout"]) + 20.0)
        if align_task_id and result.get("align_task_id") != align_task_id:
            raise RuntimeError(upgrade_error)
        return result
    if name == "codex_continue_thread":
        tid = args["thread_id"]
        payload = {
            "prompt": args["prompt"],
            "actor": "antigravity",
            "wait": args.get("wait", True),
            "timeout": args.get("timeout", 180.0),
        }
        return call_companion(data_root, "POST", f"/api/threads/{tid}/turns", payload, timeout=float(payload["timeout"]) + 20.0)
    if name == "codex_list_threads":
        return call_companion(data_root, "GET", "/api/threads")
    if name == "codex_get_thread":
        return call_companion(data_root, "GET", f"/api/threads/{args['thread_id']}")
    if name == "codex_interrupt_thread":
        return call_companion(data_root, "POST", f"/api/threads/{args['thread_id']}/interrupt", {})
    if name == "codex_read_capture":
        return call_companion(data_root, "GET", "/api/capture")
    if name == "codex_upsert_profile":
        ps = call_companion(data_root, "GET", "/api/profiles")
        pid = (args.get("id") or "").strip() or f"p-{int(time.time() * 1000)}"
        if pid in ("builtin-work", "builtin-audit"):
            raise ValueError("Cannot modify built-in Work profile")
        existing = next((p for p in ps["profiles"] if p["id"] == pid), None)
        profile: dict[str, Any] = {
            "id": pid,
            "name": args["name"].strip(),
            "origin": args.get("origin", existing.get("origin", "codex") if existing else "codex"),
            "base": {
                "mode": args.get("base_mode", existing["base"]["mode"] if existing else "native"),
                "text": args.get("base_text", existing["base"]["text"] if existing else ""),
            },
            "developer": {
                "mode": args.get("developer_mode", existing["developer"]["mode"] if existing else "native"),
                "text": args.get("developer_text", existing["developer"]["text"] if existing else ""),
            },
            "nontechnical": args.get("nontechnical", existing.get("nontechnical", "native") if existing else "native"),
            "writing": args.get("writing", existing.get("writing", "native") if existing else "native"),
        }
        if args.get("sandbox"):
            profile["sandbox"] = args["sandbox"]
        elif existing and existing.get("sandbox"):
            profile["sandbox"] = existing["sandbox"]
        if args.get("approval_policy"):
            profile["approvalPolicy"] = args["approval_policy"]
        elif existing and existing.get("approvalPolicy"):
            profile["approvalPolicy"] = existing["approvalPolicy"]
        profiles = [p for p in ps["profiles"] if p["id"] != pid]
        profiles.append(profile)
        next_selected = pid if args.get("select") else ps["selected"]
        saved = call_companion(data_root, "PUT", "/api/profiles", {
            "version": 1,
            "enabled": ps["enabled"],
            "selected": next_selected,
            "profiles": profiles,
        })
        return {"profile": profile, "selected": saved["selected"], "profiles_count": len(saved["profiles"])}
    if name == "codex_delete_profile":
        pid = args["profile_id"]
        if pid in ("builtin-work", "builtin-audit"):
            raise ValueError("Cannot delete built-in Work profile")
        ps = call_companion(data_root, "GET", "/api/profiles")
        profiles = [p for p in ps["profiles"] if p["id"] != pid]
        if len(profiles) == len(ps["profiles"]):
            raise ValueError(f"Profile not found: {pid}")
        next_selected = profiles[0]["id"] if ps["selected"] == pid else ps["selected"]
        saved = call_companion(data_root, "PUT", "/api/profiles", {
            "version": 1,
            "enabled": ps["enabled"],
            "selected": next_selected,
            "profiles": profiles,
        })
        return {"deleted": pid, "selected": saved["selected"], "profiles_count": len(saved["profiles"])}
    if name == "codex_set_permissions":
        payload = {}
        if args.get("sandbox"):
            payload["sandbox"] = args["sandbox"]
        if args.get("approval_policy"):
            payload["approvalPolicy"] = args["approval_policy"]
        return call_companion(data_root, "PUT", "/api/permissions", payload)
    if name == "codex_list_capabilities":
        return list_codex_capabilities()
    if name == "codex_align_start":
        payload = {"project": args["project"], "topic": args["topic"]}
        for k in ("task_id", "baseline"):
            if args.get(k):
                payload[k] = args[k]
        return call_companion(data_root, "POST", "/api/align", payload)
    if name == "codex_align_action":
        tid = args["task_id"]
        if args["action"] == "status":
            return call_companion(data_root, "GET", f"/api/align/{tid}")
        payload = {k: v for k, v in args.items() if k != "task_id" and v is not None}
        return call_companion(data_root, "POST", f"/api/align/{tid}/action", payload)
    raise ValueError(f"Unknown tool: {name}")


def emit(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run_stdio_server(data_root: Path) -> None:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if req_id is None:
            continue  # notification

        try:
            if method == "initialize":
                emit({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                })
            elif method == "ping":
                emit({"jsonrpc": "2.0", "id": req_id, "result": {}})
            elif method == "tools/list":
                emit({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                tname = params.get("name", "")
                targs = params.get("arguments") or {}
                try:
                    result = dispatch_tool(data_root, tname, targs)
                    emit({
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
                            "isError": False,
                        },
                    })
                except Exception as exc:
                    emit({
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"Error: {exc}"}],
                            "isError": True,
                        },
                    })
            else:
                emit({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                })
        except Exception as exc:
            emit({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc)},
            })


def main() -> int:
    data_root = default_data_root()
    run_stdio_server(data_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
