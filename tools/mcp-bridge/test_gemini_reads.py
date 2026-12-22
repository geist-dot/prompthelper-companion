import json
from copy import deepcopy
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

from bridge import Bridge
from gemini_reads import GET, LIST, STATUS


def unpack(reply):
    return json.loads(reply["result"]["content"][0]["text"])


class GeminiReadTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = []
        self.bridge = Bridge(self, SimpleNamespace(base_url="http://localhost:8000"), gemini_mode=True)
        thread = dict(thread_id="t", state="completed", project_id="p", title="test", updated_at=42,
                      last_reply="好"*2500, last_prompt="private prompt", error_note="test-error")
        self.data = {
            STATUS:dict(ok=True, paused=False,dsh_fallback_active=False),
            "codex_list_projects":{"projects":[dict(id="p",path="D:/project",name="demo",extra="omit")]},
            GET:dict(thread=thread, binding={"base":"private"},traces=[1,2],artifacts=[1]),
            LIST:dict(threads=[thread]),
        }
        self.fail = None

    async def request(self, method, params):
        self.assertEqual(method, "tools/call")
        self.calls.append(params)
        name = params["name"]
        self.assertIn(name,self.data)
        if name == self.fail:
            return {"jsonrpc":"2.0","result":{"isError":True,"content":[{"type":"text","text":"unavailable"}]}}
        return {"jsonrpc":"2.0","result":{"content":[{"type":"text","text":json.dumps(self.data[name])}]}}

    async def call(self,name,**args):
        return await self.bridge.dispatch(dict(jsonrpc="2.0",id=77,method="tools/call",
                                                params=dict(name=name,arguments=args)))

    async def test_default_and_full(self):
        for name,args in [(GET,{"thread_id":"t"}),(LIST,{})]:
            data=unpack(await self.call(name,**args))
            self.assertTrue(data["summary"])
            self.assertNotIn("private",str(data))
            if name==GET:
                self.assertEqual(data["trace_count"],2)
                self.assertEqual(data["thread"]["last_reply"],"好"*2000)
                self.assertTrue(data["thread"]["last_reply_truncated"])
                self.assertEqual(data["thread"]["error_note"],"test-error")
            else:
                self.assertEqual(data["threads"][0]["state"],"completed")
                self.assertNotIn("last_reply",data["threads"][0])
            full=await self.call(name,full=True,**args)
            self.assertEqual(full["id"],77)
            self.assertEqual(unpack(full),self.data[name])
            self.assertEqual(self.calls[-1]["arguments"],args)

    async def test_combined_preflight(self):
        r=unpack(await self.call(STATUS,include_projects=True))
        self.assertTrue(r["preflight_ready"])
        self.assertEqual(r["projects"],[dict(id="p",path="D:/project",name="demo")])
        self.assertEqual(self.calls,[dict(name=n,arguments={}) for n in (STATUS,"codex_list_projects")])
        self.assertEqual(unpack(await self.call(STATUS)),self.data[STATUS])
        self.assertEqual(len(self.calls),3)

    async def test_paused_and_fallback(self):
        for k in ("paused","dsh_fallback_active","ok"):
            self.data[STATUS][k]=k!="ok"
            r=unpack(await self.call(STATUS,include_projects=True))
            self.assertFalse(r["preflight_ready"])
            self.data[STATUS][k]=k=="ok"
        self.assertEqual([c["name"] for c in self.calls],[STATUS]*3)

    async def test_errors(self):
        for name in (STATUS,"codex_list_projects"):
            self.fail=name
            self.assertTrue((await self.call(STATUS,include_projects=True))["result"]["isError"])
        self.fail=None
        self.data[LIST]={"unexpected":"private"}
        r=await self.call(LIST)
        self.assertTrue(r["result"]["isError"])
        self.assertNotIn("private",str(r))
        self.data[STATUS]={}
        self.assertTrue((await self.call(STATUS,include_projects=True))["result"]["isError"])

    async def test_invalid_flag(self):
        for name,args in [(LIST,{"full":"false"}),(GET,{}),(STATUS,{"include_projects":1})]:
            self.assertEqual((await self.call(name,**args))["error"]["code"],-32602)
        self.assertFalse(self.calls)

    async def test_opt_in_isolation(self):
        tools=[{"name":n,"inputSchema":{"type":"object","properties":{}}} for n in (STATUS,LIST,GET)]
        before=deepcopy(tools)
        reply={"result":{"tools":tools}}
        self.bridge.tool_listing({},reply)
        self.assertEqual(tools,before)
        for tool in reply["result"]["tools"]:
            self.assertIn("include_projects" if tool["name"]==STATUS else "full",tool["inputSchema"]["properties"])
            self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.bridge.gemini_mode=False
        reply={"result":{"tools":tools}}
        self.bridge.tool_listing({},reply)
        for tool in reply["result"]["tools"]:
            self.assertFalse(tool["inputSchema"]["properties"])
        self.assertEqual(unpack(await self.call(LIST)),self.data[LIST])
        self.assertEqual(unpack(await self.call(GET,thread_id="t")),self.data[GET])

    def test_gemini_routing_keeps_upstream_schema(self):
        props = {k: {"type": "string"} for k in ("model", "profile_id")}
        tool = {"name": "codex_start_thread", "description": "original",
                "inputSchema": {"type": "object", "properties": props, "required": ["project"]}}
        original = deepcopy(tool)
        reply = {"result": {"tools": [tool]}}
        self.bridge.tool_listing({}, reply)
        new = reply["result"]["tools"][0]["inputSchema"]
        self.assertEqual(tool, original)
        self.assertIn("gpt-6.3-astra", new["properties"]["model"]["description"])
        for profile in ("align", "kickoff", "rescue", "experience", "global-audit"):
            self.assertIn("astra-" + profile, new["properties"]["profile_id"]["description"])
        self.assertIn("builtin-audit", new["properties"]["profile_id"]["description"])
