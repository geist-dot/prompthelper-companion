"""A single supervised MCP stdio client, preserving JSON-RPC payload fields."""

import asyncio
from contextlib import suppress
import json
import logging
import os

from admission import check_fresh
from mcp_timing import call, phase

log = logging.getLogger(__name__)
STDIO_LINE_LIMIT = 32 * 1024 * 1024
STDIO_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


class StdioUnavailable(Exception):
    pass


class StdioClient:
    def __init__(self, command, cwd, start_timeout, call_timeout, env_overrides=None):
        self.command = command
        self.cwd = cwd
        self.start_timeout = start_timeout
        self.call_timeout = call_timeout
        self.env_overrides = env_overrides or {}
        self.initialized = asyncio.Event()
        self.process = None
        self.info = None
        self.pending = {}
        self.next_id = 0

    async def run(self):
        env = os.environ.copy()
        for name in ("APPROVE_PASSWORD", "OAUTH_CLIENT_SECRET"):
            env.pop(name, None)
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(self.env_overrides)
        while True:
            try:
                self.process = await asyncio.create_subprocess_exec(
                    *self.command,
                    cwd=self.cwd,
                    env=env,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    limit=STDIO_LINE_LIMIT,
                )
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(self._read_responses())
                    async with asyncio.timeout(self.start_timeout):
                        reply = await self._request(
                            "initialize",
                            {
                                "protocolVersion": "2025-11-25",
                                "capabilities": {},
                                "clientInfo": {"name": "companion-mcp-bridge", "version": "1.0.0"},
                            },
                        )
                        info = reply.get("result")
                        if (
                            not isinstance(info, dict)
                            or info.get("protocolVersion") not in STDIO_VERSIONS
                            or not isinstance(info.get("serverInfo"), dict)
                            or not isinstance(info.get("capabilities"), dict)
                            or not isinstance(info["capabilities"].get("tools"), dict)
                        ):
                            raise StdioUnavailable("Child did not negotiate MCP tools")
                        await self._send({"method": "notifications/initialized"})
                    self.info = info
                    self.initialized.set()
                    log.info("Companion MCP ready (stdio %s)", info["protocolVersion"])
            except Exception as exc:
                for cause in exc.exceptions if isinstance(exc, ExceptionGroup) else [exc]:
                    log.warning("Restarting Companion MCP: %s", cause)
            finally:
                self.initialized.clear()
                self.info = None
                process, self.process = self.process, None
                for future in self.pending.values():
                    if not future.done():
                        future.set_exception(StdioUnavailable("Companion MCP disconnected"))
                self.pending.clear()
                if process and process.returncode is None:
                    with suppress(ProcessLookupError):
                        process.terminate()
                    try:
                        await asyncio.wait_for(process.wait(), 3)
                    except TimeoutError:
                        with suppress(ProcessLookupError):
                            process.kill()
                        await process.wait()
            await asyncio.sleep(1)

    async def _read_responses(self):
        while line := await self.process.stdout.readline():
            if not line.strip():
                continue
            message = json.loads(line)
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise StdioUnavailable("Invalid JSON-RPC from Companion MCP")
            if "method" in message:
                if "id" in message:
                    await self._send({
                        "id": message["id"],
                        "error": {"code": -32601, "message": "Bridge did not negotiate this capability"},
                    })
                continue
            future = self.pending.pop(message.get("id"), None)
            if future and not future.done():
                future.set_result(message)
        raise StdioUnavailable("Companion MCP closed stdout")

    async def _send(self, message):
        if self.process is None or self.process.returncode is not None:
            raise StdioUnavailable("Companion MCP disconnected")
        data = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode("utf-8") + b"\n"
        try:
            check_fresh()
            self.process.stdin.write(data)
            await self.process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise StdioUnavailable("Companion MCP disconnected") from exc

    async def _request(self, method, params):
        self.next_id += 1
        request_id = self.next_id
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            message = {"id": request_id, "method": method}
            if params is not None:
                message["params"] = params
            metrics = call.get()
            if metrics is not None:
                metrics["ahead"] = len(self.pending) - 1
            with phase("stdin_ms"):
                await self._send(message)
            with phase("reply_wait_ms"):
                return await future
        finally:
            self.pending.pop(request_id, None)
            # A connection failure can settle this before _send returns.
            if future.done() and not future.cancelled():
                future.exception()

    async def ready(self):
        try:
            async with asyncio.timeout(self.start_timeout):
                await self.initialized.wait()
        except TimeoutError as exc:
            raise StdioUnavailable("Companion MCP is restarting or unavailable") from exc
        if self.info is None:
            raise StdioUnavailable("Companion MCP disconnected")
        return self.info

    async def request(self, method, params, *, expected_info=None):
        with phase("ready_ms"):
            info = await self.ready()
            # The supervisor can reconnect between a policy check and transmission.
            if expected_info is not None and info is not expected_info:
                raise StdioUnavailable("Companion MCP reconnected; repeat preflight")
        async with asyncio.timeout(self.call_timeout):
            return await self._request(method, params)
