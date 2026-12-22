"""Read-only loopback comparison. Only aggregate sizes and timings leave memory."""
import argparse
import asyncio
from collections import Counter
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import secrets
import socket
import statistics
import tempfile
import time
from unittest.mock import patch
from uuid import UUID

import uvicorn
from bridge import Bridge, create_app
from oauth import OAuth


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def measure(port, token, tid, rounds):
    conn = HTTPConnection("127.0.0.1",port,timeout=30)
    names = ["codex_companion_status","codex_list_projects","codex_list_threads","codex_get_thread"]
    stats = {}
    sizes = {}
    request_id = 0
    try:
        for i in range(rounds+1):
            for name in names:
                for mode in (["json","sse"] if i%2 else ["sse","json"]):
                    request_id += 1
                    args = {"thread_id":tid} if name=="codex_get_thread" else {}
                    data = json.dumps(dict(jsonrpc="2.0",id=request_id,method="tools/call",
                                           params=dict(name=name,arguments=args)))
                    headers = {"Content-Type":"application/json","Authorization":"Bearer "+token,
                               "Accept":"application/json" if mode=="json" else "application/json, text/event-stream"}
                    start=time.perf_counter()
                    conn.request("POST","/mcp",data,headers)
                    response=conn.getresponse()
                    raw=response.read()
                    elapsed=round((time.perf_counter()-start)*1000,2)
                    assert response.status==200 and ("event-stream" in response.getheader("Content-Type"))==(mode=="sse")
                    body=raw if mode=="json" else next(line[6:] for line in raw.splitlines() if line.startswith(b"data: "))
                    result=json.loads(body)
                    assert result["id"]==request_id and not result["result"].get("isError")
                    if i:
                        stats.setdefault(name+"."+mode,[]).append(elapsed)
                    if not i and mode=="json":
                        payload=json.loads(result["result"]["content"][0]["text"])
                        sizes[name]={"http_bytes":len(raw),"compact_payload":size(payload)}
                        if name=="codex_list_threads":
                            rows=payload["threads"]
                            c=Counter()
                            for row in rows:
                                for k,v in row.items():
                                    c[k]+=size(v)
                            sizes[name].update(rows=len(rows),largest_fields=c.most_common(8),
                                summary_estimate=size([ {k:r.get(k) for k in ("thread_id","project_id","title","state","updated_at")} for r in rows]))
                        if name=="codex_get_thread":
                            sizes[name]["sections"]={k:size(v) for k,v in payload.items()}
                            for k in ("thread","binding"):
                                if isinstance(payload.get(k),dict):
                                    sizes[name][k]=Counter({a:size(b) for a,b in payload[k].items()}).most_common(6)
    finally:
        conn.close()
    return {"rounds":rounds,"sizes":sizes,"timings_ms":{k:dict(median=round(statistics.median(v),2),
              min=min(v),max=max(v),samples=v) for k,v in stats.items()}}


async def main(tid,rounds):
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        port=listener.getsockname()[1]
        with patch.object(Bridge,"app",lambda self:self):
            bridge=create_app(Path(__file__).resolve().with_name(".env"),port=port)
        # Preserve the original full-response baseline even on a Gemini deployment.
        bridge.gemini_mode=False
        bridge.admission=None
        bridge.sse=True
        bridge.oauth=OAuth("http://127.0.0.1:"+str(port),"bench",secrets.token_hex(),secrets.token_hex(),
                           "http://localhost/callback",Path(tmp)/"test.db",300,300)
        token=secrets.token_urlsafe(32)
        with closing(bridge.oauth.store.connect()) as db,db:
            bridge.oauth.store.put(db,"access",token,300,{"scope":"mcp"})
        server=uvicorn.Server(uvicorn.Config(bridge.app(),log_level="warning",access_log=False,proxy_headers=False))
        task=asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(20):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Server did not start")
                    await asyncio.sleep(.02)
                await bridge.upstream.ready()
            report=await asyncio.to_thread(measure,port,token,tid,rounds)
            print(json.dumps(report,indent=2))
        finally:
            server.should_exit=True
            await task


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("thread_id",type=UUID)
    parser.add_argument("--rounds",type=int,default=10,choices=range(1,31))
    args=parser.parse_args()
    asyncio.run(main(str(args.thread_id),args.rounds))
