"""Shared settings, projects, threads, traces, and SSE event store for PromptHelper Companion."""
from __future__ import annotations

import hashlib
import json
import ntpath
import re
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
from uuid import uuid4

WORK_PROFILE_ID = "builtin-work"
VALID_SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
VALID_APPROVALS = ("never", "on-request")
VALID_ORIGINS = ("native", "codex", "work")
VALID_MODES = ("continuous", "group", "developer")
ACTIVE_THREAD_STATES = ("starting", "running", "interrupting")


def normalize_project_path(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise ValueError("Project path is required")
    return str(Path(text).expanduser().resolve())


def default_mode_config() -> dict[str, Any]:
    return {
        "mode": "continuous",
        "continuous": False,
        "group": {"projectIds": [], "profileId": ""},
        "developer": {},
    }


def default_permission_config() -> dict[str, Any]:
    return {
        "sandbox": "workspace-write",
        "approvalPolicy": "never",
        "autoAcceptReadOnly": True,
    }


def validate_profile(p: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(p, dict):
        raise ValueError("Invalid profile object")
    pid = p.get("id")
    name = p.get("name")
    if not isinstance(pid, str) or not pid.strip():
        raise ValueError("Invalid profile id")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("Invalid profile name")
    origin = p.get("origin", "codex")
    if origin not in VALID_ORIGINS:
        raise ValueError(f"Invalid origin: {origin}")
    out: dict[str, Any] = {
        "id": pid.strip(),
        "name": name.strip(),
        "origin": origin,
    }
    for key in ("base", "developer"):
        field = p.get(key)
        if not isinstance(field, dict):
            raise ValueError(f"Missing {key} field")
        mode = field.get("mode")
        text = field.get("text")
        if mode not in ("native", "replace") or not isinstance(text, str) or len(text) > 200000:
            raise ValueError(f"Invalid {key} instruction field")
        out[key] = {"mode": mode, "text": text}
    for key in ("nontechnical", "writing"):
        val = p.get(key, "native")
        if val not in ("native", "on", "off"):
            raise ValueError(f"Invalid {key} choice")
        out[key] = val
    # Optional per-profile permission preset (stored cleanly, ignored by PromptProxy.cs)
    if "sandbox" in p and p["sandbox"] is not None:
        if p["sandbox"] not in VALID_SANDBOXES:
            raise ValueError(f"Invalid profile sandbox: {p['sandbox']}")
        out["sandbox"] = p["sandbox"]
    if "approvalPolicy" in p and p["approvalPolicy"] is not None:
        if p["approvalPolicy"] not in VALID_APPROVALS:
            raise ValueError(f"Invalid profile approvalPolicy: {p['approvalPolicy']}")
        out["approvalPolicy"] = p["approvalPolicy"]
    return out


class CompanionStore:
    """Thread-safe persistence backed by shared data/profiles.json + companion.sqlite."""

    def __init__(self, data_root: Path, codex_home: Path | None = None):
        self.data_root = Path(data_root).resolve()
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.codex_home = Path(codex_home).resolve() if codex_home is not None else (Path.home() / ".codex")
        self.db_path = self.data_root / "companion.sqlite"
        self.lock = threading.RLock()
        self._event_cond = threading.Condition(self.lock)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self.lock, self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    path TEXT NOT NULL UNIQUE,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS threads (
                    thread_id TEXT PRIMARY KEY,
                    project_id TEXT,
                    project_path TEXT NOT NULL,
                    profile_id TEXT NOT NULL,
                    profile_name TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    sandbox TEXT NOT NULL,
                    approval_policy TEXT NOT NULL,
                    model TEXT,
                    title TEXT NOT NULL,
                    state TEXT NOT NULL,
                    active_turn_id TEXT,
                    last_prompt TEXT,
                    last_reply TEXT,
                    token_usage_json TEXT,
                    error_note TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS traces (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT,
                    actor TEXT NOT NULL,
                    msg TEXT NOT NULL,
                    sub TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    label TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    group_name TEXT NOT NULL DEFAULT '',
                    refs_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'done',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS artifacts_thread_idx ON artifacts(thread_id);
                """
            )

            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(artifacts)")}
            if "group_name" not in columns:
                db.execute("ALTER TABLE artifacts ADD COLUMN group_name TEXT NOT NULL DEFAULT ''")
            if "refs_json" not in columns:
                db.execute("ALTER TABLE artifacts ADD COLUMN refs_json TEXT NOT NULL DEFAULT '[]'")

    # ---------- Shared PromptHelper profiles.json ----------
    def _read_json(self, name: str) -> dict[str, Any]:
        path = self.data_root / name
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def _write_json_atomic(self, name: str, data: Any) -> None:
        path = self.data_root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".{uuid4().hex}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    def _builtin_work_profile(self) -> dict[str, Any] | None:
        blocks = self._read_json("native-blocks.json")
        text = blocks.get("workBase")
        if not isinstance(text, str) or not text:
            return None
        return {
            "id": WORK_PROFILE_ID,
            "name": "Work 方案",
            "origin": "codex",
            "base": {"mode": "replace", "text": text},
            "developer": {"mode": "native", "text": ""},
            "nontechnical": "native",
            "writing": "native",
        }

    def read_profiles_settings(self) -> dict[str, Any]:
        with self.lock:
            raw = self._read_json("profiles.json")
            if not raw:
                raw = {
                    "version": 1,
                    "enabled": False,
                    "selected": "default",
                    "profiles": [
                        {
                            "id": "default",
                            "name": "自定义 / Custom",
                            "origin": "codex",
                            "base": {"mode": "native", "text": ""},
                            "developer": {"mode": "native", "text": ""},
                            "nontechnical": "native",
                            "writing": "native",
                        }
                    ],
                }
            custom = [p for p in raw.get("profiles", []) if isinstance(p, dict) and p.get("id") != WORK_PROFILE_ID]
            work = self._builtin_work_profile()
            profiles = list(custom)
            if work:
                profiles.append(work)
            selected = raw.get("selected")
            if not any(p.get("id") == selected for p in profiles) and profiles:
                selected = profiles[0]["id"]
            return {
                "version": 1,
                "enabled": bool(raw.get("enabled", False)),
                "selected": selected,
                "profiles": profiles,
                "bindings": {},
            }

    def write_profiles_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            if not isinstance(settings, dict) or settings.get("version") != 1:
                raise ValueError("Invalid settings payload")
            if not isinstance(settings.get("enabled"), bool):
                raise ValueError("enabled must be boolean")
            raw_profiles = settings.get("profiles")
            if not isinstance(raw_profiles, list) or not raw_profiles or len(raw_profiles) > 51:
                raise ValueError("Invalid profiles list")
            seen: set[str] = set()
            custom: list[dict[str, Any]] = []
            for item in raw_profiles:
                cleaned = validate_profile(item)
                if cleaned["id"] in seen:
                    raise ValueError(f"Duplicate profile id: {cleaned['id']}")
                seen.add(cleaned["id"])
                if cleaned["id"] != WORK_PROFILE_ID:
                    custom.append(cleaned)
            if len(custom) > 50:
                raise ValueError("Too many custom profiles")
            selected = settings.get("selected")
            work = self._builtin_work_profile()
            valid_ids = {p["id"] for p in custom} | ({WORK_PROFILE_ID} if work else set())
            if selected not in valid_ids:
                raise ValueError("Selected profile missing")
            to_save = {
                "version": 1,
                "enabled": settings["enabled"],
                "selected": selected,
                "profiles": custom,
            }
            self._write_json_atomic("profiles.json", to_save)
            result = self.read_profiles_settings()
            self.emit("profiles_updated", {"selected": result["selected"], "count": len(result["profiles"])})
            return result

    def find_profile(self, profile_id: str | None) -> dict[str, Any]:
        s = self.read_profiles_settings()
        target = profile_id or s["selected"]
        for p in s["profiles"]:
            if p["id"] == target:
                return p
        raise ValueError(f"Profile not found: {target}")

    def read_capture(self) -> dict[str, Any]:
        with self.lock:
            return self._read_json("capture.json")

    def read_binding(self, thread_id: str) -> dict[str, Any] | None:
        with self.lock:
            data = self._read_json(f"bindings/{thread_id}.json")
            return data or None

    # ---------- KV Settings ----------
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.lock, self._connect() as db:
            row = db.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row["value_json"]) if row else default

    def set_setting(self, key: str, value: Any) -> Any:
        with self.lock, self._connect() as db:
            db.execute(
                "INSERT INTO settings(key, value_json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                (key, json.dumps(value, ensure_ascii=False)),
            )
            return value

    def get_mode_config(self) -> dict[str, Any]:
        return self.get_setting("mode_config", default_mode_config())

    def set_mode_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(cfg, dict) or cfg.get("mode") not in VALID_MODES:
            raise ValueError("Invalid mode_config")
        cleaned = {
            "mode": cfg["mode"],
            "continuous": bool(cfg.get("continuous", False)),
            "group": {
                "projectIds": [str(x) for x in (cfg.get("group") or {}).get("projectIds", []) if x],
                "profileId": str((cfg.get("group") or {}).get("profileId", "")),
            },
            "developer": {
                str(k): str(v) for k, v in (cfg.get("developer") or {}).items() if k and v
            },
        }
        self.set_setting("mode_config", cleaned)
        self.emit("mode_updated", cleaned)
        return cleaned

    def get_permissions(self) -> dict[str, Any]:
        return self.get_setting("permission_defaults", default_permission_config())

    def set_permissions(self, cfg: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_permissions()
        sandbox = cfg.get("sandbox", cur["sandbox"])
        approval = cfg.get("approvalPolicy", cur["approvalPolicy"])
        auto_ro = bool(cfg.get("autoAcceptReadOnly", cur.get("autoAcceptReadOnly", True)))
        if sandbox not in VALID_SANDBOXES:
            raise ValueError(f"Invalid sandbox: {sandbox}")
        if approval not in VALID_APPROVALS:
            raise ValueError(f"Invalid approvalPolicy: {approval}")
        cleaned = {"sandbox": sandbox, "approvalPolicy": approval, "autoAcceptReadOnly": auto_ro}
        self.set_setting("permission_defaults", cleaned)
        self.emit("permissions_updated", cleaned)
        return cleaned

    def is_paused(self) -> bool:
        return bool(self.get_setting("paused", False))

    def set_paused(self, paused: bool) -> bool:
        self.set_setting("paused", bool(paused))
        self.emit("hub_status", {"paused": bool(paused)})
        return bool(paused)

    # ---------- Projects ----------
    def discover_codex_projects(self) -> list[dict[str, Any]]:
        """Read-only immutable snapshot of existing Codex Desktop local-projects (never locks live Codex)."""
        gs_db = self.codex_home / ".codex-global-state.sqlite"
        if not gs_db.is_file():
            return []
        try:
            conn = sqlite3.connect(f"file:{gs_db.as_posix()}?mode=ro&immutable=1", uri=True, timeout=2.0)
            try:
                row = conn.execute(
                    "SELECT value FROM settings WHERE scope='global' AND key='local-projects'"
                ).fetchone()
            finally:
                conn.close()
            if not row or not row[0]:
                return []
            raw = json.loads(row[0])
            if not isinstance(raw, dict):
                return []
            discovered: list[dict[str, Any]] = []
            for pid, item in raw.items():
                if not isinstance(item, dict):
                    continue
                roots = [r for r in (item.get("rootPaths") or []) if isinstance(r, str) and r.strip()]
                if not roots:
                    continue
                primary = next((r for r in roots if Path(r).exists()), roots[0])
                try:
                    norm = normalize_project_path(primary)
                except Exception:
                    norm = primary
                discovered.append({
                    "id": str(item.get("id") or pid),
                    "name": str(item.get("name") or Path(norm).name or pid).strip(),
                    "path": norm,
                    "roots": roots,
                    "source": "codex",
                    "created_at": float(item.get("createdAt") or 0) / 1000.0 if (item.get("createdAt") or 0) > 1e11 else float(item.get("createdAt") or 0),
                    "updated_at": float(item.get("updatedAt") or 0) / 1000.0 if (item.get("updatedAt") or 0) > 1e11 else float(item.get("updatedAt") or 0),
                })
            discovered.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
            return discovered
        except Exception:
            return []

    def list_projects(self) -> list[dict[str, Any]]:
        with self.lock, self._connect() as db:
            rows = db.execute("SELECT id, name, path, created_at, updated_at FROM projects ORDER BY updated_at DESC").fetchall()
            manual = [{**dict(r), "source": "companion"} for r in rows]
        seen_paths = {p["path"].lower() for p in manual}
        seen_ids = {p["id"] for p in manual}
        merged = list(manual)
        for cp in self.discover_codex_projects():
            if cp["path"].lower() in seen_paths or cp["id"] in seen_ids:
                continue
            seen_paths.add(cp["path"].lower())
            seen_ids.add(cp["id"])
            merged.append(cp)
        return merged

    def upsert_project(self, path: str, name: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        norm = normalize_project_path(path)
        display = (name or Path(norm).name or norm).strip()
        now = time.time()
        with self.lock, self._connect() as db:
            existing = db.execute("SELECT id FROM projects WHERE lower(path)=lower(?)", (norm,)).fetchone()
            if existing:
                pid = existing["id"]
                db.execute("UPDATE projects SET name=?, path=?, updated_at=? WHERE id=?", (display, norm, now, pid))
            else:
                pid = project_id or f"proj-{uuid4().hex[:8]}"
                db.execute(
                    "INSERT INTO projects(id, name, path, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (pid, display, norm, now, now),
                )
            row = db.execute("SELECT id, name, path, created_at, updated_at FROM projects WHERE id=?", (pid,)).fetchone()
            result = {**dict(row), "source": "companion"}
        self.emit("projects_updated", {"project_id": result["id"]})
        return result

    def delete_project(self, project_id: str) -> bool:
        with self.lock, self._connect() as db:
            cur = db.execute("DELETE FROM projects WHERE id=?", (project_id,))
            deleted = cur.rowcount > 0
        if deleted:
            self.emit("projects_updated", {"deleted_id": project_id})
        return deleted

    def resolve_project(self, project_id_or_path: str) -> tuple[str | None, str]:
        raw = (project_id_or_path or "").strip()
        if not raw:
            raise ValueError("project is required")
        with self.lock, self._connect() as db:
            row = db.execute("SELECT id, path FROM projects WHERE id=?", (raw,)).fetchone()
            if row:
                return row["id"], row["path"]
        for cp in self.discover_codex_projects():
            if cp["id"] == raw:
                return cp["id"], cp["path"]
        norm = normalize_project_path(raw)
        if not Path(norm).exists():
            raise ValueError(f"Project path does not exist: {norm}")
        with self.lock, self._connect() as db:
            row = db.execute("SELECT id, path FROM projects WHERE lower(path)=lower(?)", (norm,)).fetchone()
            if row:
                return row["id"], row["path"]
        for cp in self.discover_codex_projects():
            if cp["path"].lower() == norm.lower():
                return cp["id"], cp["path"]
        return None, norm

    # ---------- Threads ----------
    def _row_to_thread(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        d["token_usage"] = json.loads(d.pop("token_usage_json")) if d.get("token_usage_json") else None
        return d

    def list_threads(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.lock, self._connect() as db:
            rows = db.execute("SELECT * FROM threads ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
            return [self._row_to_thread(r) for r in rows]  # type: ignore[misc]

    def interruptible_thread_ids(self) -> list[str]:
        with self.lock, self._connect() as db:
            return [row[0] for row in db.execute(
                "SELECT thread_id FROM threads WHERE state IN ('starting', 'running')"
            )]

    def get_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self.lock, self._connect() as db:
            row = db.execute("SELECT * FROM threads WHERE thread_id=?", (thread_id,)).fetchone()
            return self._row_to_thread(row)

    def create_thread_record(self, **fields: Any) -> dict[str, Any]:
        now = time.time()
        with self.lock, self._connect() as db:
            db.execute(
                """
                INSERT INTO threads(
                    thread_id, project_id, project_path, profile_id, profile_name,
                    origin, sandbox, approval_policy, model, title, state,
                    active_turn_id, last_prompt, last_reply, token_usage_json,
                    error_note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fields["thread_id"],
                    fields.get("project_id"),
                    fields["project_path"],
                    fields["profile_id"],
                    fields["profile_name"],
                    fields["origin"],
                    fields["sandbox"],
                    fields["approval_policy"],
                    fields.get("model"),
                    fields["title"],
                    fields["state"],
                    fields.get("active_turn_id"),
                    fields.get("last_prompt"),
                    fields.get("last_reply"),
                    json.dumps(fields["token_usage"]) if fields.get("token_usage") is not None else None,
                    fields.get("error_note"),
                    now,
                    now,
                ),
            )
            row = db.execute("SELECT * FROM threads WHERE thread_id=?", (fields["thread_id"],)).fetchone()
            record = self._row_to_thread(row)
        self.emit("thread_updated", {"thread_id": fields["thread_id"], "state": fields["state"]})
        return record  # type: ignore[return-value]

    def update_thread(self, thread_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "state", "active_turn_id", "last_prompt", "last_reply",
            "token_usage", "error_note", "sandbox", "approval_policy", "model", "title",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unsupported thread update fields: {unknown}")
        if not fields:
            return self.get_thread(thread_id)
        db_fields: dict[str, Any] = {"updated_at": time.time()}
        for k, v in fields.items():
            if k == "token_usage":
                db_fields["token_usage_json"] = json.dumps(v) if v is not None else None
            else:
                db_fields[k] = v
        cols = ", ".join(f"{k}=?" for k in db_fields)
        with self.lock, self._connect() as db:
            db.execute(f"UPDATE threads SET {cols} WHERE thread_id=?", (*db_fields.values(), thread_id))
            row = db.execute("SELECT * FROM threads WHERE thread_id=?", (thread_id,)).fetchone()
            record = self._row_to_thread(row)
        if record:
            self.emit("thread_updated", {"thread_id": thread_id, "state": record["state"]})
        return record

    def recover_incomplete_threads(self) -> list[str]:
        recovered: list[str] = []
        with self.lock, self._connect() as db:
            rows = db.execute(
                "SELECT thread_id FROM threads WHERE state IN ('starting', 'running', 'interrupting')"
            ).fetchall()
            now = time.time()
            for r in rows:
                tid = r["thread_id"]
                db.execute(
                    "UPDATE threads SET state='outcome_unknown', active_turn_id=NULL, "
                    "error_note='Companion restarted while turn was active; review before continuing', updated_at=? "
                    "WHERE thread_id=?",
                    (now, tid),
                )
                recovered.append(tid)
        for tid in recovered:
            self.add_trace("system", f"重启后发现未完成轮次，已标为待核查", tid[:12], thread_id=tid)
        return recovered

    # ---------- Artifacts (Live Bezier Flow Nodes) ----------
    @staticmethod
    def artifact_id(thread_id: str, kind: str, detail: str) -> str:
        return hashlib.sha1(f"{thread_id}|{kind}|{detail}".encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _upstream_refs(db, thread_id: str, kind: str, group: str, context: str) -> list[str]:
        # Called only before INSERT. rowid orders first creation even when timestamps tie.
        output = kind == "output"
        kinds = "kind != 'output'" if output else "kind IN ('file_add', 'file_edit')"
        rows = db.execute(
            f"SELECT id, group_name, detail FROM artifacts WHERE thread_id=? AND {kinds} "
            "AND group_name != ? ORDER BY rowid DESC", (thread_id, group),
        )
        latest = {}
        for row in rows:
            if not output:
                filename = ntpath.basename(row["detail"])
                if filename and re.search(r"(?<![\w.-])" + re.escape(filename) + r"(?![\w.-])",
                                          context, re.IGNORECASE):
                    return [row["id"]]
            if len(latest) < (3 if output else 2):
                latest.setdefault(row["group_name"], row["id"])
            if output and len(latest) == 3:
                break
        return list(latest.values())

    def upsert_artifact(
        self,
        thread_id: str,
        kind: str,
        label: str,
        detail: str = "",
        status: str = "done",
        artifact_id: str | None = None,
        group_name: str = "",
        refs: list[str] | None = None,
        *,
        ref_context: str | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        raw_detail = (detail or label or "artifact").strip()
        clean_label = (label or "artifact").strip()[:80]
        clean_detail = raw_detail[:300]
        group_name = group_name.strip()
        if not group_name:
            if kind.startswith("file"):
                parent = ntpath.basename(ntpath.dirname(ntpath.normpath(raw_detail)))
                group_name = parent if parent not in ("", ".", "..") else "root"
            else:
                group_name = {"command": "SHELL", "tool": "MCP", "output": "OUTPUT"}.get(kind, "")
        group_name = group_name[:32]
        aid = artifact_id or self.artifact_id(thread_id, kind, raw_detail)
        with self.lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT created_at, refs_json FROM artifacts WHERE id=?", (aid,)).fetchone()
            created_at = existing["created_at"] if existing else now
            # Replayed notifications retain their original upstreams; only explicit refs merge.
            upstream = json.loads(existing["refs_json"]) if existing else []
            if existing is None and ref_context is not None:
                upstream = self._upstream_refs(db, thread_id, kind, group_name, ref_context)
            merged = []
            for ref in (*upstream, *(refs or [])):
                if isinstance(ref, str) and (ref := ref.strip()) and ref != aid and ref not in merged:
                    merged.append(ref)
                    if len(merged) == 6:
                        break
            db.execute(
                "INSERT INTO artifacts(id, thread_id, kind, label, detail, group_name, refs_json, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET label=excluded.label, detail=excluded.detail, "
                "group_name=excluded.group_name, refs_json=excluded.refs_json, status=excluded.status, updated_at=excluded.updated_at",
                (aid, thread_id, kind, clean_label, clean_detail, group_name, json.dumps(merged), status, created_at, now),
            )
        rec = {
            "id": aid,
            "thread_id": thread_id,
            "kind": kind,
            "label": clean_label,
            "detail": clean_detail,
            "group_name": group_name,
            "refs": merged,
            "status": status,
            "created_at": created_at,
            "updated_at": now,
        }
        self.emit("artifact_updated", rec)
        return rec

    def list_artifacts(self, limit: int = 40, thread_id: str | None = None) -> list[dict[str, Any]]:
        with self.lock, self._connect() as db:
            if thread_id:
                rows = db.execute(
                    "SELECT id, thread_id, kind, label, detail, group_name, refs_json, status, created_at, updated_at "
                    "FROM artifacts WHERE thread_id=? ORDER BY created_at ASC LIMIT ?",
                    (thread_id, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, thread_id, kind, label, detail, group_name, refs_json, status, created_at, updated_at "
                    "FROM artifacts ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            records = [dict(r) for r in rows]
            for record in records:
                record["refs"] = json.loads(record.pop("refs_json"))
            return records

    # ---------- Traces & SSE Events ----------
    def add_trace(self, actor: str, msg: str, sub: str = "", thread_id: str | None = None) -> dict[str, Any]:
        now = time.time()
        with self.lock, self._connect() as db:
            cur = db.execute(
                "INSERT INTO traces(thread_id, actor, msg, sub, created_at) VALUES (?, ?, ?, ?, ?)",
                (thread_id, actor, msg, sub, now),
            )
            seq = cur.lastrowid
        entry = {"seq": seq, "thread_id": thread_id, "actor": actor, "msg": msg, "sub": sub, "created_at": now}
        self.emit("trace_added", entry)
        return entry

    def list_traces(self, limit: int = 40, thread_id: str | None = None) -> list[dict[str, Any]]:
        with self.lock, self._connect() as db:
            if thread_id:
                rows = db.execute(
                    "SELECT seq, thread_id, actor, msg, sub, created_at FROM traces WHERE thread_id=? ORDER BY seq DESC LIMIT ?",
                    (thread_id, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT seq, thread_id, actor, msg, sub, created_at FROM traces ORDER BY seq DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def emit(self, event_type: str, payload: dict[str, Any]) -> int:
        now = time.time()
        with self._event_cond, self._connect() as db:
            cur = db.execute(
                "INSERT INTO events(type, payload_json, created_at) VALUES (?, ?, ?)",
                (event_type, json.dumps(payload, ensure_ascii=False), now),
            )
            seq = int(cur.lastrowid)
            self._event_cond.notify_all()
            return seq

    def events_since(self, since_seq: int, limit: int = 100) -> list[dict[str, Any]]:
        with self.lock, self._connect() as db:
            rows = db.execute(
                "SELECT seq, type, payload_json, created_at FROM events WHERE seq > ? ORDER BY seq ASC LIMIT ?",
                (since_seq, limit),
            ).fetchall()
            return [
                {"seq": r["seq"], "type": r["type"], "payload": json.loads(r["payload_json"]), "created_at": r["created_at"]}
                for r in rows
            ]

    def wait_for_events(self, since_seq: int, timeout: float = 20.0) -> list[dict[str, Any]]:
        deadline = time.monotonic() + timeout
        with self._event_cond:
            while True:
                items = self.events_since(since_seq)
                if items:
                    return items
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._event_cond.wait(timeout=min(remaining, 1.0))
