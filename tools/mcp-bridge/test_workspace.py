"""Temporary Windows files, simulated MCP catalog, no real Companion or tasks."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from bridge import Bridge
from project_reads import FILES_TOOL, WRITE_TOOL, ProjectReads
from task_operations import TaskOperations


def file(path="notes/a.md", content="hello", version="new"):
    return {"path": path, "content": content, "expected_version": version}


def payload(reply):
    return json.loads(reply["result"]["content"][0]["text"])


def code(reply):
    if "error" in reply:
        return reply["error"]["data"]["operation_code"]
    return reply["result"]["_meta"]["bridgeOperation"]["operation_code"]


@skipUnless(os.name == "nt", "Direct project_reads handle pinning requires Windows")
class WorkspaceTests(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "project"
        self.root.mkdir()
        self.ws = self.root / "gemini-workspace"
        self.catalog = [str(self.root), str(self.base)]
        self.bridge = self.restart()

    async def request(self, method, params):
        self.assertEqual((method, params["name"]), ("tools/call", "codex_list_projects"))
        data = {"projects": [{"path": p} for p in self.catalog]}
        return {"result": {"content": [{"type": "text", "text": json.dumps(data)}]}}

    def restart(self):
        return Bridge(self, SimpleNamespace(base_url="http://localhost:8000"),
                      project_reads=ProjectReads(json.dumps([str(self.root)]), [self.ws / "protected"]),
                      task_operations=TaskOperations(self.base / "test.sqlite3", "mock"), background_tasks=True)

    async def call(self, files, op=None, rpc=1, project=None, **extra):
        args = {"project": str(project or self.root), "files": files, **extra}
        if op != "omit":
            args["operation_id"] = op or "op-" + uuid4().hex
        return await self.bridge.dispatch({"jsonrpc": "2.0", "id": rpc, "method": "tools/call",
                                           "params": {"name": FILES_TOOL, "arguments": args}})

    async def test_catalog_and_allowlist(self):
        for p in (self.base, self.root / "sub"):
            self.assertEqual(code(await self.call([file()], project=p)), "FILES_FAILED")
        self.catalog.clear()
        self.assertEqual(code(await self.call([file()])), "FILES_FAILED")
        self.assertFalse(self.ws.exists())

    async def test_bad_paths_and_formats_have_no_side_effect(self):
        for path in ("../escape.md", "/root.md", "C:/root.md", "C:relative.md", r"\\host\share\a.md",
                     "dir/../../a.md", "dir/./a.md", "a.md:evil.md", "nul.md", "con.txt",
                     "a./b.md", "a /b.md", ".git/config.json", "a.exe", "a.ps1", "a.cmd",
                     "protected/test.md", "bad~1/a.md", "gemini-workspace/a.md", "a//b.md"):
            with self.subTest(path=path):
                self.assertEqual(code(await self.call([file(), file(path)])), "FILES_FAILED")
                self.assertFalse((self.ws / "notes/a.md").exists())
        self.assertFalse(self.ws.exists())

    async def test_input_limits(self):
        for batch in ([], [file("a.md"), file("A.MD")], [file("a.md"), file("a.md/x.txt")],
                      [file("x.json", "NaN")], [file("x.json", "{")], [file("x.csv", '"open')],
                      [file(content="a\x00b")], [file(version="*")], [file(content="x"*262145)],
                      [file(f"{i}.md", "x"*220000) for i in range(5)],
                      [file(f"{i}.md") for i in range(17)], [dict(file(), delete=True)]):
            self.assertEqual(code(await self.call(batch)), "FILES_FAILED")
        self.assertFalse(self.ws.exists())

    async def test_mixed_batch_and_versions(self):
        items = [file("设计.md","草稿"), file("data/a.csv","a,b\n1,2"), file("data/a.json",'{"a":1}'),
                 file("demo/index.html"), file("demo/a.css"), file("demo/a.js"), file("readme.txt")]
        r = await self.call(items)
        self.assertEqual(code(r), "FILES_WRITTEN", r)
        self.assertEqual(payload(r)["written"], len(items))
        for item, result in zip(items, payload(r)["files"]):
            self.assertEqual((self.ws/item["path"]).read_bytes(), item["content"].encode())
            self.assertEqual(result["path"], str(self.ws/item["path"]))
        v = payload(r)["files"][0]["version"]
        for invalid in ("new", "0"*64):
            r = await self.call([file(),file("设计.md","other",invalid)])
            self.assertEqual(code(r), "FILES_FAILED")
            self.assertFalse((self.ws/"notes").exists())
        r = await self.call([file("设计.md","修订",v)])
        self.assertEqual(code(r), "FILES_WRITTEN", r)
        self.assertEqual(code(await self.call([file("设计.md","old",v)])), "FILES_FAILED")
        self.assertEqual((self.ws/"设计.md").read_text(encoding="utf8"),"修订")

    async def test_junction_and_hardlink(self):
        outside = self.base / "outside"
        outside.mkdir()
        victim = outside / "victim.md"
        victim.write_bytes(b"external")
        self.ws.mkdir()
        os.link(victim,self.ws/"hard.md")
        import hashlib
        ver = hashlib.sha256(b"external").hexdigest()
        self.assertEqual(code(await self.call([file("hard.md","attack",ver)])), "FILES_FAILED")
        for junction in (self.ws/"link",self.ws/"link2"):
            if os.name == "nt":
                subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(junction),str(outside)],check=True,capture_output=True)
            else:
                os.symlink(outside, junction, target_is_directory=True)
            try:
                r = await self.call([file(junction.name+"/evil.md")])
                self.assertEqual(code(r),"FILES_FAILED")
            finally:
                if os.name == "nt":
                    junction.rmdir()
                else:
                    junction.unlink()
        self.assertEqual(victim.read_bytes(),b"external")
        self.assertFalse((outside/"evil.md").exists())

    async def test_persistent_replay_and_conflict(self):
        op="op-"+"a"*32
        first=await self.call([file()],op)
        self.assertEqual(code(first),"FILES_WRITTEN")
        (self.ws/"notes/a.md").write_bytes(b"local edit")
        self.bridge=self.restart()
        replay=await self.call([file()],op,2)
        self.assertEqual(replay,{**first,"id":2})
        self.assertEqual(code(await self.call([file(content="changed")],op)),"OPERATION_ID_CONFLICT")
        self.assertEqual((self.ws/"notes/a.md").read_bytes(),b"local edit")

    async def test_concurrent_replay_and_interrupted(self):
        op="op-"+"b"*32
        a,b=await asyncio.gather(self.call([file()],op),self.call([file()],op,2))
        self.assertEqual(code(a),"FILES_WRITTEN")
        self.assertEqual(code(b),"FILES_PENDING")
        op="op-"+"c"*32
        self.bridge.task_operations.claim(op,FILES_TOOL,{"project":str(self.root),"files":[file("new.txt")]})
        self.bridge=self.restart()
        self.assertEqual(code(await self.call([file("new.txt")],op)),"FILES_UNKNOWN")
        self.assertFalse((self.ws/"new.txt").exists())

    async def test_partial_failure_is_durable(self):
        real=self.bridge.project_reads.publish_task_document
        def fail_second(target,*args):
            if target.name=="b.txt":
                raise OSError("simulated storage failure")
            real(target,*args)
        items=[file("a.txt"),file("b.txt"),file("c.txt")]
        op="op-"+"d"*32
        with patch.object(self.bridge.project_reads,"publish_task_document",fail_second):
            r=await self.call(items,op)
        self.assertEqual(code(r),"FILES_PARTIAL",r)
        self.assertEqual([f["status"] for f in payload(r)["files"]],["written","failed","not_attempted"])
        self.bridge=self.restart()
        self.assertEqual(await self.call(items,op),r)
        self.assertEqual([p.name for p in self.ws.iterdir()],["a.txt"])

    async def test_schema_probe_and_missing_id(self):
        for op in ("omit","bad"):
            self.assertEqual(code(await self.call([file()],op)),"INVALID_OPERATION_ID")
        listing={"result":{"tools":[]}}
        self.bridge.tool_listing({},listing)
        tools={t["name"]:t for t in listing["result"]["tools"]}
        self.assertIn(WRITE_TOOL,tools)
        self.assertIn("operation_id",tools[FILES_TOOL]["inputSchema"]["required"])
        self.assertFalse(tools[FILES_TOOL]["annotations"]["readOnlyHint"])
        self.bridge.write_probe=True
        listing={"result":{"tools":[]}}
        self.bridge.tool_listing({},listing)
        self.assertNotIn(FILES_TOOL,[t["name"] for t in listing["result"]["tools"]])
        self.assertIn("error",await self.call([file()]))
        self.assertFalse(self.ws.exists())

    async def test_original_document_route(self):
        r=await self.bridge.dispatch({"jsonrpc":"2.0","id":1,"method":"tools/call",
          "params":{"name":WRITE_TOOL,"arguments":{"project":str(self.root),"task_id":"brief",
          "expected_version":"new","markdown":"original"}}})
        self.assertEqual(code(r),"DOCUMENT_WRITTEN")
        self.assertEqual((self.root/"docs/companion/brief.md").read_bytes(),b"original")
        self.assertFalse(self.ws.exists())

    async def test_http_json_batch_and_readback(self):
        from starlette.requests import Request
        self.bridge.oauth.require_bearer = lambda request: None
        body = json.dumps({"jsonrpc":"2.0","id":21,"method":"tools/call","params":{
            "name":FILES_TOOL,"arguments":{"project":str(self.root),"operation_id":"op-"+uuid4().hex,
            "files":[file("one.md"),file("demo/two.html")]}}}).encode()
        async def receive():
            return {"type":"http.request","body":body,"more_body":False}
        response = await self.bridge.mcp(Request({"type":"http","method":"POST","headers":[
            (b"content-type",b"application/json"),(b"accept",b"application/json, text/event-stream")]},receive))
        self.assertEqual(response.media_type,"application/json")
        r=json.loads(response.body)
        self.assertEqual(code(r),"FILES_WRITTEN")
        for item in payload(r)["files"]:
            read=await self.bridge.dispatch({"jsonrpc":"2.0","id":22,"method":"tools/call",
                "params":{"name":"read_project_file","arguments":{"path":item["path"]}}})
            self.assertEqual(payload(read)["version"],item["version"])

    async def test_root_junction(self):
        outside = self.base / "outside"
        outside.mkdir()
        if os.name == "nt":
            subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(self.ws),str(outside)],check=True,capture_output=True)
        else:
            os.symlink(outside, self.ws, target_is_directory=True)
        try:
            self.assertEqual(code(await self.call([file()])),"FILES_FAILED")
            self.assertFalse(list(outside.iterdir()))
        finally:
            if os.name == "nt":
                self.ws.rmdir()
            else:
                self.ws.unlink()

    async def test_disabled_and_extra_fields(self):
        self.assertEqual(code(await self.call([file()],run=True)),"FILES_FAILED")
        self.bridge.project_reads=None
        self.assertEqual(code(await self.call([file()])),"BRIDGE_REJECTED")
        self.assertFalse(self.ws.exists())
