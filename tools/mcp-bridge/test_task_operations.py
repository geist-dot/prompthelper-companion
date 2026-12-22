"""Exercise bridge dispatch against a temporary ledger and a fake Companion."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

from bridge import Bridge, READ_ONLY_COMPANION_TOOLS
from project_reads import ProjectReads, WRITE_TOOL
from task_operations import TaskOperations


START = "codex_start_thread"
CONTINUE = "codex_continue_thread"
OPERATION_ID = "op-" + "a" * 32


class CompanionStub:
    def __init__(self):
        self.calls = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.error = None

    async def request(self, method, params):
        self.calls.append((method, params))
        self.entered.set()
        await self.release.wait()
        if self.error is not None:
            raise self.error
        payload = {"thread": {"thread_id": "mock-thread", "state": "running"}, "turn_id": "mock-turn"}
        return {"jsonrpc": "2.0", "id": 999, "result": {
            "content": [{"type": "text", "text": json.dumps(payload)}],
        }}


class TaskOperationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "operations.sqlite3"
        self.companion = CompanionStub()

    def bridge(self, **options):
        return Bridge(
            self.companion, SimpleNamespace(base_url="http://localhost:8000"),
            background_tasks=options.get("background_tasks", True),
            task_operations=TaskOperations(self.path, options.get("client_id", "test-client")),
            write_probe=options.get("write_probe", False),
        )

    async def call(self, bridge, tool=START, rpc_id=1, **overrides):
        arguments = {"operation_id": OPERATION_ID, "prompt": "mock prompt", **overrides}
        if arguments["operation_id"] is None:
            del arguments["operation_id"]
        return await bridge.dispatch({
            "jsonrpc": "2.0", "id": rpc_id, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        })

    def result(self, reply):
        return json.loads(reply["result"]["content"][0]["text"])

    async def test_new_task_replays_after_restart_with_current_rpc_id(self):
        first = await self.call(self.bridge(), rpc_id="original", wait=True, timeout=30)
        replay = await self.call(self.bridge(), rpc_id=22)
        self.assertEqual(self.result(first)["operation_code"], "TASK_ACCEPTED")
        self.assertEqual(self.result(replay)["thread_id"], "mock-thread")
        self.assertEqual(replay, {**first, "id": 22})
        self.assertEqual(len(self.companion.calls), 1)
        self.assertEqual(self.companion.calls[0][1]["arguments"], {"prompt": "mock prompt", "wait": False})

    async def test_concurrent_continue_returns_pending_and_runs_once(self):
        bridge = self.bridge()
        self.companion.release.clear()
        first = asyncio.create_task(self.call(bridge, CONTINUE, thread_id="mock-thread"))
        await self.companion.entered.wait()
        try:
            pending = await self.call(bridge, CONTINUE, rpc_id=2, thread_id="mock-thread")
            self.assertEqual(self.result(pending)["operation_code"], "TASK_SUBMISSION_PENDING")
            other_instance = await self.call(self.bridge(), CONTINUE, rpc_id=3, thread_id="mock-thread")
            self.assertEqual(self.result(other_instance)["status"], "unknown")
        finally:
            self.companion.release.set()
        accepted = await first
        replay = await self.call(self.bridge(), CONTINUE, rpc_id=4, thread_id="mock-thread")
        self.assertEqual(replay, {**accepted, "id": 4})
        self.assertEqual(len(self.companion.calls), 1)

    async def test_same_id_with_different_parameters_or_tool_is_rejected(self):
        bridge = self.bridge()
        await self.call(bridge)
        for reply in (await self.call(bridge, prompt="different"), await self.call(bridge, CONTINUE)):
            self.assertEqual(reply["error"]["data"]["operation_code"], "OPERATION_ID_CONFLICT")
        self.assertEqual(len(self.companion.calls), 1)

    async def test_cancelled_submission_is_unknown_after_restart(self):
        self.companion.release.clear()
        first = asyncio.create_task(self.call(self.bridge()))
        await self.companion.entered.wait()
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        self.companion.release.set()
        reply = await self.call(self.bridge())
        self.assertEqual(self.result(reply)["operation_code"], "TASK_ACCEPTANCE_UNKNOWN")
        self.assertEqual(len(self.companion.calls), 1)

    async def test_timeout_replays_the_error_without_a_second_call(self):
        self.companion.error = TimeoutError()
        first = await self.call(self.bridge())
        self.companion.error = None
        replay = await self.call(self.bridge(), rpc_id=2)
        self.assertEqual(first["error"]["data"]["operation_code"], "COMPANION_TIMEOUT")
        self.assertEqual(replay, {**first, "id": 2})
        self.assertEqual(len(self.companion.calls), 1)

    async def test_reservation_failure_does_not_forward(self):
        bridge = self.bridge()

        def unavailable(*args):
            raise sqlite3.OperationalError("mock DB unavailable")

        bridge.task_operations.claim = unavailable
        reply = await self.call(bridge)
        self.assertEqual(reply["error"]["data"]["operation_code"], "BRIDGE_INTERNAL_ERROR")
        self.assertFalse(self.companion.calls)

    async def test_receipt_save_failure_prevents_future_redispatch(self):
        bridge = self.bridge()

        def unavailable(*args):
            raise sqlite3.OperationalError("mock disk full")

        bridge.task_operations.finish = unavailable
        first = await self.call(bridge)
        self.assertEqual(first["error"]["data"]["operation_code"], "BRIDGE_INTERNAL_ERROR")
        replay = await self.call(self.bridge())
        self.assertEqual(self.result(replay)["status"], "unknown")
        self.assertEqual(len(self.companion.calls), 1)

    async def test_unforwarded_reservation_stays_unknown_after_restart(self):
        self.bridge().task_operations.claim(OPERATION_ID, START, {"prompt": "mock prompt"})
        reply = await self.call(self.bridge())
        self.assertEqual(self.result(reply)["status"], "unknown")
        self.assertFalse(self.companion.calls)

    async def test_legacy_no_id_and_distinct_clients_keep_working(self):
        bridge = self.bridge()
        await self.call(bridge, operation_id=None)
        await self.call(bridge, operation_id=None)
        await self.call(bridge)
        await self.call(self.bridge(client_id="other-client"))
        self.assertEqual(len(self.companion.calls), 4)

    async def test_nonbackground_route_deduplicates_without_forcing_wait(self):
        await self.call(self.bridge(background_tasks=False), wait=True)
        await self.call(self.bridge(background_tasks=False), wait=True)
        self.assertEqual(len(self.companion.calls), 1)
        self.assertIs(self.companion.calls[0][1]["arguments"]["wait"], True)

    async def test_listing_annotates_only_known_queries_and_preserves_other_hints(self):
        tools = [
            {"name": name, "annotations": {"title": "Existing title"}, "inputSchema": {"type": "object"}}
            for name in sorted(READ_ONLY_COMPANION_TOOLS | {"codex_interrupt_thread", "codex_read_capture"})
        ]
        original = deepcopy(tools)

        async def list_only(method, params):
            self.assertEqual(method, "tools/list")
            return {"jsonrpc": "2.0", "result": {"tools": tools, "nextCursor": "page-2"}}

        self.companion.request = list_only
        reply = await self.bridge(background_tasks=False).dispatch({
            "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"cursor": "page-1"},
        })
        self.assertEqual(reply["result"]["nextCursor"], "page-2")
        for tool, before in zip(reply["result"]["tools"], original):
            expected = {**before["annotations"]}
            if tool["name"] in READ_ONLY_COMPANION_TOOLS:
                expected["readOnlyHint"] = True
                expected["destructiveHint"] = False
            self.assertEqual(tool["annotations"], expected)
        self.assertEqual(tools, original)

    async def test_listed_receipt_guidance_preserves_write_permissions_and_task_arguments(self):
        async def list_only(method, params):
            self.assertEqual(method, "tools/list")
            return {"jsonrpc": "2.0", "result": {"tools": [{
                "name": START,
                "description": "Start a task. Returns thread_id and Codex reply.",
                "inputSchema": {
                    "type": "object", "properties": {"wait": {}, "timeout": {}, "project": {}, "prompt": {}},
                    "required": ["project", "prompt"], "additionalProperties": False,
                },
            }]}}

        self.companion.request = list_only
        bridge = self.bridge()
        bridge.project_reads = SimpleNamespace(tools=lambda: ProjectReads.tools(None))
        reply = await bridge.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in reply["result"]["tools"]}
        start = tools[START]
        writer = tools[WRITE_TOOL]
        self.assertNotIn("annotations", start)
        self.assertFalse(writer["annotations"]["readOnlyHint"])
        self.assertNotIn("destructiveHint", writer["annotations"])
        self.assertFalse(tools["read_project_file"]["annotations"]["destructiveHint"])
        self.assertFalse(tools["list_project_directory"]["annotations"]["destructiveHint"])
        self.assertEqual(set(start["inputSchema"]["properties"]), {"project", "prompt", "operation_id"})
        self.assertEqual(start["inputSchema"]["required"], ["project", "prompt"])
        self.assertFalse(start["inputSchema"]["additionalProperties"])
        self.assertEqual(set(writer["inputSchema"]["required"]), {"project", "task_id", "markdown", "expected_version"})
        self.assertIn("acceptance receipt", start["description"])
        self.assertIn("DOCUMENT_WRITTEN", writer["description"])
        for tool in (start, writer):
            self.assertNotIn("NO_RECEIPT", tool["inputSchema"]["properties"]["operation_id"]["description"])
