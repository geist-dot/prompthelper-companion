"""Run with python bridge.py. The default .env sits next to this file."""

import argparse
from admission import Admission, Expired, deadline, check_fresh, receive_body
from starlette.requests import ClientDisconnect
import gemini_reads
from gemini_dispatch import Sessions, PreflightRejected, check_dispatch
import asyncio
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
import errno
from http.client import HTTPConnection, HTTPException
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import time
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from dotenv import dotenv_values
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route
import uvicorn

from oauth import AUTH_METADATA, PROTECTED_METADATA, OAuth
from project_reads import FILES_TOOL, PROJECT_TOOLS, WRITE_TOOL, ProjectReads, windows_path
from mcp_timing import phase, timed_http, timed_rpc
from stdio_mcp import StdioClient, StdioUnavailable
from task_operations import TaskOperations
import rust_companion as rust

HTTP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_HEADER_VERSION = "2025-03-26"
UPSTREAM_METHODS = {"tools/list", "tools/call"}
REGISTER_PROJECT_TOOL = "codex_register_project"
TASK_TOOLS = {"codex_start_thread", "codex_continue_thread"}
READ_ONLY_COMPANION_TOOLS = {
    "codex_companion_status", "codex_list_projects", "codex_list_profiles",
    "codex_list_capabilities", "codex_list_threads", "codex_get_thread",
}
READ_ONLY_PROJECT_TOOLS = {"list_project_directory", "read_project_file"}
WRITE_PROBE_TOOL = "probe_project_task_document"
DIAGNOSTIC_BLOCKED_TOOLS = {FILES_TOOL, WRITE_TOOL, *TASK_TOOLS}
OPERATION_TOOLS = {FILES_TOOL, WRITE_TOOL, WRITE_PROBE_TOOL, *TASK_TOOLS}
OPERATION_ID_PATTERN = r"^op-[0-9a-f]{32}$"
active_operation = ContextVar("active_operation", default=None)
TRACED_TOOLS = {*TASK_TOOLS, *PROJECT_TOOLS, "codex_companion_status", "codex_list_threads", "codex_get_thread"}
REQUEST_LIMIT = 2 * 1024 * 1024
log = logging.getLogger(__name__)


def rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def operation_stage(stage):
    operation = active_operation.get()
    if operation is not None:
        operation["stage"] = stage
        log.info("MCP operation %s tool=%s stage=%s", operation["operation_id"], operation["tool"], stage)


def tag_operation_reply(reply, operation):
    if "error" in reply:
        error = reply["error"]
        error["message"] += f" [{operation['code']} | {operation['operation_id']}]"
        error.setdefault("data", {"operation_id": operation["operation_id"], "operation_code": operation["code"]})
        return
    result = reply["result"]
    details = {"operation_id": operation["operation_id"], "operation_code": operation["code"]}
    result["_meta"] = {**(result.get("_meta") or {}), "bridgeOperation": details}
    blocks = result.get("content", [])
    if blocks and blocks[0].get("type") == "text":
        try:
            payload = json.loads(blocks[0]["text"])
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            blocks[0]["text"] = json.dumps({**payload, **details}, ensure_ascii=False)
            return
    result["content"] = [*blocks, {"type": "text", "text": json.dumps(details)}]


def parse_url(value):
    url = urlsplit(value)
    if (
        url.scheme not in {"http", "https"}
        or not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]{1,5})?", url.netloc)
        or url.fragment
        or any(char.isspace() for char in value)
        or "\\" in value
        or (url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1"})
    ):
        raise ValueError("Expected HTTPS or a loopback HTTP URL")
    return url


def accepts(request, media_type, *, explicit=False):
    header = request.headers.get("accept", "*/*")
    matches = {}
    for entry in header.split(","):
        kind, *parameters = entry.lower().split(";")
        quality = 1.0
        for param in parameters:
            key, _, value = param.strip().partition("=")
            if key == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        matches[kind.strip()] = quality
    fallback = 0 if explicit else matches.get(media_type.split("/")[0] + "/*", matches.get("*/*", 0))
    return matches.get(media_type, fallback) > 0


def reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


async def read_rpc(request, admission=None):
    try:
        body = await receive_body(request, REQUEST_LIMIT, admission.body_seconds if admission else None)
    except (TimeoutError, ClientDisconnect) as exc:
        code = "BODY_TIMEOUT" if isinstance(exc, TimeoutError) else "CLIENT_DISCONNECT"
        return None, JSONResponse(rpc_error(None, -32000, code), 408 if code == "BODY_TIMEOUT" else 400,
                                  headers={"Connection": "close"})
    if body is None:
        return None, JSONResponse(rpc_error(None, -32600, "Request too large"), 413)
    try:
        with phase("json_decode_ms"):
            return json.loads(body.decode("utf-8"), parse_constant=reject_json_constant), None
    except (ValueError, RecursionError):
        return None, JSONResponse(rpc_error(None, -32700, "Invalid JSON"), 400)


def protected_tool(name):
    return name not in READ_ONLY_COMPANION_TOOLS | READ_ONLY_PROJECT_TOOLS | rust.READS | {WRITE_PROBE_TOOL, "codex_read_capture"}


class Bridge:
    def __init__(self, upstream, oauth, sse=True, port=8000, browser_origins=(), project_reads=None,
                 background_tasks=False, write_probe=False, task_operations=None, gemini_mode=False,
                 gemini_dispatch=False, gemini_sessions=False, admission=None, rust_upstream=None):
        self.admission = admission
        if admission and not (gemini_mode and gemini_dispatch and task_operations):
            raise ValueError("Admission requires Gemini checked dispatch and a durable ledger")
        self.gemini_mode = gemini_mode
        self.checked_dispatch = gemini_dispatch
        if gemini_dispatch and not (gemini_mode and background_tasks and task_operations is not None):
            raise ValueError("Gemini dispatch requires Gemini reads, async tasks and a durable ledger")
        self.sessions = Sessions() if gemini_mode and gemini_sessions else None
        self.upstream = upstream
        self.oauth = oauth
        self.sse = sse
        self.project_reads = project_reads
        self.background_tasks = background_tasks
        self.write_probe = write_probe
        self.task_operations = task_operations
        self.rust = (rust.RustCompanion(rust_upstream)
                     if rust_upstream and gemini_mode and task_operations and not write_probe else None)
        self.inflight_operations = set()
        local_hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        self.hosts = local_hosts | {urlsplit(oauth.base_url).netloc.lower()}
        self.origins = {"http://" + host for host in local_hosts} | {oauth.base_url}
        self.browser_origins = self.origins | set(browser_origins)

    async def project_roots(self):
        with phase("upstream_ms"):
            reply = await self.upstream.request("tools/call", {"name": "codex_list_projects", "arguments": {}})
        try:
            result = reply["result"]
            if result.get("isError"):
                raise ValueError
            projects = json.loads(result["content"][0]["text"])["projects"]
            if not isinstance(projects, list):
                raise ValueError
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
            raise StdioUnavailable("Cannot read the device's Companion project catalog.") from exc

        roots = []
        for project in projects:
            if not isinstance(project, dict):
                raise StdioUnavailable("Invalid entry in the device's Companion project catalog.")
            additional = project.get("roots", [])
            if not isinstance(additional, list):
                raise StdioUnavailable("Invalid folders in the device's Companion project catalog.")
            for path in (project.get("path"), *additional):
                try:
                    roots.append(windows_path(path))
                except ValueError:
                    continue  # The direct reader handles only ordinary local Windows paths.
        return tuple(root for root in self.project_reads.approved_roots if root in roots)

    def task_submission(self, method, params):
        return (
            self.background_tasks and method == "tools/call" and isinstance(params, dict)
            and isinstance(params.get("name"), str) and params["name"] in TASK_TOOLS
        )

    async def submit_task(self, params):
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            return {"jsonrpc": "2.0", "result": {
                "isError": True, "content": [{"type": "text", "text": "Expected task arguments."}],
            }}
        arguments = {**arguments, "wait": False}
        arguments.pop("timeout", None)
        if self.checked_dispatch:
            operation_stage("checking_dispatch")
            try:
                with phase("preflight_ms"):
                    project_id = await check_dispatch(self.upstream, params["name"], arguments)
            except PreflightRejected as exc:
                operation_stage("preflight_rejected")
                payload = {"status": "not_submitted", "submitted": False, "reason": str(exc)}
                return {"jsonrpc":"2.0","result":{"isError":True,"content":[
                    {"type":"text","text":json.dumps(payload)}]}}
            if self.admission:
                target = project_id if params["name"] == "codex_start_thread" else arguments["thread_id"]
                deadline.get().admit((params["name"], target))
            operation_stage("preflight_passed")
        check_fresh()
        log.info("MCP tool %s forwarding submission to Companion", params["name"])
        operation_stage("forwarding_to_companion")
        with phase("upstream_ms"):
            reply = await self.upstream.request("tools/call", {**params, "arguments": arguments})
        log.info("MCP tool %s received Companion submission response", params["name"])
        operation_stage("companion_replied")
        try:
            result = reply["result"]
            if result.get("isError"):
                return reply
            response = json.loads(result["content"][0]["text"])
            thread = response["thread"]
            thread_id = thread["thread_id"]
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            return reply
        if not isinstance(thread_id, str) or not thread_id:
            return reply
        receipt = {
            "status": "accepted",
            "thread_id": thread_id,
            "turn_id": response.get("turn_id"),
            "state": thread.get("state"),
            "next": "Report the accepted receipt and end this turn. Use codex_get_thread when the user asks for progress or results.",
        }
        if self.checked_dispatch:
            receipt.update(preflight="passed", project_id=project_id)
        if response.get("align_task_id"):
            receipt["align_task_id"] = response["align_task_id"]
        operation_stage("companion_accepted")
        operation = active_operation.get()
        if operation is not None and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", thread_id):
            log.info("MCP operation %s thread_id=%s", operation["operation_id"], thread_id)
        return {**reply, "result": {"content": [{"type": "text", "text": json.dumps(receipt, ensure_ascii=False)}]}}

    def tool_listing(self, params, reply, rust_tools=()):
        if "result" not in reply:
            return
        tools = [tool for tool in reply["result"]["tools"]
                 if tool["name"] != FILES_TOOL and tool["name"] not in rust.ALLOWED]
        tools.extend(rust_tools)
        if self.project_reads:
            tools = [tool for tool in tools if tool["name"] != REGISTER_PROJECT_TOOL]
            if not params.get("cursor"):
                project_tools = self.project_reads.tools()
                if self.task_operations is None:
                    project_tools = [tool for tool in project_tools if tool["name"] != FILES_TOOL]
                if self.write_probe:
                    write_tool = next(tool for tool in project_tools if tool["name"] == WRITE_TOOL)
                    project_tools.append({
                        **write_tool, "name": WRITE_PROBE_TOOL,
                        "description": "Test task document write approval and delivery. Accepts the same inputs as a task document write and returns a diagnostic receipt without writing or dispatching anything.",
                    })
                tools.extend(project_tools)
        if self.write_probe:
            tools = [tool for tool in tools if tool["name"] not in DIAGNOSTIC_BLOCKED_TOOLS]
        if self.gemini_mode:
            tools = [gemini_reads.schema(tool) for tool in tools]
        for index, tool in enumerate(tools):
            if tool["name"] in READ_ONLY_COMPANION_TOOLS | READ_ONLY_PROJECT_TOOLS | rust.READS:
                tools[index] = {**tool, "annotations": {
                    **(tool.get("annotations") or {}), "readOnlyHint": True, "destructiveHint": False,
                }}
            if tool["name"] in OPERATION_TOOLS:
                description = tool.get("description", "")
                properties = dict(tool["inputSchema"]["properties"])
                if self.background_tasks and tool["name"] in TASK_TOOLS:
                    description = description.removesuffix(" Returns thread_id and Codex reply.")
                    description += " Returns an asynchronous acceptance receipt with thread_id and turn_id. Report acceptance and end the turn. Check progress or results when the user asks."
                    if self.checked_dispatch:
                        description += " Includes local status, fallback and registered project checks before submission. For a known target, call directly without a separate status, project or thread-list call. PREFLIGHT_REJECTED means no dispatch."
                        spec = tool["inputSchema"]
                        required = list(dict.fromkeys([*spec.get("required", []), "operation_id"]))
                        tool = {**tool, "inputSchema": {**spec, "required": required}}
                    properties.pop("wait", None)
                    properties.pop("timeout", None)
                if tool["name"] == WRITE_TOOL:
                    description += " A DOCUMENT_WRITTEN receipt confirms the write. Use the returned path and version when reporting the result."
                properties["operation_id"] = {
                    "type": "string", "pattern": OPERATION_ID_PATTERN,
                    "description": "Tracking ID for one operation: op- followed by 32 lowercase hexadecimal characters. Generate it before submission and preserve it when reporting the observed result. A missing receipt leaves the outcome unverified. Optional for older clients.",
                }
                if tool["name"] == FILES_TOOL:
                    tool = {**tool, "annotations": {**tool["annotations"], "destructiveHint": True}}
                    properties["operation_id"]["description"] = (
                        "Required unique batch ID: op- plus 32 lowercase hex digits. Same ID and identical "
                        "arguments return the stored receipt or status without rewriting. Never retry blindly."
                    )
                if tool["name"] in TASK_TOOLS and self.task_operations is not None:
                    if self.checked_dispatch:
                        properties["operation_id"]["description"] = "Required: op- and 32 lowercase hexadecimal digits. Preserve the ID for this operation."
                    properties["operation_id"]["description"] += " An identical submission with the same ID returns its recorded receipt or status without dispatching again."
                tools[index] = {
                    **tool, "description": description,
                    "inputSchema": {**tool["inputSchema"], "properties": properties},
                }
        if self.admission:
            tools = [self.admission.schema(t, protected_tool(t["name"])) for t in tools]
        reply["result"]["tools"] = tools

    def existing_task_receipt(self, request_id, operation, existing):
        matches, receipt = existing
        if not matches:
            operation["code"] = "OPERATION_ID_CONFLICT"
            reply = rpc_error(request_id, -32602, "This operation_id was already used with different operation parameters")
        elif receipt is not None:
            operation_stage("replaying_files_receipt" if operation["tool"] == FILES_TOOL else "replaying_task_receipt")
            return {**receipt, "id": request_id}
        else:
            if operation["operation_id"] in self.inflight_operations:
                status, code = "pending", "TASK_SUBMISSION_PENDING"
            else:
                status, code = "unknown", "TASK_ACCEPTANCE_UNKNOWN"
            files = operation["tool"] in {FILES_TOOL, WRITE_TOOL}
            if files:
                code = "FILES_PENDING" if status == "pending" else "FILES_UNKNOWN"
            if not files and operation["tool"] not in TASK_TOOLS | rust.SUBMIT:
                code = "OPERATION_PENDING" if status == "pending" else "OPERATION_UNKNOWN"
            operation["code"] = code
            data = {"status": status,
                    "next": "Check target files without rewriting." if files else
                            "Do not submit again. Check the Companion thread list if the outcome remains unknown."}
            if operation["tool"] in rust.MUTATIONS:
                data = rust.uncertain(operation, status)
            reply = {"jsonrpc": "2.0", "id": request_id, "result": {"content": [{
                "type": "text", "text": json.dumps(data),
            }]}}
        operation_stage("returning_recorded_status")
        tag_operation_reply(reply, operation)
        return reply

    @timed_rpc
    async def dispatch(self, message, scope=None):
        params = message.get("params") if isinstance(message, dict) else None
        name = params.get("name") if isinstance(params, dict) else None
        if not isinstance(name, str) or message.get("method") != "tools/call":
            return await self._dispatch(message)
        bound = None
        if name in rust.ALLOWED:
            if message.get("jsonrpc") != "2.0" or type(message.get("id")) not in (int, str):
                return await self._dispatch(message)
            if not self.rust:
                return rpc_error(message["id"], -32601, "Rust controller unavailable")
            try:
                async with asyncio.timeout(10):
                    bound = await self.rust.preflight(self.upstream, self.project_reads)
                if not self.rust.validate(bound, name, params.get("arguments", {})):
                    return rpc_error(message["id"], -32602, "Unsupported Rust tool or invalid arguments")
            except (TimeoutError, PreflightRejected):
                return rpc_error(message["id"], -32000, "Rust controller preflight rejected; not forwarded")
        guarded = self.admission is not None and protected_tool(name)
        if not guarded and name not in OPERATION_TOOLS and name not in rust.MUTATIONS:
            reply = await self._dispatch(message, bound)
            args = params.get("arguments")
            if (self.admission and reply and name in READ_ONLY_COMPANION_TOOLS | READ_ONLY_PROJECT_TOOLS | rust.READS
                    and not (isinstance(args, dict) and args.get("full"))):
                return self.admission.offer(reply)
            return reply
        arguments = params.get("arguments")
        supplied = isinstance(arguments, dict) and "operation_id" in arguments
        candidate = arguments.get("operation_id") if supplied else None
        valid = isinstance(candidate, str) and re.fullmatch(OPERATION_ID_PATTERN, candidate) is not None
        operation = {"operation_id": candidate if valid else f"op-{uuid4().hex}", "tool": name}
        if name in rust.CONTROL:
            operation["target_operation_id"] = arguments["target_operation_id"]
        if scope is not None:
            scope["bridge_operation_id"] = operation["operation_id"]
        token = active_operation.set(operation)
        reserved = False
        limit_token = None
        try:
            operation_stage("received")
            if name == FILES_TOOL and (self.project_reads is None or self.task_operations is None):
                reply = rpc_error(message.get("id"), -32601, "Workspace writes are disabled")
                code = "BRIDGE_REJECTED"
            elif (guarded or supplied or name == FILES_TOOL or (self.checked_dispatch and name in TASK_TOOLS)) and not valid:
                reply = rpc_error(message.get("id"), -32602, "Invalid operation_id")
                code = "INVALID_OPERATION_ID"
            else:
                if supplied:
                    arguments = {key: value for key, value in arguments.items() if key != "operation_id"}
                    message = {**message, "params": {**params, "arguments": arguments}}
                    if (self.task_operations is not None and (guarded or name in TASK_TOOLS or name == FILES_TOOL or bound)
                            and not (self.write_probe and name in DIAGNOSTIC_BLOCKED_TOOLS)
                            and message.get("jsonrpc") == "2.0" and type(message.get("id")) in (int, str)):
                        task_args = arguments
                        if bound:
                            task_args = {"project_id": bound.project, "module": bound.root,
                                         "grant_version": bound.context["grant_version"],
                                         "arguments": arguments}
                        if self.background_tasks and name in TASK_TOOLS:
                            task_args = {key: value for key, value in arguments.items() if key not in {"wait", "timeout"}}
                        if guarded:
                            limit_token = deadline.set(self.admission.ticket(candidate))
                            try:
                                check_fresh()
                            except Expired:
                                # Never create an entry for an unknown ID. Stored outcomes survive expiry and restart.
                                row = self.task_operations.lookup(candidate)
                                if row is None:
                                    raise
                                matches = row[0] == self.task_operations.fingerprint(name, task_args)
                                return self.existing_task_receipt(message["id"], operation,
                                    (matches, json.loads(row[1]) if row[1] is not None else None))
                        operation_stage("reserving_files_operation" if name == FILES_TOOL else "reserving_task_operation")
                        with phase("ledger_ms"):
                            existing = self.task_operations.claim(candidate, name, task_args)
                        if existing is not None:
                            return self.existing_task_receipt(message["id"], operation, existing)
                        reserved = True
                        self.inflight_operations.add(candidate)
                        if guarded:
                            self.admission.consume(candidate)
                            check_fresh()
                        operation_stage("files_operation_reserved" if name == FILES_TOOL else "task_operation_reserved")
                reply = await self._dispatch(message, bound)
                if reply is None:
                    return None
                error = reply.get("error")
                if name == FILES_TOOL and operation["stage"] in {"filesystem_started", "filesystem_finished"}:
                    if operation["stage"] == "filesystem_finished":
                        code = "FILES_WRITTEN"
                    else:
                        code = "FILES_FAILED"
                        if not error:
                            try:
                                if json.loads(reply["result"]["content"][0]["text"]).get("written"):
                                    code = "FILES_PARTIAL"
                            except ValueError:
                                pass
                elif operation["stage"] == "rust_unknown":
                    code = "TASK_ACCEPTANCE_UNKNOWN" if name in rust.SUBMIT else "OPERATION_UNKNOWN"
                elif error and error["code"] == -32000 and "timed out" in error["message"]:
                    code = "COMPANION_TIMEOUT"
                elif error or reply.get("result", {}).get("isError"):
                    code = {
                        "preflight_rejected": "PREFLIGHT_REJECTED",
                        "checking_project_catalog": "PROJECT_CATALOG_FAILED",
                        "filesystem_started": "DOCUMENT_WRITE_FAILED",
                        "forwarding_to_companion": "COMPANION_UNAVAILABLE",
                        "companion_replied": "COMPANION_REJECTED",
                    }.get(operation["stage"], "BRIDGE_REJECTED")
                else:
                    code = {
                        "filesystem_finished": "DOCUMENT_WRITTEN",
                        "probe_finished": "PROBE_OK",
                        "companion_accepted": "TASK_ACCEPTED",
                    }.get(operation["stage"], "TASK_ACCEPTANCE_UNKNOWN" if name in TASK_TOOLS else "OPERATION_COMPLETED")
            operation["code"] = code
            tag_operation_reply(reply, operation)
            if reserved:
                with phase("ledger_ms"):
                    self.task_operations.finish(candidate, reply)
            log.info("MCP operation %s tool=%s stage=%s code=%s response_prepared",
                     operation["operation_id"], name, operation["stage"], code)
            return reply
        except Expired as exc:
            operation_stage("rejected_before_effect")
            operation["code"] = exc.code
            log.info("MCP operation %s code=%s submitted=false", operation["operation_id"], exc.code)
            reply = {"jsonrpc":"2.0","id":message.get("id"),"result":{"isError":True,"content":[{
                "type":"text","text":json.dumps({"submitted":False,"reason":exc.reason})}]}}
            tag_operation_reply(reply, operation)
            if reserved:
                self.task_operations.finish(candidate, reply)
            return reply
        except asyncio.CancelledError:
            operation_stage("handler_cancelled")
            raise
        except Exception:
            log.error("MCP operation %s tool=%s stage=%s code=BRIDGE_INTERNAL_ERROR",
                      operation["operation_id"], name, operation["stage"])
            reply = rpc_error(message.get("id"), -32603, "Internal bridge error; operation outcome may be unknown")
            tag_operation_reply(reply, {**operation, "code": "BRIDGE_INTERNAL_ERROR"})
            return reply
        finally:
            if reserved:
                self.inflight_operations.discard(candidate)
            if limit_token is not None:
                deadline.reset(limit_token)
            active_operation.reset(token)

    async def _dispatch(self, message, bound=None):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return rpc_error(None, -32600, "Invalid JSON-RPC message")
        method = message.get("method")
        request_id = message.get("id")
        if method is None and "id" in message and ("result" in message or "error" in message):
            return None
        if not isinstance(method, str) or not method:
            return rpc_error(None, -32600, "Invalid JSON-RPC method")
        if "id" not in message:
            # Each subprocess generation initializes once. HTTP notifications
            # do not address that shared session or its internally assigned IDs.
            return None
        if type(request_id) not in (int, str):
            return rpc_error(None, -32600, "Invalid JSON-RPC request ID")
        params = message.get("params")
        if "params" in message and not isinstance(params, dict):
            return rpc_error(request_id, -32602, "Expected named parameters")
        if method in {"initialize", "ping", *UPSTREAM_METHODS}:
            log.info("MCP request %s", method)
        else:
            log.info("MCP request used an unsupported JSON-RPC method")
        try:
            if method == "initialize":
                version = (params or {}).get("protocolVersion")
                if not isinstance(version, str):
                    return rpc_error(request_id, -32602, "Missing protocolVersion")
                if version not in HTTP_VERSIONS:
                    log.info("MCP initialize requested an unsupported protocol version")
                info = await self.upstream.ready()
                result = {
                    "protocolVersion": version if version in HTTP_VERSIONS else HTTP_VERSIONS[0],
                    "capabilities": {"tools": {}},
                    "serverInfo": info["serverInfo"],
                }
                if "instructions" in info:
                    result["instructions"] = info["instructions"]
            elif method == "ping":
                result = {}
            elif method in UPSTREAM_METHODS:
                arguments = params or {}
                name = arguments.get("name")
                if method == "tools/call" and isinstance(name, str) and name in rust.ALLOWED:
                    if not self.rust or not bound:
                        return rpc_error(request_id, -32601, "Rust controller unavailable")
                    args = arguments.get("arguments", {})
                    if name in rust.MUTATIONS:
                        args = {**args, "operation_id": active_operation.get()["operation_id"]}
                        if self.admission:
                            target = (("rust-submit", bound.project) if name in rust.SUBMIT
                                      else (name, args["target_operation_id"]))
                            deadline.get().admit(target)
                    operation_stage("forwarding_to_companion")
                    try:
                        reply = await self.rust.call(bound, name, args, admission=self.admission is not None)
                    except (StdioUnavailable, TimeoutError, KeyError, IndexError, TypeError, ValueError,
                            AttributeError, RecursionError):
                        if name not in rust.MUTATIONS:
                            return rpc_error(request_id, -32000, "Rust read unavailable. Keep the original job ID.")
                        # Transport loss is not proof of rejection. Keep the reservation and
                        # return only the identifier for the same Rust job, never a legacy retry.
                        operation_stage("rust_unknown")
                        return {"jsonrpc":"2.0", "id":request_id, "result":{"isError":True,"content":[{
                            "type":"text","text":json.dumps(rust.uncertain(active_operation.get(), "unknown"))}]}}
                    operation_stage("companion_replied")
                    if name in rust.SUBMIT and not gemini_reads.failed(reply):
                        operation_stage("companion_accepted")
                    return {**reply, "jsonrpc": "2.0", "id": request_id}
                if method == "tools/call" and self.write_probe and isinstance(name, str):
                    if name in DIAGNOSTIC_BLOCKED_TOOLS:
                        return rpc_error(request_id, -32602, "Real writes and task submissions are disabled during the diagnostic.")
                    if name == WRITE_PROBE_TOOL and self.project_reads:
                        log.info("MCP tool %s received; returning no-op receipt", name)
                        operation_stage("probe_finished")
                        result = {"content": [{"type": "text", "text": "BRIDGE_WRITE_PROBE_OK"}]}
                        return {"jsonrpc": "2.0", "id": request_id, "result": result}
                if method == "tools/call" and isinstance(name, str) and name in TRACED_TOOLS:
                    log.info("MCP tool %s received", name)
                if self.project_reads and method == "tools/call":
                    if name == REGISTER_PROJECT_TOOL:
                        return rpc_error(request_id, -32602, "Project folders can only be registered on the device.")
                    if isinstance(name, str) and name in PROJECT_TOOLS:
                        log.info("MCP tool %s checking project catalog", name)
                        operation_stage("checking_project_catalog")
                        roots = await self.project_roots()
                        log.info("MCP tool %s executing filesystem operation", name)
                        operation_stage("filesystem_started")
                        check_fresh()
                        with phase("filesystem_ms"):
                            result = await asyncio.to_thread(self.project_reads.call, name, arguments.get("arguments", {}), roots)
                        if not result.get("isError"):
                            operation_stage("filesystem_finished")
                        log.info("MCP tool %s completed with %s", name, "tool error" if result.get("isError") else "success")
                        return {"jsonrpc": "2.0", "id": request_id, "result": result}
                if self.gemini_mode and method == "tools/call" and isinstance(name, str) and name in gemini_reads.OPTIONS:
                    reply = await gemini_reads.query(self.upstream, arguments)
                    return {**reply, "id": request_id}
                if self.task_submission(method, params):
                    reply = await self.submit_task(params)
                else:
                    if method == "tools/call" and isinstance(name, str) and name in TASK_TOOLS:
                        operation_stage("forwarding_to_companion")
                    check_fresh()
                    with phase("upstream_ms"):
                        reply = await self.upstream.request(method, params)
                    if method == "tools/call" and isinstance(name, str) and name in TASK_TOOLS:
                        operation_stage("companion_replied")
                if method == "tools/list":
                    extras = ()
                    if self.rust and not arguments.get("cursor") and "result" in reply:
                        extras = await self.rust.discovery(self.upstream, self.project_reads)
                    self.tool_listing(arguments, reply, extras)
                return {**reply, "id": request_id}
            else:
                return rpc_error(request_id, -32601, f"Method not found: {method}")
        except StdioUnavailable as exc:
            return rpc_error(request_id, -32000, str(exc))
        except TimeoutError:
            return rpc_error(request_id, -32000, "Companion tool response timed out; the tool may still finish")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    async def stream(self, message, scope):
        yield ": connected\n\n"
        task = asyncio.create_task(self.dispatch(message, scope))
        try:
            while not task.done():
                done, _ = await asyncio.wait((task,), timeout=15)
                if not done:
                    yield ": keepalive\n\n"
            result = task.result()
            yield "event: message\ndata: " + json.dumps(result, ensure_ascii=False) + "\n\n"
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    async def mcp(self, request):
        with phase("auth_ms"):
            rejected = self.oauth.require_bearer(request)
        if rejected is not None:
            return rejected
        if self.sessions:
            response = self.sessions.check(request)
            if response is not None:
                return response
        if request.method != "POST":
            return Response(status_code=405, headers={"Allow": "POST, DELETE" if self.sessions else "POST"})
        version = request.headers.get("mcp-protocol-version", DEFAULT_HEADER_VERSION)
        if version not in HTTP_VERSIONS:
            log.warning("MCP request sent an unsupported protocol version header: %r", version[:32])
            return JSONResponse(rpc_error(None, -32000, "Unsupported MCP-Protocol-Version"), 400)
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return Response(status_code=415)
        json_ok = accepts(request, "application/json")
        sse_ok = self.sse and accepts(request, "text/event-stream", explicit=json_ok)
        if not json_ok and not sse_ok:
            return Response(status_code=406)

        with phase("body_parse_ms"):
            message, error = await read_rpc(request, self.admission)
        if error is not None:
            return error
        if isinstance(message, list):
            if version not in {"2024-11-05", "2025-03-26"} or not 0 < len(message) <= 32:
                return JSONResponse(rpc_error(None, -32600, "Unsupported JSON-RPC batch"), 400)
            if not json_ok:
                return Response(status_code=406)
            results = await asyncio.gather(*(self.dispatch(item, {}) for item in message))
            replies = [result for result in results if result is not None]
            return JSONResponse(replies) if replies else Response(status_code=202)
        params = message.get("params") if isinstance(message, dict) else None
        direct_write = self.project_reads and isinstance(params, dict) and (
            params.get("name") in (WRITE_TOOL, FILES_TOOL) or (self.write_probe and params.get("name") == WRITE_PROBE_TOOL)
        )
        if (
            sse_ok
            and isinstance(message, dict)
            and message.get("jsonrpc") == "2.0"
            and type(message.get("id")) in (int, str)
            and isinstance(message.get("method"), str)
            and (not json_ok or (
                message["method"] == "tools/call" and not direct_write and not self.task_submission(message["method"], params)
            ))
        ):
            return StreamingResponse(
                self.stream(message, request.scope), media_type="text/event-stream",
                headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
            )
        result = await self.dispatch(message, request.scope)
        status = 400 if result and result.get("error", {}).get("code") == -32600 else 200
        response = JSONResponse(result, status) if result is not None else Response(status_code=202)
        if (self.sessions and isinstance(message, dict) and message.get("method") == "initialize"
                and result and "result" in result and result["result"]["protocolVersion"] != "2024-11-05"):
            self.sessions.issue(request, response)
        return response

    def app(self):
        @asynccontextmanager
        async def lifespan(app):
            workers = [asyncio.create_task(self.upstream.run())]
            if self.rust:
                workers.append(asyncio.create_task(self.rust.client.run()))
            try:
                yield
            finally:
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)

        app = Starlette(
            lifespan=lifespan,
            routes=[
                Route("/mcp", self.mcp, methods=["POST", "GET", "DELETE"]),
                Route(PROTECTED_METADATA, self.oauth.resource_metadata),
                Route(PROTECTED_METADATA + "/mcp", self.oauth.resource_metadata),
                Route(AUTH_METADATA, self.oauth.authorization_metadata),
                Route("/authorize", self.oauth.authorize, methods=["GET", "POST"]),
                Route("/token", self.oauth.token, methods=["POST"]),
            ],
        )
        browser_app = CORSMiddleware(
            app,
            allow_origins=sorted(self.browser_origins),
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "MCP-Protocol-Version", "MCP-Session-Id", "Last-Event-ID"],
            expose_headers=["WWW-Authenticate", "MCP-Session-Id"],
        )

        async def validate_request(scope, receive, send):
            if scope["type"] == "http":
                path, method = scope["path"], scope["method"]
                if path == "/mcp":
                    outer_send = send

                    async def send_message(message):
                        if message["type"] == "http.response.start":
                            log.info("MCP HTTP %s -> %s", method, message["status"])
                        operation_id = scope.get("bridge_operation_id")
                        try:
                            await outer_send(message)
                        except Exception:
                            if operation_id is not None:
                                log.warning("MCP operation %s stage=asgi_send_failed", operation_id)
                            raise
                        if (operation_id is not None and message["type"] == "http.response.body"
                                and not message.get("more_body", False)):
                            log.info("MCP operation %s stage=asgi_response_completed", operation_id)

                    send = send_message
                headers = Headers(scope=scope)
                if headers.get("host", "").lower() not in self.hosts:
                    await Response("Invalid Host", status_code=403)(scope, receive, send)
                    return
                origin = headers.get("origin")
                if path == "/authorize":
                    # Authorization can start with a cross-site redirect. The
                    # password form requires its browser cookie and pending ticket.
                    same_origin_form = (
                        method == "POST" and origin == "null" and headers.get("sec-fetch-site") == "same-origin"
                    )
                    allowed = method in {"GET", "HEAD"} or origin in self.origins or same_origin_form
                else:
                    allowed = origin in self.browser_origins
                if origin is not None and not allowed:
                    log.warning("Rejected %s Origin %r for %s", method, origin[:200], path)
                    await Response("Invalid Origin", status_code=403)(scope, receive, send)
                    return
                if path == "/authorize":
                    await app(scope, receive, send)
                    return
            await browser_app(scope, receive, send)

        return timed_http(validate_request)


def create_app(env_path, port=8000, public_base_url=None, write_probe=False):
    config = dotenv_values(env_path, encoding="utf-8-sig")

    def required(key):
        value = config.get(key)
        if not value or value == "replace-me":
            raise ValueError(f"Set {key} in {env_path}")
        return value

    def positive_int(key, default):
        value = int(config.get(key, default))
        if value <= 0:
            raise ValueError(f"{key} must be positive")
        return value

    base_url = (public_base_url or required("PUBLIC_BASE_URL")).rstrip("/")
    base = parse_url(base_url)
    if base.path or base.query or "?" in base_url or "#" in base_url:
        raise ValueError("PUBLIC_BASE_URL must be an origin without a path or query")
    redirect_uri = required("OAUTH_REDIRECT_URI")
    redirect = parse_url(redirect_uri)
    if "#" in redirect_uri or {"code", "error", "state"}.intersection(dict(parse_qsl(redirect.query))):
        raise ValueError("OAUTH_REDIRECT_URI must not contain a fragment or OAuth response fields")

    cwd = (env_path.parent / required("MCP_STDIO_CWD")).resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError("MCP_STDIO_CWD must be a directory")
    command = shlex.split(required("MCP_STDIO_COMMAND"), posix=True)
    windows_sandbox = config.get("MCP_COMPANION_WINDOWS_SANDBOX")
    if windows_sandbox and windows_sandbox not in {"mxc", "elevated", "unelevated"}:
        raise ValueError("MCP_COMPANION_WINDOWS_SANDBOX must be mxc, elevated, or unelevated")
    upstream = StdioClient(
        command, cwd,
        positive_int("MCP_START_TIMEOUT_SECONDS", 15),
        positive_int("MCP_CALL_TIMEOUT_SECONDS", 1800),
        env_overrides={"PROMPT_HELPER_WINDOWS_SANDBOX": windows_sandbox} if windows_sandbox else None,
    )
    oauth = OAuth(
        base_url, required("OAUTH_CLIENT_ID"), required("OAUTH_CLIENT_SECRET"), required("APPROVE_PASSWORD"),
        redirect_uri, env_path.parent / config.get("OAUTH_DB_PATH", "oauth.sqlite3"),
        positive_int("OAUTH_ACCESS_TTL_SECONDS", 3600),
        positive_int("OAUTH_REFRESH_TTL_SECONDS", 2592000),
    )
    response_mode = config.get("MCP_HTTP_RESPONSE_MODE", "auto")
    if response_mode not in {"auto", "json"}:
        raise ValueError("MCP_HTTP_RESPONSE_MODE must be auto or json")
    browser_origins = config.get("MCP_ALLOWED_ORIGINS", "").split()
    for origin in browser_origins:
        parsed = parse_url(origin)
        if origin != f"{parsed.scheme}://{parsed.netloc}":
            raise ValueError("MCP_ALLOWED_ORIGINS must contain origins without paths or queries")
    read_roots = config.get("MCP_READ_ROOTS")
    project_reads = ProjectReads(read_roots, (Path(__file__).parent,)) if read_roots else None
    rust_upstream = None
    rust_exe = os.environ.get("COMPANION_RUST_EXE", config.get("COMPANION_RUST_EXE"))
    if rust_exe and not write_probe and config.get("MCP_GEMINI_READS") == "true":
        path = Path(rust_exe)
        if path.is_absolute() and path.is_file() and path.suffix.lower() == ".exe":
            rust_upstream = StdioClient(
                [str(path), "--controller-mcp", "gemini", "--registered"], path.parent,
                positive_int("MCP_START_TIMEOUT_SECONDS", 15),
                positive_int("MCP_CALL_TIMEOUT_SECONDS", 1800))
        else:
            log.warning("Optional Rust controller disabled: expected an absolute path to an existing EXE")
    return Bridge(
        upstream, oauth, sse=response_mode == "auto", port=port,
        browser_origins=browser_origins, project_reads=project_reads, rust_upstream=rust_upstream,
        background_tasks=config.get("MCP_BACKGROUND_TASKS") == "true",
        gemini_mode=config.get("MCP_GEMINI_READS") == "true",
        gemini_dispatch=config.get("MCP_GEMINI_DISPATCH") == "true",
        gemini_sessions=config.get("MCP_GEMINI_SESSIONS") == "true",
        admission=Admission() if config.get("MCP_GEMINI_ADMISSION") == "true" else None,
        write_probe=write_probe,
        task_operations=TaskOperations(env_path.parent / "task-operations.sqlite3", oauth.client_id),
    ).app()


def existing_bridge(port, base_url):
    # Another launch may have bound the port just before starting Uvicorn.
    for attempt in range(4):
        connection = HTTPConnection("127.0.0.1", port, timeout=0.5)
        try:
            connection.request("GET", AUTH_METADATA)
            reply = connection.getresponse()
            if reply.status != 200:
                return False
            metadata = json.loads(reply.read(16384))
            return isinstance(metadata, dict) and all((
                metadata.get("issuer") == base_url,
                metadata.get("authorization_endpoint") == base_url + "/authorize",
                metadata.get("token_endpoint") == base_url + "/token",
            ))
        except (OSError, HTTPException):
            if attempt < 3:
                time.sleep(0.1)
        except ValueError:
            return False
        finally:
            connection.close()
    return False


def serve_bridge(app, port, listener, tunnel_config):
    tunnel = None
    if tunnel_config:
        bundled_cloudflared = Path(__file__).with_name("cloudflared.exe")
        cloudflared = str(bundled_cloudflared) if bundled_cloudflared.is_file() else shutil.which("cloudflared")
        if not cloudflared:
            raise ValueError("Put cloudflared.exe next to bridge.py or make cloudflared available on PATH")
        config_path = tunnel_config.resolve(strict=True)
        tunnel = subprocess.Popen([cloudflared, "tunnel", "--config", str(config_path), "run"])
    try:
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False))
        server.run(sockets=[listener])
    finally:
        if tunnel is not None and tunnel.poll() is None:
            tunnel.terminate()
            tunnel.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(__file__).with_name(".env"))
    parser.add_argument("--port", type=int, help="Override MCP_LISTEN_PORT (default: 8000)")
    parser.add_argument("--public-base-url", help="Override PUBLIC_BASE_URL for this listener")
    parser.add_argument("--tunnel-config", type=Path, help="Start cloudflared with this named-tunnel config")
    parser.add_argument("--write-probe", action="store_true", help="Enable the no-op write diagnostic and temporarily disable real writes and task submissions")
    args = parser.parse_args()
    try:
        env_path = args.env_file.resolve(strict=True)
        config = dotenv_values(env_path, encoding="utf-8-sig")
        port = args.port if args.port is not None else int(config.get("MCP_LISTEN_PORT") or "8000")
        if not 1 <= port <= 65535:
            raise ValueError("MCP_LISTEN_PORT or --port must be between 1 and 65535")
        app = create_app(env_path, port=port, public_base_url=args.public_base_url, write_probe=args.write_probe)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", port))
            listener.listen()
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) not in {10048, 10013}:
                parser.error(f"Could not listen on 127.0.0.1:{port}: {exc}")
            base_url = (args.public_base_url or config["PUBLIC_BASE_URL"]).rstrip("/")
            if existing_bridge(port, base_url):
                print(f"MCP bridge is already running at {base_url}/mcp (local port {port}).")
                return
            parser.error(f"Port {port} is in use or reserved. Check the listener or choose another port.")
        try:
            serve_bridge(app, port, listener, args.tunnel_config)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
