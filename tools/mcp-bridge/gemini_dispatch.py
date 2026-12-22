"""Gemini-only HTTP session tracking and local dispatch checks."""
from collections import OrderedDict
import hashlib
import os
from pathlib import PurePosixPath
import re
import secrets
import time

from starlette.responses import Response

from gemini_reads import GET, STATUS, failed, query, unpack
from mcp_timing import http, phase
from project_reads import windows_path
from stdio_mcp import StdioUnavailable


def local_project_path(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Supply an absolute local project path.")
    if os.name == "nt" or re.match(r"^[A-Za-z]:[\\/]", value):
        return windows_path(value)
    path = PurePosixPath(value)
    if not path.is_absolute() or any(part == ".." or re.search(r"[\x00-\x1f]", part) for part in path.parts[1:]):
        raise ValueError("Supply an absolute local project path.")
    return path


class Sessions:
    """Single OAuth client. IDs never replace bearer auth or store task state."""
    def __init__(self):
        self.active = OrderedDict()
        self.key = secrets.token_bytes(32)

    def trace(self, request, state, sid=None):
        fields = http.get()
        if fields is None:
            return
        fields["session"] = state
        if sid:
            fields["session_tag"] = hashlib.blake2s(sid.encode(), key=self.key, digest_size=8).hexdigest()
        # Tailscale may pool sockets. This identifies only the local proxy hop.
        peer = request.scope.get("client")
        if peer:
            fields["hop"] = hashlib.blake2s(repr(peer).encode(), key=self.key, digest_size=6).hexdigest()

    def check(self, request):
        now = time.monotonic()
        while self.active and next(iter(self.active.values())) <= now:
            self.active.popitem(last=False)
        ids = request.headers.getlist("mcp-session-id")
        if not ids:
            self.trace(request, "absent")
            return None
        if len(ids) != 1 or ids[0] not in self.active:
            self.trace(request, "unknown")
            return Response(status_code=404)
        sid = ids[0]
        del self.active[sid]
        if request.method == "DELETE":
            self.trace(request, "closed", sid)
            return Response(status_code=204)
        self.active[sid] = now + 3600
        self.trace(request, "returned", sid)
        return None

    def issue(self, request, response):
        if len(self.active) >= 1024:
            self.active.popitem(last=False)
        sid = secrets.token_urlsafe(32)
        self.active[sid] = time.monotonic() + 3600
        response.headers["Mcp-Session-Id"] = sid
        response.headers["Cache-Control"] = "no-store"
        self.trace(request, "issued", sid)


class PreflightRejected(Exception):
    pass


async def check_dispatch(upstream, name, args):
    if not isinstance(args.get("prompt"), str) or not args["prompt"].strip():
        raise PreflightRejected("Missing task prompt.")
    continuing = name == "codex_continue_thread"
    tid = args.get("thread_id")
    project = args.get("project")
    if continuing:
        if not isinstance(tid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", tid):
            raise PreflightRejected("Invalid thread ID.")
    elif not isinstance(project, str) or not project.strip():
        raise PreflightRejected("Specify a registered project ID or absolute project path.")
    try:
        check = await query(upstream, {"name": STATUS, "arguments": {"include_projects": True}})
        if failed(check):
            raise PreflightRejected("Companion status or project list unavailable.")
        data = unpack(check)
        if data["paused"] or data["dsh_fallback_active"] or not data["preflight_ready"]:
            raise PreflightRejected("Companion paused, fallback active or not ready.")
        projects = data["projects"]
        if continuing:
            with phase("upstream_ms"), phase("thread_check_ms"):
                detail = await upstream.request("tools/call", {"name": GET, "arguments": {"thread_id": tid}})
            if failed(detail):
                raise PreflightRejected("Cannot verify original thread.")
            thread = unpack(detail)["thread"]
            if (thread["thread_id"] != tid or not isinstance(thread["state"], str) or not thread["state"]
                    or thread["state"] in ("starting", "running", "interrupting")):
                raise PreflightRejected("Thread mismatch or still active.")
            project = thread["project_path"]
        matches = [p for p in projects if p["id"] == project]
        if not matches:
            target = local_project_path(project)
            matches = [p for p in projects if local_project_path(p["path"]) == target]
        if len(matches) != 1:
            raise PreflightRejected("No unique registered project matches.")
        selected = matches[0]
        local_project_path(selected["path"])
        if continuing and (thread.get("project_id") not in (None, selected["id"])
                           or local_project_path(project) != local_project_path(selected["path"])):
            raise PreflightRejected("Thread project binding changed.")
        return selected["id"]
    except (StdioUnavailable, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise PreflightRejected("Cannot confirm Companion status, thread or registered project.") from exc
