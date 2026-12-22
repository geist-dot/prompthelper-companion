"""Request timings. Do not record arguments, payloads, HTTP headers or client RPC IDs."""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import logging
import re
from time import perf_counter
from uuid import uuid4

log = logging.getLogger("mcp_timing")
http = ContextVar("http_measurement", default=None)
call = ContextVar("rpc_measurement", default=None)


def ms(start):
    return round((perf_counter() - start) * 1000, 2)


@contextmanager
def phase(key):
    metrics = call.get() or http.get()
    if metrics is None:
        yield
        return
    start = perf_counter()
    try:
        yield
    finally:
        metrics[key] = round(metrics.get(key, 0) + ms(start), 2)


def record(kind, fields):
    log.info("MCP %s %s", kind, " ".join(f"{k}={v}" for k, v in fields.items()))


def timed_rpc(dispatch):
    @wraps(dispatch)
    async def wrapper(self, message, scope=None):
        req = http.get()
        if req is None:
            return await dispatch(self, message, scope)
        start = perf_counter()
        obj = message if isinstance(message, dict) else {}
        method = obj.get("method")
        params = obj.get("params")
        name = params.get("name") if method == "tools/call" and isinstance(params, dict) else method
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_./-]{1,80}", name):
            name = "unknown"
        fields = dict(trace=req["trace"], rpc=uuid4().hex[:12], tool=name, offset_ms=ms(req["_start"]))
        if method == "tools/call":
            record("rpc_start", fields)
        token = call.set(fields)
        fields["outcome"] = "exception"
        try:
            reply = await dispatch(self, message, scope)
            if reply is None:
                fields["outcome"] = "notification"
            else:
                result = reply.get("result")
                result = result if isinstance(result, dict) else {}
                error = reply.get("error") or {}
                fields["outcome"] = "rpc_error" if error else "tool_error" if result.get("isError") else "ok"
                if error and type(error.get("code")) is int:
                    fields["error"] = error["code"]
                if isinstance(scope, dict) and scope.get("bridge_operation_id"):
                    fields["operation_id"] = scope["bridge_operation_id"]
            return reply
        except asyncio.CancelledError:
            fields["outcome"] = "cancelled"
            raise
        finally:
            call.reset(token)
            fields["rpc_ms"] = ms(start)
            record("rpc_end", fields)
    return wrapper


def timed_http(app):
    async def wrapper(scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/mcp":
            return await app(scope, receive, send)
        start = perf_counter()
        fields = dict(trace=uuid4().hex, _start=start, status=0, mode="other",
                      request_bytes=0, response_bytes=0, complete=False)
        token = http.set(fields)
        record("http_start", {"trace": fields["trace"]})

        async def read():
            msg = await receive()
            if msg["type"] == "http.disconnect":
                fields["disconnect_ms"] = ms(start)
            fields["request_bytes"] += len(msg.get("body", b""))
            return msg

        async def write(msg):
            if msg["type"] == "http.response.start":
                fields["status"] = msg["status"]
                content_type = dict(msg.get("headers", ())).get(b"content-type", b"")
                if content_type.startswith(b"text/event-stream"):
                    fields["mode"] = "sse"
                elif content_type.startswith(b"application/json"):
                    fields["mode"] = "json"
                fields["headers_ms"] = ms(start)
            try:
                with phase("send_ms"):
                    await send(msg)
            except Exception:
                fields["send_failed"] = True
                raise
            if msg["type"] == "http.response.body":
                fields["response_bytes"] += len(msg.get("body", b""))
                if not msg.get("more_body", False):
                    fields["complete"] = True
                    fields["body_end_ms"] = ms(start)
        try:
            return await app(scope, read, write)
        except asyncio.CancelledError:
            fields["cancelled"] = True
            raise
        except Exception:
            fields["exception"] = True
            raise
        finally:
            http.reset(token)
            fields.pop("_start")
            fields["total_ms"] = ms(start)
            record("http_end", fields)
    return wrapper
