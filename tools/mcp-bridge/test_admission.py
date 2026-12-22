"""All endpoints use a fake Companion, temporary ledger and temporary files."""
import asyncio
import json
import os
from pathlib import Path
from time import perf_counter
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch
from starlette.requests import Request
from admission import Admission
from mcp_timing import timed_http
from project_reads import ProjectReads, FILES_TOOL, WRITE_TOOL
import test_gemini_dispatch as fake


class AdmissionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.f = fake.GeminiDispatchTests()
        self.f.addCleanup = self.addCleanup
        self.f.setUp()
        self.root = self.f.db.parent.resolve()
        self.f.projects[0]["path"] = str(self.root)
        self.f.thread["project_path"] = str(self.root)
        self.reset()

    def reset(self):
        self.b = self.f.bridge = self.f.restart()
        self.b.admission = Admission()
        if os.name == "nt":
            self.b.project_reads = ProjectReads(json.dumps([str(self.root)]), [])

    def msg(self, name=fake.START, **params):
        return self.f.message(name,operation_id=self.b.admission.issue(),**params)

    async def exercise(self, msg, receive):
        sent=[]
        async def endpoint(scope, recv, send):
            r=await self.b.mcp(Request(scope,recv))
            await r(scope,recv,send)
        async def send(m):
            sent.append(m)
        scope=dict(type="http",path="/mcp",method="POST",
                   headers=[(b"content-type",b"application/json"),(b"accept",b"application/json")])
        with self.assertLogs("mcp_timing",level="INFO") as log:
            await timed_http(endpoint)(scope,receive,send)
        return sent[0]["status"],json.loads(sent[-1]["body"]),str(log.output)

    async def test_668_seconds_first_and_tail_blocked(self):
        for first in (True,False):
            msg=self.msg()
            raw=json.dumps(msg).encode()
            cut=0 if first else 120
            clock=[perf_counter()]
            frames=[(0,raw[:cut],True),(668.65352,raw[cut:],False)]
            async def receive():
                advance,data,more=frames.pop(0)
                clock[0]+=advance
                return dict(type="http.request",body=data,more_body=more)
            with patch("admission.monotonic",side_effect=lambda:clock[0]):
                status,r,log=await self.exercise(msg,receive)
            self.assertEqual(status,408)
            self.assertEqual(r["error"]["message"],"BODY_TIMEOUT")
            self.assertIn("receive_error=BODY_TIMEOUT",log)
            self.assertFalse(self.f.calls)
            self.assertIsNone(self.b.task_operations.lookup(msg["params"]["arguments"]["operation_id"]))

    async def test_real_cancel_no_background_dispatch(self):
        self.b.admission.body_seconds=.04
        msg=self.msg()
        data=json.dumps(msg).encode()
        frames=asyncio.Queue()
        frames.put_nowait(dict(type="http.request",body=data[:100],more_body=True))
        status,r,log=await asyncio.wait_for(self.exercise(msg,frames.get),1)
        self.assertEqual(status,408)
        frames.put_nowait(dict(type="http.request",body=data[100:],more_body=False))
        await asyncio.sleep(.06)
        self.assertEqual(frames.qsize(),1)
        self.assertFalse(self.f.calls)
        self.assertIn("chunks=1",log)

    async def test_absolute_budget_not_inactivity(self):
        msg=self.msg()
        clock=[perf_counter()]
        data=json.dumps(msg).encode()
        frames=[data[:10],data[10:50],data[50:]]
        async def receive():
            clock[0]+=8
            chunk=frames.pop(0)
            return dict(type="http.request",body=chunk,more_body=bool(frames))
        with patch("admission.monotonic",side_effect=lambda:clock[0]):
            status,r,log=await self.exercise(msg,receive)
        self.assertEqual(status,408)
        self.assertFalse(self.f.calls)

    async def test_valid_chunks_and_replay_after_restart(self):
        read=dict(jsonrpc="2.0",id=9,method="tools/call",params=dict(name=fake.STATUS,arguments={}))
        issued=fake.payload(await self.b.dispatch(read))
        self.assertEqual(issued["valid_for_seconds"],120)
        msg=self.f.message(operation_id=issued["next_operation_id"])
        raw=json.dumps(msg).encode()
        parts=[raw[:70],raw[70:]]
        async def receive():
            part=parts.pop(0)
            return dict(type="http.request",body=part,more_body=bool(parts))
        status,r,log=await self.exercise(msg,receive)
        self.assertEqual(status,200)
        self.assertEqual(fake.payload(r)["operation_code"],"TASK_ACCEPTED")
        for s in ["chunks=2","first_body_ms=","chunk2=","max_gap_ms=","json_decode_ms="]:
            self.assertIn(s,log)
        self.assertNotIn("simulation",log)
        self.reset()
        self.assertEqual(await self.b.dispatch(msg),r)
        msg["params"]["arguments"]["prompt"]="change"
        self.assertEqual((await self.b.dispatch(msg))["error"]["data"]["operation_code"],"OPERATION_ID_CONFLICT")
        self.assertEqual(self.f.calls.count(fake.START),1)

    async def test_expired_queued_or_forged(self):
        tools = (fake.START, fake.CONT, WRITE_TOOL, FILES_TOOL, "codex_interrupt_thread", "codex_set_permissions") if os.name == "nt" else (fake.START, fake.CONT, "codex_interrupt_thread", "codex_set_permissions")
        for name in tools:
            msg=self.msg(name)
            with patch("admission.monotonic",return_value=perf_counter()+121):
                r=await self.b.dispatch(msg)
            self.assertEqual(fake.payload(r)["operation_code"],"OPERATION_EXPIRED")
        self.assertEqual(fake.payload(await self.b.dispatch(self.f.message()))["operation_code"],"OPERATION_EXPIRED")
        self.assertFalse(self.f.calls)

    async def test_expiry_during_preflight(self):
        for name in (fake.START,fake.CONT):
            msg=self.msg(name)
            clock=[perf_counter()]
            original=self.f.request
            async def slow(method,params):
                r=await original(method,params)
                clock[0]+=130
                return r
            with patch.object(self.f,"request",slow),patch("admission.monotonic",side_effect=lambda:clock[0]):
                r=await self.b.dispatch(msg)
            self.assertEqual(fake.payload(r)["operation_code"],"OPERATION_EXPIRED")
            self.assertEqual(await self.b.dispatch(msg),r)
            self.assertNotIn(name,self.f.calls)

    @skipUnless(os.name == "nt", "Direct project_reads requires Windows")
    async def test_task_document_and_workspace(self):
        for name,fields in [(WRITE_TOOL,dict(task_id="tmp",markdown="test",expected_version="new")),
                            (FILES_TOOL,dict(files=[dict(path="sample.md",content="test",expected_version="new")]))]:
            msg=self.msg(name)
            msg["params"]["arguments"]={"project":str(self.root),"operation_id":msg["params"]["arguments"]["operation_id"],**fields}
            r=await self.b.dispatch(msg)
            self.assertFalse(r["result"].get("isError"),r)
            self.assertEqual(await self.b.dispatch(msg),r)
        self.assertEqual(len(list(self.root.rglob("*.md"))),2)

    async def test_disconnect_and_invalid_json(self):
        for frame,want in [(dict(type="http.disconnect"),"CLIENT_DISCONNECT"),
                           (dict(type="http.request",body=b"{"),"Invalid JSON")]:
            async def receive():
                return frame
            status,r,log=await self.exercise({},receive)
            self.assertEqual(status,400)
            self.assertEqual(r["error"]["message"],want)
        self.assertFalse(self.f.calls)

    async def test_same_intent_shorter_arrives_first(self):
        old=self.msg(prompt="long "*80)
        short=self.f.message(operation_id=old["params"]["arguments"]["operation_id"],prompt="short")
        read=dict(jsonrpc="2.0",id=3,method="tools/call",params=dict(name=fake.STATUS,arguments={}))
        await self.b.dispatch(read)
        result=await self.b.dispatch(short)
        self.assertEqual(fake.payload(result)["operation_code"],"TASK_ACCEPTED")
        late=await self.b.dispatch(old)
        self.assertEqual(late["error"]["data"]["operation_code"],"OPERATION_ID_CONFLICT")
        self.assertEqual(self.f.calls.count(fake.START),1)

    @skipUnless(os.name == "nt", "Direct project_reads requires Windows")
    async def test_delayed_file_lock(self):
        msg=self.msg(WRITE_TOOL)
        msg["params"]["arguments"]={"project":str(self.root),"operation_id":msg["params"]["arguments"]["operation_id"],
                                     "markdown":"simulated","task_id":"delayed","expected_version":"new"}
        clock=[perf_counter()]
        with patch("admission.monotonic",side_effect=lambda:clock[0]):
            with self.b.project_reads.write_lock:
                task=asyncio.create_task(self.b.dispatch(msg))
                await asyncio.sleep(.03)
                clock[0]+=140
            result=await task
        self.assertEqual(fake.payload(result)["operation_code"],"OPERATION_EXPIRED")
        self.assertFalse((self.root/"docs").exists())

    async def test_read_and_unrelated_task_are_independent(self):
        first=self.msg()
        self.f.projects.append(dict(id="p2",path="D:/unrelated"))
        second=self.msg(project="p2")
        self.assertEqual(fake.payload(await self.b.dispatch(second))["operation_code"],"TASK_ACCEPTED")
        self.assertEqual(fake.payload(await self.b.dispatch(first))["operation_code"],"TASK_ACCEPTED")
        self.assertEqual(self.f.calls.count(fake.START),2)

    async def test_newer_admission_supersedes_older_but_keeps_receipts(self):
        for tool in (fake.START, fake.CONT):
            old=self.msg(tool)
            new=self.msg(tool)
            accepted=await self.b.dispatch(new)
            late=await self.b.dispatch(old)
            self.assertEqual(fake.payload(late)["operation_code"],"OPERATION_SUPERSEDED")
            self.assertFalse(fake.payload(late)["submitted"])
            self.assertEqual(await self.b.dispatch(old),late)
            self.assertEqual(await self.b.dispatch(new),accepted)
            self.assertEqual(self.f.calls.count(tool),1)

    async def test_failed_preflight_does_not_invalidate(self):
        old=self.msg()
        bad=self.msg(project="not-registered")
        self.assertEqual(fake.payload(await self.b.dispatch(bad))["operation_code"],"PREFLIGHT_REJECTED")
        self.assertEqual(fake.payload(await self.b.dispatch(old))["operation_code"],"TASK_ACCEPTED")

    async def test_preflight_race(self):
        old,new=self.msg(),self.msg()
        entered=asyncio.Event()
        release=asyncio.Event()
        original=self.f.request
        async def delayed(method,params):
            if params["name"]==fake.PROJECTS and not entered.is_set():
                entered.set()
                await release.wait()
            return await original(method,params)
        with patch.object(self.f,"request",delayed):
            task=asyncio.create_task(self.b.dispatch(old))
            await asyncio.wait_for(entered.wait(),1)
            r=await self.b.dispatch(new)
            release.set()
            late=await task
        self.assertEqual(fake.payload(r)["operation_code"],"TASK_ACCEPTED")
        self.assertEqual(fake.payload(late)["operation_code"],"OPERATION_SUPERSEDED")
        self.assertEqual(self.f.calls.count(fake.START),1)
