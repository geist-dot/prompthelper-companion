"""Gemini-only request admission. The server clock owns both deadlines."""
import asyncio
from collections import OrderedDict
from contextvars import ContextVar
import json
import secrets
from time import perf_counter as monotonic

from mcp_timing import http
from starlette.requests import ClientDisconnect


class Expired(Exception):
    code = "OPERATION_EXPIRED"
    reason = "Expired or not issued by this bridge. Do not retry automatically."


class Superseded(Expired):
    code = "OPERATION_SUPERSEDED"
    reason = "A newer submission for this target already passed preflight. Do not retry."


# Inherited by asyncio tasks and to_thread. No deadline for ordinary reads.
deadline = ContextVar("operation_deadline", default=None)


def check_fresh():
    ticket = deadline.get()
    if ticket is not None:
        if monotonic() >= ticket.expires:
            raise Expired
        if ticket.target and ticket.latest.get(ticket.target, ticket).sequence > ticket.sequence:
            raise Superseded


class Ticket:
    def __init__(self, sequence, expires, latest):
        self.sequence = sequence
        self.expires = expires
        self.latest = latest
        self.target = None

    def admit(self, target):
        # Only a verified submission advances its own target. Never cancel an accepted task.
        self.target = target
        check_fresh()
        self.latest[target] = self


class Admission:
    def __init__(self, body_seconds=20, operation_seconds=120):
        self.body_seconds = body_seconds
        self.operation_seconds = operation_seconds
        self.issued = OrderedDict()
        self.sequence = 0
        self.latest = {}

    def issue(self):
        now = monotonic()
        while self.issued and (len(self.issued) >= 4096 or next(iter(self.issued.values())).expires <= now):
            self.issued.popitem(last=False)
        op = "op-" + secrets.token_hex(16)
        for target, ticket in list(self.latest.items()):
            if ticket.expires <= now:
                del self.latest[target]
        self.sequence += 1
        self.issued[op] = Ticket(self.sequence, now + self.operation_seconds, self.latest)
        return op

    def ticket(self, op):
        return self.issued.get(op, Ticket(0, 0, self.latest))

    def consume(self, op):
        self.issued.pop(op, None)

    def offer(self, reply):
        # Keep the native full-mode and error payloads intact.
        try:
            result = reply["result"]
            if result.get("isError"):
                return reply
            block = result["content"][0]
            data = json.loads(block["text"])
            if not isinstance(data, dict):
                return reply
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, RecursionError):
            return reply
        data["next_operation_id"] = self.issue()
        data["valid_for_seconds"] = self.operation_seconds
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return {**reply, "result": {**result, "content": [{**block, "text": text}, *result["content"][1:]]}}

    def schema(self, tool, protected):
        name = tool["name"]
        if name == "codex_companion_status":
            return {**tool, "description": tool["description"] + " Returns a fresh next_operation_id for one mutation."}
        if not protected:
            return tool
        spec = tool["inputSchema"]
        properties = dict(spec.get("properties", {}))
        properties["operation_id"] = {
            "type":"string", "pattern":"^op-[0-9a-f]{32}$",
            "description": f"Copy an unused next_operation_id from a recent bridge read or codex_companion_status. Valid {self.operation_seconds}s from issue. Do not invent IDs. Never change ID to retry a timeout.",
        }
        required = list(dict.fromkeys([*spec.get("required", []), "operation_id"]))
        description = tool.get("description", "").replace(
            "For a known target, call directly without a separate status, project or thread-list call.",
            "Use a fresh bridge-issued ID from a preceding read, otherwise obtain one from codex_companion_status.")
        return {**tool, "description": description,
                "inputSchema": {**spec, "properties": properties, "required": required}}


async def receive_body(request, limit, seconds):
    """One absolute budget across all chunks, including an empty final frame."""
    fields = http.get()
    start = fields["_start"] if fields else monotonic()
    end = start + seconds if seconds else None
    previous = start
    body = bytearray()
    count = 0
    max_gap = 0
    try:
        async with asyncio.timeout(max(0, end - monotonic()) if end else None):
            async for chunk in request.stream():
                now = monotonic()
                if end is not None and now >= end:
                    raise TimeoutError
                if not chunk:
                    continue
                gap = round((now-previous)*1000, 2)
                count += 1
                if count > 1:
                    max_gap = max(max_gap, gap)
                if fields is not None:
                    if count == 1:
                        fields["first_body_ms"] = gap
                    if count <= 8:
                        fields[f"chunk{count}"] = f"{len(chunk)}B@{round((now-start)*1000,2)}ms"
                previous = now
                if len(body) + len(chunk) > limit:
                    return None
                body.extend(chunk)
        return body
    except (TimeoutError, ClientDisconnect) as exc:
        if fields is not None:
            fields["receive_error"] = "BODY_TIMEOUT" if isinstance(exc, TimeoutError) else "CLIENT_DISCONNECT"
        raise
    finally:
        if fields is not None:
            now = monotonic()
            fields.update(chunks=count, max_gap_ms=max_gap, receive_ms=round((now-start)*1000,2),
                          tail_wait_ms=round((now-previous)*1000,2))
