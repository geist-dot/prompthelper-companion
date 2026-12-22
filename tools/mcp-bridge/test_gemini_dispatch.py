"""Only fake upstream requests and temporary ledgers. No production task calls."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

from starlette.requests import Request
from bridge import Bridge
from task_operations import TaskOperations

START, CONT = "codex_start_thread", "codex_continue_thread"
STATUS, PROJECTS, GET = "codex_companion_status", "codex_list_projects", "codex_get_thread"


def payload(reply):
    return json.loads(reply["result"]["content"][0]["text"])


class GeminiDispatchTests(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/"ops.sqlite3"
        self.calls=[]
        self.status=dict(ok=True,paused=False,dsh_fallback_active=False)
        self.projects=[dict(id="p",path="D:/demo",name="demo")]
        self.thread=dict(thread_id="tid",project_id="p",project_path="D:/demo",state="idle")
        self.timeout=None
        self.bridge=self.restart()

    def restart(self):
        return Bridge(self,SimpleNamespace(base_url="http://localhost:8000",require_bearer=lambda r:None),
                      gemini_mode=True,gemini_dispatch=True,gemini_sessions=True,background_tasks=True,
                      task_operations=TaskOperations(self.db,"fake-client"))

    async def ready(self):
        return {"serverInfo":{"name":"mock","version":"1"}}

    async def request(self, method, params):
        name=params["name"]
        self.calls.append(name)
        await asyncio.sleep(0)
        if name==self.timeout:
            raise TimeoutError
        if name==STATUS:
            data=self.status
        elif name==PROJECTS:
            data=dict(projects=self.projects)
        elif name==GET:
            data=dict(thread=self.thread)
        else:
            self.assertIn(name,(START,CONT))
            args=params["arguments"]
            self.assertIs(args["wait"],False)
            self.assertNotIn("operation_id",args)
            self.assertNotIn("timeout",args)
            data={"thread":{"thread_id":"tid","state":"running"},"turn_id":"turn"}
        return {"jsonrpc":"2.0","result":{"content":[{"type":"text","text":json.dumps(data)}]}}

    def message(self,name=START,**kwargs):
        args={"project":"p"} if name==START else {"thread_id":"tid"}
        args.update(prompt="simulation",operation_id="op-"+uuid4().hex)
        args.update(kwargs)
        return dict(jsonrpc="2.0",id=1,method="tools/call",params=dict(name=name,arguments=args))

    async def send(self,body,sid=None,method="POST"):
        headers=[(b"content-type",b"application/json"),(b"accept",b"application/json, text/event-stream")]
        if sid is not None:
            headers.append((b"mcp-session-id",sid.encode()))
        async def receive():
            return {"type":"http.request","body":json.dumps(body).encode(),"more_body":False}
        return await self.bridge.mcp(Request(dict(type="http",method=method,headers=headers),receive))

    async def test_one_post_and_replay(self):
        message=self.message(project="d:/DEMO",wait=True,timeout=3)
        r=await self.send(message)
        self.assertEqual(r.media_type,"application/json")
        data=payload(json.loads(r.body))
        self.assertEqual(data["operation_code"],"TASK_ACCEPTED")
        self.assertEqual(data["preflight"],"passed")
        self.assertEqual(data["project_id"],"p")
        self.bridge=self.restart()
        self.assertEqual(payload(await self.bridge.dispatch(message)),data)
        self.assertEqual(self.calls,[STATUS,PROJECTS,START])

    async def test_continue_and_duplicate(self):
        msg=self.message(CONT)
        replies=await asyncio.gather(self.bridge.dispatch(msg),self.bridge.dispatch(msg))
        self.assertEqual({payload(r)["operation_code"] for r in replies},{"TASK_ACCEPTED","TASK_SUBMISSION_PENDING"})
        self.assertEqual(self.calls,[STATUS,PROJECTS,GET,CONT])

    async def reject(self,**kwargs):
        msg=self.message(**kwargs)
        r=await self.bridge.dispatch(msg)
        self.assertEqual(payload(r)["operation_code"],"PREFLIGHT_REJECTED")
        self.assertFalse(payload(r)["submitted"])
        self.assertTrue(r["result"]["isError"])
        self.assertNotIn(START,self.calls)
        self.assertNotIn(CONT,self.calls)
        count=len(self.calls)
        self.assertEqual(await self.bridge.dispatch(msg),r)
        self.assertEqual(len(self.calls),count)

    async def test_refuse_bad_status(self):
        for key in ("paused","dsh_fallback_active","ok"):
            self.status[key]=key!="ok"
            await self.reject()
            self.status[key]=key=="ok"
        del self.status["paused"]
        await self.reject()
        self.assertEqual(self.calls,[STATUS]*4)

    async def test_target_mismatch(self):
        await self.reject(project="D:/other")
        await self.reject(project="D:/demo/../other")
        self.projects*=2
        await self.reject()
        self.projects=[]
        await self.reject()

    async def test_thread_mismatch(self):
        for changes in [dict(project_id="x"),dict(project_path="D:/moved"),dict(thread_id="other"),dict(state="running")]:
            old=self.thread
            self.thread={**old,**changes}
            await self.reject(name=CONT)
            self.thread=old
        await self.reject(name=CONT,thread_id="../unsafe")

    async def test_timeout_before_vs_after(self):
        for key in (STATUS,PROJECTS,GET):
            self.timeout=key
            await self.reject(name=CONT)
        self.timeout=START
        msg=self.message()
        r=await self.bridge.dispatch(msg)
        self.assertEqual(r["error"]["data"]["operation_code"],"COMPANION_TIMEOUT")
        self.assertEqual(await self.bridge.dispatch(msg),r)
        self.assertEqual(self.calls.count(START),1)

    async def test_id_required_and_probe(self):
        msg=self.message()
        del msg["params"]["arguments"]["operation_id"]
        r=await self.bridge.dispatch(msg)
        self.assertEqual(r["error"]["data"]["operation_code"],"INVALID_OPERATION_ID")
        self.bridge.write_probe=True
        self.assertIn("error",await self.bridge.dispatch(self.message()))
        self.assertFalse(self.calls)

    async def test_session_reuse_delete_and_stateless(self):
        init=dict(jsonrpc="2.0",method="initialize",id=1,params=dict(protocolVersion="2025-03-26"))
        ping=dict(jsonrpc="2.0",method="ping",id=2)
        sid=(await self.send(init)).headers["mcp-session-id"]
        self.assertNotEqual(sid,(await self.send(init)).headers["mcp-session-id"])
        for _ in range(3):
            self.assertEqual((await self.send(ping,sid)).status_code,200)
        self.assertEqual((await self.send(ping)).status_code,200)
        self.assertEqual((await self.send({},sid,"DELETE")).status_code,204)
        self.assertEqual((await self.send(ping,sid)).status_code,404)
        self.assertEqual((await self.send(self.message(),"unrecognized")).status_code,404)
        self.assertFalse(self.calls)
        init["params"]["protocolVersion"]="2024-11-05"
        self.assertNotIn("mcp-session-id",(await self.send(init)).headers)

    async def test_session_requires_auth(self):
        from starlette.responses import Response
        self.bridge.oauth.require_bearer=lambda r: Response(status_code=401)
        self.assertEqual((await self.send(self.message(),"unknown")).status_code,401)
        self.assertFalse(self.calls)

    async def test_schema(self):
        spec=dict(type="object",properties={"prompt":{},"project":{}},required=["project","prompt"])
        r={"result":{"tools":[dict(name=START,inputSchema=spec)]}}
        self.bridge.tool_listing({},r)
        t=r["result"]["tools"][0]
        self.assertIn("operation_id",t["inputSchema"]["required"])
        self.assertNotIn("operation_id",spec["required"])
        self.assertIn("PREFLIGHT_REJECTED",t["description"])
