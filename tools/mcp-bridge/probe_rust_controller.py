"""Isolated Rust + Gemini Bridge adapter check. Fake legacy catalog and loopback model only."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from admission import Admission
from bridge import Bridge
from stdio_mcp import StdioClient
from task_operations import TaskOperations
from test_rust_companion import Primary, call, payload, DELEGATE, CONTEXT, JOB, REVIEW, ACCEPT


class Peer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.server.turns += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in [
            dict(type="response.created", response=dict(id="r")),
            dict(type="response.output_item.done", item=dict(id="msg", type="message", role="assistant",
                 content=[dict(type="output_text", text="OK")])),
            dict(type="response.completed", response=dict(id="r", status="completed", output=[])),
        ]:
            self.wfile.write(("data: "+json.dumps(event)+"\n\n").encode())


async def check(exe, temp, port):
    project = temp/"sample project"
    project.mkdir()
    home = temp/"PromptHelperNext/codex-v1/codex-home"
    home.mkdir(parents=True)
    (home/"config.toml").write_text(
        f'model_provider="fixture"\n[model_providers.fixture]\nname="Fixture"\n'
        f'base_url="http://127.0.0.1:{port}/v1"\nwire_api="responses"\n[windows]\nsandbox="unelevated"\n')
    overrides = {"LOCALAPPDATA":str(temp), "HARNESS_EXECUTABLE":str(temp/"missing.exe")}
    def configure(*cmd):
        subprocess.run([exe,*cmd], env=os.environ | overrides, timeout=8, check=True, stdout=subprocess.DEVNULL)

    configure("--enable-host", "gemini", "--project", project)
    client = StdioClient([exe, "--controller-mcp", "gemini", "--registered"], exe.parent, 6, 45,
                         env_overrides=overrides)
    primary = Primary()
    primary.projects = [dict(id="local", path=str(project))]
    bridge = Bridge(primary, SimpleNamespace(base_url="http://localhost:8000"),
                    task_operations=TaskOperations(temp/"ledger.sqlite3","synthetic"), admission=Admission(),
                    gemini_dispatch=True, background_tasks=True, gemini_mode=True, rust_upstream=client)
    runner = asyncio.create_task(client.run())
    try:
        await client.ready()
        listed = await bridge.dispatch({"jsonrpc":"2.0","id":0,"method":"tools/list"})
        names = {t["name"] for t in listed["result"]["tools"]}
        print(sorted(names), flush=True)
        assert {CONTEXT, DELEGATE, JOB, "companion_review", "codex_companion_status"} <= names
        ctx = payload(await bridge.dispatch(call(CONTEXT)))
        assert ctx["channel"] == "gemini-rust-v1" and ctx["admission"] is True
        assert set(ctx["tools"]) == names - {"codex_companion_status"}
        assert "grant_version" not in ctx
        assert ctx["executor"] == "codex" and ctx["caller"] == "gemini" and not ctx["write"] and not ctx["dsh"]
        op = ctx["next_operation_id"]
        assert "error" in await bridge.dispatch(call(DELEGATE, operation_id=op, task="Reply OK.", write=True))
        delegate = next(t for t in listed["result"]["tools"] if t["name"] == DELEGATE)
        fields = delegate["inputSchema"]["properties"]
        assert not any(key.startswith("align_") for key in fields)
        hint = {"controller_can_finish":True} if "controller_can_finish" in fields else {}
        submit = call(DELEGATE, operation_id=op, task="Reply OK.", **hint)
        receipt = await bridge.dispatch(submit)
        assert "result" in receipt, receipt
        assert payload(receipt)["operation_code"] == "TASK_ACCEPTED", receipt
        assert receipt == await bridge.dispatch(submit)
        job = payload(await bridge.dispatch(call(JOB, operation_id=op, wait_ms=30000)))
        assert "scope" not in job and "grant_version" not in job
        assert "controller_can_finish" not in job and "suggested" not in job
        print("Delegate", job.get("state"), flush=True)
        assert job.get("result") == "OK", job.get("error")
        primary.status["paused"] = True
        assert "error" in await bridge.dispatch(call(JOB, operation_id=op))
        primary.status["paused"] = False
        configure("--disable-host", "gemini")
        assert "error" in await bridge.dispatch(submit)
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner

    # Re-enable the same directory under a different grant, using a new stdio
    # generation and the same bridge ledger. The old operation must stay hidden.
    configure("--enable-host", "gemini", "--project", project, "--write")
    runner = asyncio.create_task(client.run())
    try:
        await client.ready()
        ctx = payload(await bridge.dispatch(call(CONTEXT)))
        assert ctx["write"] and {REVIEW, ACCEPT} <= set(ctx["tools"])
        assert (await bridge.dispatch(submit))["error"]["data"]["operation_code"] == "OPERATION_ID_CONFLICT"
        write = ctx["next_operation_id"]
        receipt = await bridge.dispatch(call(DELEGATE, operation_id=write, task="Confirm readiness.", write=True))
        assert payload(receipt)["operation_code"] == "TASK_ACCEPTED", receipt
        job = payload(await bridge.dispatch(call(JOB, operation_id=write, wait_ms=30000)))
        assert job["state"] == "review_required" and job["engineering"]["route"] == "native_write"
        review = job["next_operation_id"]
        receipt = await bridge.dispatch(call(REVIEW, operation_id=review, criteria="Inspect the unchanged module."))
        assert payload(receipt)["operation_code"] == "TASK_ACCEPTED", receipt
        audit = payload(await bridge.dispatch(call(JOB, operation_id=review, wait_ms=30000)))
        assert audit["state"] == "review_ready" and audit["engineering"]["specialist"]["ephemeral"]
        digest = job["engineering"]["digest"]
        assert digest == audit["engineering"]["digest"] and not list(project.iterdir())
        change = audit["next_operation_id"]
        approve = call(ACCEPT, operation_id=change, target_operation_id=write,
                       digest=digest, evidence="Fixture directory verified unchanged.")
        result = await bridge.dispatch(approve)
        assert result == await bridge.dispatch(approve)
        data = payload(result)
        assert data["operation_id"] == change and data["target_operation_id"] == write
        assert data["state"] == "accepted_by_controller"
        print("PASS grant rotation, write authorization, independent review, digest and acceptance replay")
    finally:
        runner.cancel()
        with suppress(asyncio.CancelledError):
            await runner


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    exe = parser.parse_args().exe.resolve(strict=True)
    with tempfile.TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1",0), Peer) as srv:
        srv.turns = 0
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            asyncio.run(check(exe, Path(directory), srv.server_port))
        finally:
            srv.shutdown()
        assert srv.turns == 3, srv.turns
    print("PASS isolated Rust Gemini stdio, bridge ledger, loopback read, pause, revocation")
