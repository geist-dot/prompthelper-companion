"""Portable blind cross-planning alignment state machine (ported from team/collab.py).

Zero-dependency Python 3.12 stdlib (sqlite3 + hashlib + json).
Supports any local project directory, strict pre-reveal blind isolation,
2-round max convergence with 64-char SHA-256 plan_hash verification,
and user escalation on unresolved requirement/risk trade-offs.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time
import uuid
import os
from typing import Any

SIDES = ("antigravity", "codex")
HANDOFF_ACTORS = ("antigravity", "codex", "deepseek")
_RESERVED_NAMES = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(10))}


def valid_task_id(task_id: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", task_id or "")) and (task_id not in _RESERVED_NAMES)


def _truncate_utf8(text: str, max_bytes: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= max_bytes:
        return text
    marker = b"...[truncated]"
    if max_bytes < len(marker):
        return marker[:max_bytes].decode("ascii")
    return data[:max_bytes - len(marker)].decode("utf-8", errors="ignore") + marker.decode("ascii")


def compute_baseline(project_path: Path) -> str:
    """Compute a reproducible snapshot tag for any project (git HEAD+porcelain or dir fallback)."""
    resolved = project_path.resolve()
    try:
        head_proc = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=str(resolved),
            capture_output=True,
            timeout=5,
        )
        status_proc = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd=str(resolved),
            capture_output=True,
            timeout=5,
        )
        if status_proc.returncode == 0:
            head = (head_proc.stdout.strip() if head_proc.returncode == 0 else b"") or b"unborn"
            root_proc = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"], cwd=str(resolved), capture_output=True, timeout=5
            )
            git_root = Path(os.fsdecode(root_proc.stdout.strip())) if root_proc.returncode == 0 and root_proc.stdout.strip() else resolved
            hasher = hashlib.sha256(status_proc.stdout)
            entries = status_proc.stdout.split(b"\0")
            paths = []
            i = 0
            while i < len(entries) and entries[i]:
                entry = entries[i]
                if len(entry) >= 4:
                    paths.append(entry[3:])
                    if b"R" in entry[:2] or b"C" in entry[:2]:
                        i += 1
                i += 1
            for raw in sorted(paths):
                path = git_root / os.fsdecode(raw)
                hasher.update(len(raw).to_bytes(4, "big"))
                hasher.update(raw)
                try:
                    with path.open("rb") as f:
                        for chunk in iter(lambda: f.read(64 * 1024), b""):
                            hasher.update(chunk)
                except OSError:
                    hasher.update(b"<unreadable>")
            digest = hasher.hexdigest()[:16]
            return f"git:{head.decode('utf-8', 'ignore')[:12]}/dirty-{digest}"
    except Exception:
        pass
    # Non-git fallback: hash top-level entries + mtimes for a clean reproducible baseline marker
    entries: list[str] = []
    try:
        for item in sorted(resolved.iterdir(), key=lambda p: p.name.lower())[:80]:
            try:
                st = item.stat()
                entries.append(f"{item.name}:{int(st.st_mtime)}:{st.st_size}")
            except OSError:
                entries.append(item.name)
    except OSError:
        pass
    digest = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()[:16]
    return f"dir:{resolved.name}/snap-{digest}"


def _sanitize_state(state: dict[str, Any]) -> dict[str, Any]:
    """Never expose blind draft bodies before both sides have submitted."""
    out = dict(state)
    if out.get("phase") == "align_blind":
        out.pop("drafts", None)
    return out


class AlignmentManager:
    """Thread-safe SQLite-backed blind cross-planning manager under <data_root>/align/."""

    def __init__(self, data_root: Path):
        self.root = Path(data_root).resolve() / "align"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _db_path(self, task_id: str) -> Path:
        if not valid_task_id(task_id):
            raise ValueError(f"Invalid task_id (use lowercase a-z0-9-): {task_id!r}")
        return self.root / f"{task_id}.sqlite"

    def _open(self, task_id: str) -> sqlite3.Connection:
        db = sqlite3.connect(str(self._db_path(task_id)), timeout=15.0, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS history (seq INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS blind_drafts "
            "(epoch INTEGER NOT NULL, side TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(epoch, side))"
        )
        return db

    @staticmethod
    def _latest(db: sqlite3.Connection) -> dict[str, Any]:
        row = db.execute("SELECT event FROM history ORDER BY seq DESC LIMIT 1").fetchone()
        return json.loads(row[0])["state"] if row else {}

    @staticmethod
    def _record(db: sqlite3.Connection, action: str, side: str, state: dict[str, Any]) -> None:
        event = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action,
            "side": side,
            "state": state,
        }
        db.execute("INSERT INTO history(event) VALUES (?)", (json.dumps(event, ensure_ascii=False),))

    def list_tasks(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            items: list[dict[str, Any]] = []
            for p in sorted(self.root.glob("*.sqlite"), key=lambda x: x.stat().st_mtime, reverse=True)[:limit]:
                tid = p.stem
                try:
                    st = self.get_status(tid)
                    if st:
                        items.append(st)
                except Exception:
                    continue
            return items

    def get_status(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            path = self._db_path(task_id)
            if not path.is_file():
                raise FileNotFoundError(f"Alignment task not found: {task_id}")
            db = self._open(task_id)
            try:
                state = self._latest(db)
                return _sanitize_state(state)
            finally:
                db.close()

    def start(
        self,
        project_path: str,
        topic: str,
        *,
        task_id: str | None = None,
        baseline: str | None = None,
        initiator: str = "antigravity",
    ) -> dict[str, Any]:
        if initiator not in SIDES:
            raise ValueError(f"Invalid initiator: {initiator}")
        clean_topic = (topic or "").strip()
        if not clean_topic:
            raise ValueError("topic is required")
        proj = Path(project_path).expanduser().resolve()
        if not proj.exists():
            raise ValueError(f"Project directory does not exist: {proj}")
        if not task_id:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            slug = hashlib.sha1(f"{proj}|{clean_topic}|{time.time()}".encode("utf-8")).hexdigest()[:6]
            task_id = f"align-{stamp}-{slug}"
        else:
            task_id = task_id.strip().lower()
        base_tag = (baseline or "").strip() or compute_baseline(proj)

        with self._lock:
            db = self._open(task_id)
            try:
                db.execute("BEGIN IMMEDIATE")
                prev = self._latest(db)
                if prev.get("phase") == "settled":
                    raise ValueError("Alignment task is already settled and cannot be reopened")
                pending = prev.get("pending_launch") or {}
                if pending and time.time() < float(pending.get("expires_at", float(pending.get("at", 0)) + 300)):
                    raise ValueError("Cannot restart alignment task while a launch is in progress")
                previous_ids = list(dict.fromkeys(prev.get("implementation_thread_ids") or []))
                if prev.get("active_thread_id") and prev["active_thread_id"] not in previous_ids:
                    previous_ids.append(prev["active_thread_id"])
                rev = int(prev.get("revision", 0)) + 1
                state: dict[str, Any] = {
                    "task_id": task_id,
                    "project_path": str(proj),
                    "topic": clean_topic,
                    "baseline": base_tag,
                    "phase": "align_blind",
                    "epoch": rev,
                    "revision": rev,
                    "initiator": initiator,
                    "owner": initiator,
                    "implementation_thread_ids": previous_ids,
                    "submitted_sides": [],
                    "round": 0,
                }
                self._record(db, "start", initiator, state)
                db.execute("COMMIT")
                return _sanitize_state(state)
            except Exception:
                db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    def perform(self, task_id: str, action: str, **kwargs: Any) -> dict[str, Any]:
        act = (action or "").strip().lower()
        if act == "status":
            return self.get_status(task_id)

        side = str(kwargs.get("side") or "antigravity").strip().lower()
        if act != "resolve" and side not in (HANDOFF_ACTORS if act == "handoff" else SIDES):
            raise ValueError(f"Invalid side: {side} (expected 'antigravity' or 'codex')")
        other = next((s for s in SIDES if s != side), "codex")

        with self._lock:
            db = self._open(task_id)
            try:
                db.execute("BEGIN IMMEDIATE")
                state = self._latest(db)
                if not state:
                    raise ValueError(f"Alignment task not initialized: {task_id}")
                phase = state.get("phase")
                if phase == "settled":
                    raise ValueError("Alignment task is already settled")
                pending = state.get("pending_launch")
                if pending and time.time() < float(pending.get("expires_at", float(pending.get("at", 0)) + 300)):
                    raise ValueError("Another launch is already in progress for this alignment task")
                cur_rev = int(state.get("revision", 0))
                req_rev = kwargs.get("revision")

                if act in ("handoff", "settle"):
                    if phase not in ("agreed", "executing", "audit_pending"):
                        raise ValueError(f"Cannot {act} in phase '{phase}'")
                    if req_rev is not None and int(req_rev) != cur_rev:
                        raise ValueError(f"Revision mismatch: expected {cur_rev}, got {req_rev}")
                    if act == "handoff" and state.get("owner") and side != state["owner"]:
                        raise ValueError(f"Turn owned by '{state['owner']}', not '{side}'")
                    if act == "settle" and (phase != "audit_pending" or not state.get("audit_thread_id")):
                        raise ValueError("Settlement requires an active audit thread")
                    summary = kwargs.get("summary")
                    if not isinstance(summary, str) or not summary.strip():
                        raise ValueError("summary is required")
                    thread_id = kwargs.get("thread_id")
                    if thread_id is not None and not isinstance(thread_id, str):
                        raise ValueError("thread_id must be a string")
                    if act == "settle":
                        thread_id = str(kwargs.get("thread_id") or "").strip()
                        if not thread_id or thread_id != state["audit_thread_id"]:
                            raise ValueError("Audit thread_id is required and must match")
                    owner = kwargs.get("next_owner") or (other if act == "handoff" else state.get("first_owner") or "codex")
                    if owner not in HANDOFF_ACTORS:
                        raise ValueError("Invalid next_owner")
                    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    snapshot = compute_baseline(Path(state["project_path"]))
                    next_state = dict(state, revision=cur_rev + 1)
                    if act == "handoff":
                        next_phase = kwargs.get("next_phase") or "executing"
                        if next_phase not in ("executing", "audit_pending"):
                            raise ValueError("Invalid next_phase")
                        fields = {}
                        for key in ("completed_steps", "next_steps", "touched_files"):
                            value = kwargs.get(key)
                            if value is None:
                                value = []
                            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                                raise ValueError(f"{key} must be a list of strings")
                            fields[key] = value
                        verification = kwargs.get("verification")
                        if verification is not None and not isinstance(verification, str):
                            raise ValueError("verification must be a string")
                        batons = list(state.get("batons") or [])
                        batons.append(dict(seq=len(batons) + 1, at=at, from_side=side, next_owner=owner,
                                           summary=summary.strip(), verification=verification or "", thread_id=thread_id,
                                           snapshot_baseline=snapshot, **fields))
                        next_state.update(batons=batons, phase=next_phase, owner=owner, latest_baseline=snapshot)
                        if thread_id:
                            next_state["active_thread_id"] = thread_id
                            ids = list(state.get("implementation_thread_ids") or [])
                            if thread_id not in ids:
                                ids.append(thread_id)
                            next_state["implementation_thread_ids"] = ids
                    else:
                        verdict = kwargs.get("verdict")
                        if verdict not in ("PASS", "FAIL", "PENDING_EVIDENCE"):
                            raise ValueError("Invalid verdict")
                        next_state.update(settlement=dict(verdict=verdict, summary=summary.strip(), audit_thread_id=thread_id,
                                                          snapshot_baseline=snapshot, at=at),
                                          phase="settled" if verdict == "PASS" else "executing",
                                          owner=None if verdict == "PASS" else owner)
                        if verdict != "PASS":
                            next_state["audit_thread_id"] = None
                    self._record(db, act, side, next_state)
                    db.execute("COMMIT")
                    return _sanitize_state(next_state)

                if act == "draft":
                    if phase != "align_blind":
                        raise ValueError(f"Cannot submit blind draft in phase '{phase}'")
                    if req_rev is not None and int(req_rev) != cur_rev:
                        raise ValueError(f"Revision mismatch: expected {cur_rev}, got {req_rev}")
                    submitted = list(state.get("submitted_sides") or [])
                    if side in submitted:
                        raise ValueError(f"Blind draft already submitted by {side} for epoch {state['epoch']}")
                    body = str(kwargs.get("body") or "").strip()
                    if not body:
                        raise ValueError("Draft body is required")
                    db.execute(
                        "INSERT INTO blind_drafts(epoch, side, body) VALUES (?, ?, ?)",
                        (state["epoch"], side, body),
                    )
                    submitted.append(side)
                    next_state = dict(state, submitted_sides=submitted)
                    if len(submitted) == len(SIDES):
                        rows = db.execute(
                            "SELECT side, body FROM blind_drafts WHERE epoch=?",
                            (state["epoch"],),
                        ).fetchall()
                        next_state.update(
                            revision=cur_rev + 1,
                            phase="align_discuss",
                            owner=state["initiator"],
                            drafts={r[0]: r[1] for r in rows},
                            round=0,
                        )
                    self._record(db, "draft", side, next_state)
                    db.execute("COMMIT")
                    return _sanitize_state(next_state)

                if act in ("propose", "counter"):
                    if phase != "align_discuss":
                        raise ValueError(f"Action '{act}' requires phase 'align_discuss', got '{phase}'")
                    if req_rev is not None and int(req_rev) != cur_rev:
                        raise ValueError(f"Revision mismatch: expected {cur_rev}, got {req_rev}")
                    if state.get("owner") != side:
                        raise ValueError(f"Turn owned by '{state.get('owner')}', not '{side}'")
                    rnd = int(state.get("round", 0))
                    if rnd >= 2:
                        raise ValueError("Maximum 2 rounds reached; agree or escalate unresolved trade-offs to user.")
                    expected = "propose" if rnd == 0 else "counter"
                    if act != expected:
                        raise ValueError(f"Round {rnd} requires '{expected}', not '{act}'")
                    plan = str(kwargs.get("plan") or "").strip()
                    if not plan:
                        raise ValueError("plan text is required")
                    first_owner = str(kwargs.get("first_owner") or "antigravity").strip().lower()
                    if first_owner not in SIDES:
                        raise ValueError(f"Invalid first_owner: {first_owner}")
                    reason = str(kwargs.get("reason") or "").strip() or None
                    plan_hash = hashlib.sha256(plan.encode("utf-8")).hexdigest()
                    next_state = dict(
                        state,
                        revision=cur_rev + 1,
                        owner=other,
                        round=rnd + 1,
                        first_owner=first_owner,
                        plan=plan,
                        reason=reason,
                        plan_hash=plan_hash,
                        agreed_by=[side],
                    )
                    self._record(db, act, side, next_state)
                    db.execute("COMMIT")
                    return _sanitize_state(next_state)

                if act == "agree":
                    if phase != "align_discuss":
                        raise ValueError(f"Cannot agree in phase '{phase}'")
                    if req_rev is not None and int(req_rev) != cur_rev:
                        raise ValueError(f"Revision mismatch: expected {cur_rev}, got {req_rev}")
                    if state.get("owner") != side:
                        raise ValueError(f"Turn owned by '{state.get('owner')}', not '{side}'")
                    if not state.get("round") or not state.get("plan_hash"):
                        raise ValueError("No proposed plan to agree on yet")
                    digest = str(kwargs.get("plan_hash") or "").strip().lower()
                    if digest != state["plan_hash"]:
                        raise ValueError("plan_hash mismatch; inspect current status and verify full plan SHA-256")
                    agreed_by = list(state.get("agreed_by") or [])
                    if side not in agreed_by:
                        agreed_by.append(side)
                    next_state = dict(
                        state,
                        revision=cur_rev + 1,
                        phase="agreed",
                        owner=state.get("first_owner") or "antigravity",
                        agreed_by=agreed_by,
                    )
                    self._record(db, "agree", side, next_state)
                    db.execute("COMMIT")
                    return _sanitize_state(next_state)

                if act == "escalate":
                    if phase != "align_discuss":
                        raise ValueError(f"Cannot escalate in phase '{phase}'")
                    if req_rev is not None and int(req_rev) != cur_rev:
                        raise ValueError(f"Revision mismatch: expected {cur_rev}, got {req_rev}")
                    issue = str(kwargs.get("issue") or "").strip()
                    if not issue:
                        raise ValueError("issue summary is required when escalating to user")
                    next_state = dict(
                        state,
                        revision=cur_rev + 1,
                        phase="needs_user",
                        owner=None,
                        issue=issue,
                    )
                    self._record(db, "escalate", side, next_state)
                    db.execute("COMMIT")
                    return _sanitize_state(next_state)

                if act == "resolve":
                    if phase != "needs_user":
                        raise ValueError(f"Can only resolve when phase is 'needs_user', got '{phase}'")
                    ruling = str(kwargs.get("ruling") or "").strip()
                    if not ruling:
                        raise ValueError("ruling text is required")
                    skip = bool(kwargs.get("skip_alignment", False))
                    next_state = dict(
                        state,
                        revision=cur_rev + 1,
                        ruling=ruling,
                        phase="agreed" if skip else "align_discuss",
                        owner=state.get("initiator") or "antigravity",
                        round=0 if not skip else state.get("round", 0),
                    )
                    if skip:
                        plan = state.get("plan")
                        plan = f"{plan}\n\n## User Ruling\n{ruling}" if plan else f"# User Ruling\n{ruling}"
                        next_state.update(plan=plan, plan_hash=hashlib.sha256(plan.encode("utf-8")).hexdigest())
                    self._record(db, "resolve", "user", next_state)
                    db.execute("COMMIT")
                    return _sanitize_state(next_state)

                raise ValueError(f"Unknown alignment action: {act}")
            except Exception:
                db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    @staticmethod
    def _execution_brief(state: dict[str, Any], project_path: str, prompt_text: str, is_audit: bool) -> str:
        phase = state.get("phase")
        if phase == "settled":
            raise ValueError("Alignment task is already settled")
        if phase not in ("agreed", "executing", "audit_pending"):
            raise ValueError("Alignment has not reached agreement")
        if Path(project_path).resolve() != Path(state["project_path"]).resolve():
            raise ValueError("Alignment project path does not match")
        def section(label: str, value: Any, budget: int) -> str:
            return label + "\n" + _truncate_utf8(json.dumps(value, ensure_ascii=False, indent=2), budget)

        meta = {key: state.get(key) for key in ("task_id", "plan_hash", "baseline", "latest_baseline")}
        parts = [section("### Alignment metadata", meta, 1200),
                 section("### User ruling", state.get("ruling"), 2500)]
        settlement = state.get("settlement") or {}
        if settlement.get("verdict") in ("FAIL", "PENDING_EVIDENCE"):
            parts.append(section("### Previous audit", {k: settlement.get(k) for k in ("verdict", "summary")}, 2500))
        batons = state.get("batons") or []
        if is_audit:
            claims = [{key: b.get(key) for key in ("seq", "summary", "touched_files", "verification")} for b in reversed(batons[-3:])]
            parts.append("### Unverified Builder Handoff Claims (Untrusted \u2014 Verify Against Workspace)\n" + "\n".join(
                _truncate_utf8(json.dumps(claim, ensure_ascii=False), 1100) for claim in claims))
        else:
            latest = batons[-1] if batons else {}
            parts.append("### Latest completed and next steps\n" + "\n".join(
                section(key, latest.get(key), 700) for key in ("next_steps", "completed_steps")))
            recent = [{key: b.get(key) for key in ("seq", "summary", "touched_files", "verification")} for b in batons[-3:]]
            parts.append(section("### Recent handoffs", recent, 2000))
        required = "\n\n".join(parts)
        # Reserve space for the caller's instruction before allocating the remainder to the plan.
        prompt = _truncate_utf8(prompt_text, 4096)
        fixed = required + "\n\n### Agreed plan\n" + "\n\n" + prompt
        remaining = 16384 - len(fixed.encode("utf-8"))
        plan = _truncate_utf8(str(state.get("plan") or ""), max(0, remaining))
        return required + "\n\n### Agreed plan\n" + plan + "\n\n" + prompt

    def build_execution_brief(self, task_id: str, project_path: str, prompt_text: str, *, is_audit: bool = False) -> tuple[dict, str]:
        state = self.get_status(task_id)
        return state, self._execution_brief(state, project_path, prompt_text, is_audit)

    def claim_launch(self, task_id: str, project_path: str, prompt_text: str, *, is_audit: bool = False, ttl_seconds: float = 300.0) -> tuple[dict, str, str]:
        with self._lock:
            if not self._db_path(task_id).is_file():
                raise FileNotFoundError(f"Alignment task not found: {task_id}")
            db = self._open(task_id)
            try:
                db.execute("BEGIN IMMEDIATE")
                state = self._latest(db)
                prompt = self._execution_brief(state, project_path, prompt_text, is_audit)
                if is_audit and state.get("phase") not in ("executing", "audit_pending"):
                    raise ValueError("Audit requires execution to have started")
                pending = state.get("pending_launch")
                if pending and time.time() < float(pending.get("expires_at", float(pending.get("at", 0)) + 300)):
                    raise ValueError("Another launch is already in progress for this alignment task")
                launch_id = uuid.uuid4().hex
                now = time.time()
                state["pending_launch"] = dict(launch_id=launch_id, is_audit=is_audit, epoch=state["epoch"], revision=state["revision"], plan_hash=state.get("plan_hash"), at=now, expires_at=now + max(300.0, float(ttl_seconds)))
                self._record(db, "claim_launch", "system", state)
                db.execute("COMMIT")
                return _sanitize_state(state), prompt, launch_id
            except Exception:
                db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    def commit_launch(self, task_id: str, launch_id: str, *, thread_id: str, is_audit: bool = False) -> dict[str, Any]:
        if not isinstance(thread_id, str) or not thread_id.strip():
            raise ValueError("thread_id is required")
        with self._lock:
            db = self._open(task_id)
            try:
                db.execute("BEGIN IMMEDIATE")
                state = self._latest(db)
                if state.get("phase") == "settled":
                    raise ValueError("Alignment task is already settled")
                pending = state.get("pending_launch") or {}
                if (pending.get("launch_id") != launch_id or pending.get("epoch") != state.get("epoch")
                    or pending.get("plan_hash") != state.get("plan_hash") or pending.get("revision") != state.get("revision")
                    or pending.get("is_audit") != is_audit):
                    raise ValueError("Launch claim is stale or does not match")
                state.pop("pending_launch", None)
                if is_audit:
                    state.update(audit_thread_id=thread_id, phase="audit_pending")
                else:
                    ids = list(state.get("implementation_thread_ids") or [])
                    if state.get("active_thread_id") and state["active_thread_id"] not in ids:
                        ids.append(state["active_thread_id"])
                    if thread_id not in ids:
                        ids.append(thread_id)
                    state.update(active_thread_id=thread_id, implementation_thread_ids=ids, phase="executing", owner="codex", audit_thread_id=None)
                state["revision"] = int(state.get("revision", 0)) + 1
                self._record(db, "commit_launch", "system", state)
                db.execute("COMMIT")
                return _sanitize_state(state)
            except Exception:
                db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    def abort_launch(self, task_id: str, launch_id: str, *, error: str = "", thread_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            db = self._open(task_id)
            try:
                db.execute("BEGIN IMMEDIATE")
                state = self._latest(db)
                if (state.get("pending_launch") or {}).get("launch_id") != launch_id:
                    raise ValueError("Launch claim does not match")
                state.pop("pending_launch", None)
                state["last_launch_error"] = str(error)
                if thread_id:
                    state["last_failed_thread_id"] = thread_id
                self._record(db, "abort_launch", "system", state)
                db.execute("COMMIT")
                return _sanitize_state(state)
            except Exception:
                db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    def find_task_for_implementation_thread(self, thread_id: str) -> dict[str, Any] | None:
        with self._lock:
            for path in self.root.glob("*.sqlite"):
                state = self.get_status(path.stem)
                if state.get("active_thread_id") == thread_id or thread_id in (state.get("implementation_thread_ids") or []):
                    return state
        return None
