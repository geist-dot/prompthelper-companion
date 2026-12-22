"""Rust adapter checks, using isolated fake endpoints and a temporary ledger."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

from admission import Admission
from bridge import Bridge, create_app
from project_reads import windows_path
from rust_companion import CONTEXT, JOB, ALLOWED, CHANNEL
from stdio_mcp import StdioClient, StdioUnavailable
from task_operations import TaskOperations

DELEGATE, CANCEL = "companion_delegate", "companion_cancel"
ENGINEER, ACCEPT, REVIEW = "companion_engineer", "companion_accept", "companion_review"


def reply(data):
    return {"jsonrpc":"2.0", "result":{"content":[{"type":"text","text":json.dumps(data)}]}}


def payload(response):
    return json.loads(response["result"]["content"][0]["text"])


def tool(name, required=(), optional=()):
    return {"name": name, "description": name,
            "inputSchema": {"type": "object", "required": list(required),
                            "properties": {k: {"type": "string"} for k in (*required, *optional)}}}


def call(name, **args):
    return {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": name, "arguments": args}}


class Primary:
    def __init__(self):
        self.status = dict(ok=True, paused=False, dsh_fallback_active=False)
        self.projects = [dict(id="demo",path="D:/Project")]
        self.requests = []

    async def request(self, method, params):
        if method == "tools/list":
            return {"result":{"tools":[tool("codex_companion_status")]}}
        self.requests.append(params["name"])
        if params["name"] == "codex_companion_status":
            return reply(self.status)
        if params["name"] == "codex_list_projects":
            return reply({"projects": self.projects})
        raise AssertionError("Unexpected call to original companion")


class Rust:
    def __init__(self):
        self.ctx = dict(root_controller="gemini", caller="gemini", role="controller",
                        policy="hosts-v1", grant_version="a"*64,
                        independent_review=True, workmode="auto", advisor=True,
                        module=r"\\?\D:\project", executor="codex", write=False, dsh=False, account="private")
        self.info = {"serverInfo": {"name":"companion-next-controller"}}
        self.actions = []
        self.tools = [tool(CONTEXT), tool(DELEGATE, ("operation_id","task"), ("previous_id","write")),
                      tool(JOB, ("operation_id",)), tool(CANCEL, ("operation_id",)),
                      tool("companion_accept", ("operation_id", "digest", "evidence")),
                      tool("companion_review", ("operation_id", "criteria")),
                      tool(ENGINEER, ("operation_id", "task"), ("route",)), tool("private_setup")]
        self.tools[-2]["inputSchema"]["properties"]["route"]["enum"] = ["consult","guided","implement"]

    async def ready(self):
        if not self.info:
            raise StdioUnavailable("disconnected")
        return self.info

    async def request(self, method, params, *, expected_info):
        assert expected_info is self.info
        if method == "tools/list":
            return {"result": {"tools": self.tools}}
        if params["name"] == CONTEXT:
            return reply(self.ctx)
        self.actions.append(params)
        return reply(dict(operation_id=params["arguments"]["operation_id"], state="accepted",
                          scope="private",grant_version=self.ctx["grant_version"]))


class RustBridgeTests(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = TaskOperations(Path(tmp.name)/"ops.sqlite3", "test-client")
        self.primary = Primary()
        self.rust = Rust()
        self.bridge = self.build()

    def build(self, **options):
        defaults = dict(task_operations=self.ledger, rust_upstream=self.rust, gemini_mode=True)
        return Bridge(self.primary, SimpleNamespace(base_url="http://localhost:8000"), **(defaults | options))

    async def listing(self):
        listed = await self.bridge.dispatch({"jsonrpc":"2.0","id":1,"method":"tools/list"})
        return {tool["name"]: tool for tool in listed["result"]["tools"]}

    def test_configuration_is_opt_in_and_keeps_primary_command(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ), patch.object(Bridge, "app", lambda b: b):
            os.environ.pop("COMPANION_RUST_EXE", None)
            config = Path(folder) / "synthetic.cfg"
            exe = Path(folder) / "opt in.exe"
            exe.touch()  # Inspect the command without spawning either child.
            config.write_text(
                "PUBLIC_BASE_URL=http://localhost:8000\nMCP_STDIO_CWD=.\n"
                "MCP_STDIO_COMMAND=python -u legacy.py\nOAUTH_CLIENT_ID=test\n"
                "OAUTH_CLIENT_SECRET=synthetic\nAPPROVE_PASSWORD=synthetic\n"
                "OAUTH_REDIRECT_URI=https://example.com/return\n",
                encoding="utf-8")
            self.assertIsNone(create_app(config).rust)
            os.environ["COMPANION_RUST_EXE"] = str(exe)
            self.assertIsNone(create_app(config).rust)
            with config.open("a", encoding="utf-8") as f:
                f.write("MCP_GEMINI_READS=true\n")
            self.assertIsNone(create_app(config, write_probe=True).rust)
            expected = [str(exe), "--controller-mcp", "gemini", "--registered"]
            self.assertEqual(create_app(config).rust.client.command, expected)
            del os.environ["COMPANION_RUST_EXE"]
            self.assertIsNone(create_app(config).rust)
            with config.open("a", encoding="utf-8") as f:
                f.write(f"COMPANION_RUST_EXE={exe.as_posix()}\n")
            app = create_app(config)
            self.assertEqual(app.rust.client.command, expected)
            self.assertEqual(app.upstream.command, ["python", "-u", "legacy.py"])
            os.environ["COMPANION_RUST_EXE"] = "relative.exe"
            with self.assertLogs("bridge", level="WARNING"):
                self.assertIsNone(create_app(config).rust)

    async def test_discovery_and_redacted_context(self):
        tools = await self.listing()
        self.assertEqual(set(tools), {CONTEXT, JOB, DELEGATE, REVIEW, CANCEL, "codex_companion_status"})
        self.assertNotIn("write", tools[DELEGATE]["inputSchema"]["properties"])
        self.assertIn("target_operation_id", tools[CANCEL]["inputSchema"]["required"])
        self.assertNotIn("target_operation_id", tools[DELEGATE]["inputSchema"]["required"])
        ctx = payload(await self.bridge.dispatch(call(CONTEXT)))
        self.assertNotIn("account", ctx)
        self.assertNotIn("grant_version",ctx)
        self.assertEqual(ctx["project_id"], "demo")
        self.assertEqual(ctx["channel"], CHANNEL)
        self.assertFalse(ctx["admission"])
        self.assertRegex(ctx["next_operation_id"], r"^op-[0-9a-f]{32}$")
        self.assertFalse(ctx["write"])

    def test_skill_contract(self):
        path = Path(__file__).parent / "skills/codex-companion-web-substitute/SKILL.md"
        skill = path.read_text(encoding="utf8")
        for name in ALLOWED:
            self.assertIn(f"`{name}`", skill)
        for token in (CHANNEL, "next_operation_id", "target_operation_id", "previous_id",
                      "outcome_unknown", "TASK_ACCEPTANCE_UNKNOWN", "codex_start_thread"):
            self.assertIn(token, skill)
        self.assertNotIn("companion_run_module", skill)

    async def test_context_without_mandatory_admission_supplies_new_ticket(self):
        ctx = payload(await self.bridge.dispatch(call(CONTEXT)))
        first = ctx["next_operation_id"]
        self.assertEqual(payload(await self.bridge.dispatch(call(DELEGATE, operation_id=first, task="read")))
                         ["operation_code"], "TASK_ACCEPTED")
        result = payload(await self.bridge.dispatch(call(JOB, operation_id=first)))
        self.assertNotEqual(result["next_operation_id"], first)
        self.assertIn("error", await self.bridge.dispatch(call(CANCEL, operation_id=first,
                                                              target_operation_id=first)))
        self.assertEqual(len(self.rust.actions), 2)

    async def test_capabilities_intersect_current_grants_and_routes(self):
        op = "op-" + uuid4().hex
        self.rust.ctx.update(write=True, dsh=True, workmode="on")
        catalog = await self.listing()
        self.assertEqual(set(catalog), ALLOWED | {"codex_companion_status"})
        self.assertIn("write", catalog[DELEGATE]["inputSchema"]["properties"])
        self.rust.ctx.update(dsh=False)
        only = (await self.listing())[ENGINEER]["inputSchema"]
        self.assertEqual(only["properties"]["route"]["enum"], ["consult"])
        self.assertIn("route", only["required"])
        for extra in ({}, {"route":"implement"}, {"route":"guided"}, {"route":"other"}):
            self.assertIn("error", await self.bridge.dispatch(call(ENGINEER,operation_id=op,task="run",**extra)))
        self.rust.ctx.update(workmode="off", independent_review=False)
        self.assertNotIn(ENGINEER, await self.listing())
        self.assertNotIn(REVIEW, await self.listing())
        self.assertIn("error", await self.bridge.dispatch(call(REVIEW,operation_id=op,criteria="check")))
        self.assertFalse(self.rust.actions)

    async def test_incompatible_channel_or_incomplete_catalog_preserves_legacy(self):
        self.rust.ctx.update(policy="hosts-future")
        self.assertEqual(set(await self.listing()), {"codex_companion_status"})
        self.assertIn("error",await self.bridge.dispatch(call(CONTEXT)))
        self.rust.ctx.update(policy="hosts-v1")
        self.rust.tools = [t for t in self.rust.tools if t["name"] != JOB]
        self.assertEqual(set(await self.listing()), {CONTEXT, "codex_companion_status"})
        self.assertIn("error",await self.bridge.dispatch(call(DELEGATE,operation_id="op-"+uuid4().hex,task="read")))
        self.assertTrue(payload(await self.bridge.dispatch(call("codex_companion_status")))["ok"])
        self.assertFalse(self.rust.actions)

    async def test_unknown_receipt_stays_on_same_rust_operation(self):
        original = self.rust.request
        async def lose(method, params, **kwargs):
            result = await original(method,params,**kwargs)
            if params.get("name") == DELEGATE:
                raise TimeoutError
            if params.get("name") == CANCEL:
                return reply(dict(state="accepted", operation_id="mismatch"))
            return result
        self.rust.request = lose
        op = "op-"+uuid4().hex
        for msg, code in [(call(DELEGATE, operation_id=op, task="read"), "TASK_ACCEPTANCE_UNKNOWN"),
                          (call(CANCEL, operation_id="op-"+uuid4().hex, target_operation_id=op),
                           "OPERATION_UNKNOWN")]:
            receipt = await self.bridge.dispatch(msg)
            self.assertTrue(receipt["result"]["isError"])
            self.assertEqual(payload(receipt)["target_operation_id"], op)
            self.assertIn(JOB, payload(receipt)["next"])
            self.assertEqual(payload(receipt)["operation_code"], code)
            self.assertEqual(receipt, await self.bridge.dispatch(msg))
        self.assertEqual(len(self.rust.actions),2)
        collision = await self.bridge.dispatch(call("codex_start_thread", operation_id=op, project="demo",
                                                    prompt="read"))
        self.assertEqual(collision["error"]["data"]["operation_code"], "OPERATION_ID_CONFLICT")
        job = payload(await self.bridge.dispatch(call(JOB, operation_id=op)))
        self.assertEqual(job["operation_id"],op)
        self.assertNotIn("codex_start_thread",self.primary.requests)

    async def test_unlisted_options_cannot_cross_into_rust(self):
        injected = self.rust.tools[1]["inputSchema"]["properties"]
        injected["alignment"] = {"type":"object"}
        self.assertNotIn("alignment",(await self.listing())[DELEGATE]["inputSchema"]["properties"])
        msg = call(DELEGATE,operation_id="op-"+uuid4().hex,task="read",alignment={})
        self.assertIn("error",await self.bridge.dispatch(msg))
        self.assertFalse(self.rust.actions)

    async def test_offline_and_write_probe_keep_legacy(self):
        for options in (dict(write_probe=True), dict(gemini_mode=False), dict(rust_upstream=None), {}):
            self.bridge = self.build(**options)
            if not options:
                self.rust.info = None
            self.assertEqual(set(await self.listing()), {"codex_companion_status"})
            self.assertIn("error", await self.bridge.dispatch(call(CONTEXT)))
            self.assertIn("error", await self.bridge.dispatch(call(DELEGATE, operation_id="op-"+uuid4().hex, task="test")))
            self.assertTrue(payload(await self.bridge.dispatch(call("codex_companion_status")))["ok"])
        self.assertFalse(self.rust.actions)

    async def test_guarded_calls_and_replays(self):
        self.bridge = self.build(admission=Admission(), gemini_dispatch=True, background_tasks=True)
        op = payload(await self.bridge.dispatch(call(CONTEXT)))["next_operation_id"]
        m = call(DELEGATE, operation_id=op, task="inspect")
        receipt = await self.bridge.dispatch(m)
        self.assertEqual(payload(receipt)["operation_code"],"TASK_ACCEPTED")
        self.assertNotIn("scope",payload(receipt))
        self.assertNotIn("grant_version",payload(receipt))
        self.assertEqual(self.rust.actions[0]["arguments"], {"operation_id":op, "task":"inspect"})
        self.assertEqual(receipt, await self.bridge.dispatch(m))
        self.assertIn("error", await self.bridge.dispatch(call(DELEGATE,operation_id=op,task="different")))
        read = payload(await self.bridge.dispatch(call(JOB, operation_id=op)))
        ticket = read["next_operation_id"]
        self.assertEqual(read["operation_id"], op)
        change = call(CANCEL, operation_id=ticket, target_operation_id=op)
        receipt = await self.bridge.dispatch(change)
        self.assertEqual(receipt, await self.bridge.dispatch(change))
        self.assertEqual(payload(receipt)["target_operation_id"], op)
        self.assertEqual(payload(receipt)["operation_id"], ticket)
        self.assertEqual(self.rust.actions[-1], {"name":CANCEL,"arguments":{"operation_id":op}})
        self.assertEqual(len(self.rust.actions),3)
        bad = await self.bridge.dispatch(call(DELEGATE,operation_id="op-"+uuid4().hex,task="try"))
        self.assertEqual(payload(bad)["operation_code"],"OPERATION_EXPIRED")
        self.assertEqual(len(self.rust.actions),3)

    async def test_validate_before_reads_and_replay(self):
        op = "op-"+uuid4().hex
        m = call(DELEGATE, operation_id=op, task="inspect")
        receipt = await self.bridge.dispatch(m)
        self.assertEqual(payload(receipt)["operation_id"],op)
        for field in ("paused", "dsh_fallback_active"):
            self.primary.status[field] = True
            for req in (m, call(CONTEXT), call(JOB, operation_id=op)):
                self.assertIn("error", await self.bridge.dispatch(req))
            self.primary.status[field] = False
        self.primary.projects = []
        self.assertIn("error", await self.bridge.dispatch(m))
        self.primary.projects = [dict(id="other",path="d:/new")]
        self.rust.ctx["module"] = "D:/new"
        changed = await self.bridge.dispatch(m)
        self.assertEqual(changed["error"]["data"]["operation_code"], "OPERATION_ID_CONFLICT")
        self.assertEqual(len(self.rust.actions),1)

    async def test_reauthorization_same_path_hides_old_receipts(self):
        msg = call(DELEGATE,operation_id="op-"+uuid4().hex,task="inspect")
        self.assertIn("result",await self.bridge.dispatch(msg))
        self.rust.ctx["grant_version"] = "b"*64
        self.assertEqual((await self.bridge.dispatch(msg))["error"]["data"]["operation_code"],
                         "OPERATION_ID_CONFLICT")
        del self.rust.ctx["grant_version"]
        self.assertIn("error", await self.bridge.dispatch(call(CONTEXT)))
        self.assertEqual(len(self.rust.actions),1)

    async def test_canonical_project_intersection_and_issuer(self):
        self.bridge = self.build(project_reads=SimpleNamespace(approved_roots=[windows_path("D:/Project")]))
        self.assertIn("result", await self.bridge.dispatch(call(CONTEXT)))
        for path in (r"D:\Project\other", r"\\?\UNC\server\share", r"D:\project\..\project",
                     r"\\.\D:\Project", "D:/elsewhere", None):
            self.rust.ctx["module"] = path
            self.assertIn("error", await self.bridge.dispatch(call(CONTEXT)))
        self.rust.ctx["module"] = "D:/project"
        self.rust.ctx["root_controller"] = "codex"
        self.assertIn("error", await self.bridge.dispatch(call(CONTEXT)))
        self.rust.ctx["root_controller"] = "gemini"
        self.primary.projects.append(dict(id="more",path="D:/other",roots=["d:/PROJECT"]))
        self.assertIn("error", await self.bridge.dispatch(call(CONTEXT)))
        self.primary.projects = [dict(id="more",path="D:/other",roots=["D:/project"])]
        self.assertIn("result", await self.bridge.dispatch(call(CONTEXT)))
        self.bridge.project_reads.approved_roots = []
        self.assertIn("error", await self.bridge.dispatch(call(CONTEXT)))

    async def test_bad_args_and_disabled_tool(self):
        op = "op-"+uuid4().hex
        for msg in (call(DELEGATE,task="x"), call(DELEGATE,operation_id=op,task="x",root="other"),
                    call(DELEGATE,task="x",operation_id=op,previous_id="arbitrary"), call(CANCEL,operation_id=op),
                    call(JOB,operation_id="bad"), call(CONTEXT,setup=True),
                    call(DELEGATE,task="x",operation_id=op,write=True)):
            self.assertIn("error",await self.bridge.dispatch(msg))
        self.rust.tools = [tool(CONTEXT)]
        self.assertIn("error",await self.bridge.dispatch(call(DELEGATE,operation_id=op,task="x")))
        self.assertFalse(self.rust.actions)

    async def test_stdio_reconnect_requires_new_preflight(self):
        client = StdioClient([], ".", 1, 1)
        client.info = dict(version=1)
        client.initialized.set()
        with self.assertRaisesRegex(StdioUnavailable,"reconnected"):
            await client.request("tools/call", {}, expected_info=dict(client.info))
