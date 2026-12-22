"""Opt-in secondary stdio for a locally registered Gemini controller."""
import asyncio
from dataclasses import dataclass
import json
import logging
import re
from uuid import uuid4

from admission import check_fresh
from gemini_dispatch import PreflightRejected
from gemini_reads import failed, query, STATUS, unpack
from project_reads import windows_path
from stdio_mcp import StdioUnavailable

CONTEXT = "companion_context"
JOB = "companion_job"
READS = {CONTEXT, JOB}
SUBMIT = {"companion_delegate", "companion_review", "companion_engineer"}
CONTROL = {"companion_accept", "companion_cancel"}
MUTATIONS = SUBMIT | CONTROL
ALLOWED = READS | MUTATIONS
CHANNEL = "gemini-rust-v1"
# The public interface is intentionally narrower than the local MCP interface.
# A new tool or a host-specific option needs an explicit web contract.
INPUTS = {
    CONTEXT: set(), JOB: {"operation_id", "wait_ms"},
    "companion_delegate": {"operation_id", "task", "previous_id", "write", "controller_can_finish"},
    "companion_review": {"operation_id", "criteria"},
    "companion_engineer": {"operation_id", "task", "previous_id", "route"},
    "companion_cancel": {"operation_id"},
    "companion_accept": {"operation_id", "digest", "evidence"},
}
ID = r"^op-[0-9a-f]{32}$"
log = logging.getLogger(__name__)


def uncertain(operation, status):
    return {"status": status,
            "target_operation_id": operation.get("target_operation_id", operation["operation_id"]),
            "next": "Check companion_job once using target_operation_id as operation_id. "
                    "Do not resubmit, change IDs or switch to codex_* threads."}


def local_path(raw):
    # Rust canonicalize() on Windows emits the extended-length drive prefix.
    # Do not enable UNC paths, devices or arbitrary NT namespaces.
    if isinstance(raw, str) and raw.startswith("\\\\?\\") and re.match(r"[A-Za-z]:\\", raw[4:]):
        raw = raw[4:]
    return windows_path(raw)


def tools_for_gemini(tools, context):
    writable = context.get("write") is True
    can_query = any(t["name"] == JOB and "operation_id" in t["inputSchema"]["properties"]
                    and set(t["inputSchema"].get("required", ())) <= INPUTS[JOB] for t in tools)
    for tool in tools:
        name = tool["name"]
        if name not in ALLOWED:
            continue
        if name in MUTATIONS and not can_query:
            continue
        if name == "companion_review" and context.get("independent_review") is not True:
            continue
        if name == "companion_accept" and not writable:
            continue
        schema = tool["inputSchema"]
        props = {k: v for k, v in schema["properties"].items() if k in INPUTS[name]}
        required = list(schema.get("required", ()))
        if name == "companion_delegate" and not writable:
            props.pop("write", None)
        if name == "companion_engineer":
            if not writable or context.get("workmode") not in ("auto", "on"):
                continue
            routes = []
            advertised = props.get("route", {}).get("enum", ())
            if context.get("advisor") is True and "consult" in advertised:
                routes.append("consult")
            if context.get("dsh") is True:
                if "implement" in advertised and (context["workmode"] == "auto" or context.get("advisor") is True):
                    routes.append("implement")
                if context.get("advisor") is True and "guided" in advertised:
                    routes.append("guided")
            if not routes:
                continue
            props["route"] = {"type":"string", "enum":routes}
            if "implement" not in routes and "route" not in required:
                required.append("route")
        if not set(required) <= props.keys() or (name != CONTEXT and "operation_id" not in props):
            continue
        if name == CONTEXT:
            yield {**tool, "description": "Check the Gemini Rust channel, project, permissions, "
                   "available tools and the next operation ID before a new delegation. Never switch "
                   "a submitted task between Rust jobs and codex_* threads.",
                   "inputSchema": {"type":"object","properties":{},"additionalProperties":False}}
            continue
        desc = tool["description"]
        job = {"type": "string", "pattern": ID, "description": "Original Rust submission operation_id."}
        if name in CONTROL:
            # A mutation ticket identifies this change, not the Rust operation it targets.
            props["target_operation_id"] = job
            required.append("target_operation_id")
            desc += " Use target_operation_id for the original job and a NEW operation_id for this change."
        elif name in SUBMIT:
            desc += (" Return the acceptance receipt and end the turn. Use companion_job with the "
                     "original operation_id on request. Never resubmit through codex_start_thread.")
        elif name == JOB:
            desc = ("Get one Rust job by the original submission operation_id when the user asks. "
                    "No polling. An unknown outcome must not be retried or switched to codex_*.")
        if "previous_id" in props:
            props["previous_id"] = job
        props["operation_id"] = job if name == JOB else {
            "type": "string", "pattern": ID,
            "description": "Use a fresh next_operation_id from companion_context or companion_job. Never resubmit with a different ID.",
        }
        if "operation_id" not in required:
            required.append("operation_id")
        yield {**tool, "description": desc, "inputSchema": {
            **schema, "properties": props, "required": required, "additionalProperties": False}}


@dataclass
class Bound:
    info: dict
    project: str
    root: str
    context: dict
    tools: dict


class RustCompanion:
    def __init__(self, client):
        self.client = client

    async def preflight(self, upstream, project_reads):
        """Recheck on every call, including job reads and ledger replays."""
        try:
            info = await self.client.ready()
            if info["serverInfo"]["name"] != "companion-next-controller":
                raise PreflightRejected("Unexpected Rust MCP server.")
            context = await self.client.request("tools/call", {"name": CONTEXT, "arguments": {}},
                                                expected_info=info)
            if failed(context):
                raise PreflightRejected("Gemini controller unavailable.")
            ctx = unpack(context)
            if (ctx["root_controller"], ctx["caller"], ctx["role"]) != ("gemini", "gemini", "controller"):
                raise PreflightRejected("Unexpected Rust controller binding.")
            if (ctx["policy"] != "hosts-v1" or ctx["executor"] != "codex"
                    or not re.fullmatch(r"[0-9a-f]{64}", ctx["grant_version"])):
                raise PreflightRejected("Cannot confirm local Rust authorization.")
            path = local_path(ctx["module"])
            if project_reads is not None and path not in project_reads.approved_roots:
                raise PreflightRejected("Bound project outside the approved project roots.")
            status = await query(upstream, {"name": STATUS, "arguments": {"include_projects": True}})
            if failed(status):
                raise PreflightRejected("Project preflight unavailable.")
            data = unpack(status)
            if not data["preflight_ready"] or data["paused"] or data["dsh_fallback_active"]:
                raise PreflightRejected("Companion paused, fallback active or not ready.")
            matches = []
            for project in data["projects"]:
                roots = project.get("roots", [])
                if not isinstance(roots, list):
                    raise PreflightRejected("Invalid project catalog.")
                for raw in (project["path"], *roots):
                    try:
                        equal = local_path(raw) == path
                    except ValueError:
                        continue
                    if equal:
                        matches.append(project["id"])
                        break
            if len(matches) != 1:
                raise PreflightRejected("No unique registered project matches.")
            catalog = await self.client.request("tools/list", {}, expected_info=info)
            tools = {t["name"]: t for t in tools_for_gemini(catalog["result"]["tools"], ctx)}
            if CONTEXT not in tools:
                raise PreflightRejected("Rust controller unavailable.")
            return Bound(info, matches[0], str(path), ctx, tools)
        except (StdioUnavailable, TimeoutError, ValueError, KeyError, IndexError, TypeError,
                AttributeError, RecursionError) as exc:
            raise PreflightRejected("Cannot verify the registered Rust controller.") from exc

    async def discovery(self, upstream, project_reads):
        # Optional controller outages must not take down legacy tool discovery.
        try:
            async with asyncio.timeout(2):
                bound = await self.preflight(upstream, project_reads)
                return list(bound.tools.values())
        except (PreflightRejected, TimeoutError):
            log.info("Optional Rust tools unavailable or project preflight rejected.")
            return []

    @staticmethod
    def validate(bound, name, args):
        if name not in bound.tools or not isinstance(args, dict):
            return False
        if name == CONTEXT:
            return not args
        if name == "companion_delegate" and "write" in args:
            if bound.context.get("write") is not True or type(args["write"]) is not bool:
                return False
        if "controller_can_finish" in args and type(args["controller_can_finish"]) is not bool:
            return False
        schema = bound.tools[name]["inputSchema"]
        if args.keys() - schema["properties"].keys() or not set(schema["required"]).issubset(args):
            return False
        if name == "companion_engineer" and args.get("route","implement") not in schema["properties"]["route"]["enum"]:
            return False
        if name in CONTROL and args["operation_id"] == args["target_operation_id"]:
            return False
        return all(isinstance(args[k], str) and re.fullmatch(ID, args[k])
                   for k in ("previous_id", "target_operation_id", "operation_id") if k in args)

    async def call(self, bound, name, arguments, *, admission=False):
        if name == CONTEXT:
            # Do not forward account details, policy paths or arbitrary metadata.
            safe = {k: bound.context[k] for k in ("root_controller", "role", "caller", "workmode", "write", "dsh",
                    "independent_review", "advisor", "executor") if k in bound.context}
            safe.update(module=bound.root, project_id=bound.project, tools=sorted(bound.tools),
                        channel=CHANNEL, admission=admission)
            if not admission:
                safe["next_operation_id"] = "op-" + uuid4().hex
            return {"result": {"content": [{"type": "text", "text": json.dumps(safe, ensure_ascii=False)}]}}
        args = dict(arguments)
        if name == JOB and "wait_ms" in bound.tools[JOB]["inputSchema"]["properties"]:
            args.setdefault("wait_ms", 0)
        if name in CONTROL:
            args["operation_id"] = args.pop("target_operation_id")
        check_fresh()
        response = await self.client.request("tools/call", {"name": name, "arguments": args},
                                             expected_info=bound.info)
        if not failed(response):
            data = unpack(response)
            if (data.get("operation_id") != args["operation_id"]
                    or not isinstance(data.get("state"), str) or not data["state"]):
                raise StdioUnavailable("Rust operation receipt mismatch.")
            data = {k: data[k] for k in ("binding", "project", "execution_id", "profile", "operation_id",
                    "executor", "model", "session_id", "message_id", "sdk_turn", "events", "state",
                    "elapsed_s", "result", "error", "engineering") if k in data}
            if name == JOB and not admission:
                data["next_operation_id"] = "op-" + uuid4().hex
            if name in CONTROL:
                data["target_operation_id"] = args["operation_id"]
            return {"result": {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}}
        return response
