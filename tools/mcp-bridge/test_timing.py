"""ASGI timing coverage without real tasks or credentials."""
import asyncio
from time import perf_counter
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from bridge import Bridge
from mcp_timing import timed_http


class TimingTests(IsolatedAsyncioTestCase):
    async def request(self, mode, batch=False, fail=False):
        class Stub:
            async def request(self, method, params):
                # Windows asyncio may wake up a clock tick early. Hold the mock for a measured interval.
                deadline = perf_counter() + .012
                while (remaining := deadline - perf_counter()) > 0:
                    await asyncio.sleep(remaining)
                return {"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"private-body"}]}}
        app = Bridge(Stub(),SimpleNamespace(base_url="http://localhost:8000",require_bearer=lambda r:None, resource_metadata=Stub.request, authorization_metadata=Stub.request, authorize=Stub.request, token=Stub.request),
                     background_tasks=True).app()
        request = {"jsonrpc":"2.0","method":"tools/call","id":"private-rpc",
                   "params":{"name":"codex_get_thread","arguments":{"thread_id":"private-arg"}}}
        data=json.dumps([request,dict(request,id=2)] if batch else request).encode()
        sent=[]
        async def receive():
            return {"type":"http.request","body":data,"more_body":False}
        async def send(msg):
            if fail and msg["type"]=="http.response.body":
                raise OSError("mock disconnect")
            sent.append(msg)
        scope={"type":"http","asgi":{"spec_version":"2.4"},"method":"POST","path":"/mcp",
               "headers":[(b"host",b"localhost:8000"),(b"content-type",b"application/json"),
                          (b"authorization",b"Bearer private-auth"),(b"accept",mode)]}
        with self.assertLogs("mcp_timing",level="INFO") as logs:
            if fail:
                with self.assertRaises(OSError):
                    await app(scope,receive,send)
            else:
                await app(scope,receive,send)
        self.assertNotIn("private-",str(logs.output))
        fields=[dict(pair.split("=",1) for pair in line.split() if "=" in pair) for line in logs.output]
        self.assertEqual(len({r["trace"] for r in fields}),1)
        calls=[r for r in fields if "rpc_ms" in r]
        self.assertEqual(len({r["rpc"] for r in calls}),2 if batch else 1)
        for r in calls:
            self.assertEqual(r["tool"],"codex_get_thread")
            self.assertGreaterEqual(float(r["upstream_ms"]),10)
        http=fields[-1]
        self.assertEqual(int(http["response_bytes"]),sum(len(m.get("body",b"")) for m in sent))
        self.assertEqual(http["complete"],str(not fail))
        self.assertEqual(int(http["request_bytes"]),len(data))
        return http

    async def test_sse_headers_before_result(self):
        r=await self.request(b"application/json, text/event-stream")
        self.assertEqual(r["mode"],"sse")
        self.assertGreater(float(r["body_end_ms"])-float(r["headers_ms"]),9)

    async def test_json_and_batch(self):
        self.assertEqual((await self.request(b"application/json"))["mode"],"json")
        await self.request(b"application/json",batch=True)

    async def test_send_failure(self):
        await self.request(b"application/json",fail=True)

    async def test_cancelled_request(self):
        async def cancelled(scope, receive, send):
            raise asyncio.CancelledError()
        with self.assertLogs("mcp_timing", level="INFO") as logs:
            with self.assertRaises(asyncio.CancelledError):
                await timed_http(cancelled)({"type":"http","path":"/mcp"},None,None)
        self.assertIn("complete=False",logs.output[-1])

