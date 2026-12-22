"""Opt-in HTTP projections. The upstream stdio server keeps its native contract."""
import json
from mcp_timing import phase

STATUS = "codex_companion_status"
LIST = "codex_list_threads"
GET = "codex_get_thread"
OPTIONS = {STATUS: "include_projects", LIST: "full", GET: "full"}
DESCRIPTIONS = {
    STATUS: "Check Companion status. For explicit checks or unclear targets use include_projects=true to include registered project IDs and paths. Stop if paused, fallback is active, or checks fail.",
    LIST: "Recent threads with IDs, project IDs, titles, states and timestamps. Set full=true for the upstream list including prompts, replies and usage.",
    GET: "Thread status and bounded latest reply. Check last_reply_truncated. Set full=true for the original reply, binding, traces and artifacts.",
}


def schema(tool):
    name = tool["name"]
    if name == "codex_start_thread":
        spec = tool["inputSchema"]
        props = dict(spec.get("properties", {}))
        hints = {
            "model": "Set explicitly. gpt-6.3-astra for specialist tasks or critical acceptance, gpt-6.1-terra for routine code/math, gpt-6.2-sol for office or mixed work.",
            "profile_id": "Delivery acceptance: new read-only builtin-audit. Otherwise honor continuous-mode bindings. Astra: astra-align (blind planning), astra-kickoff (new project implementation), astra-rescue (blocked diagnosis), astra-experience (UX critique), astra-global-audit (systemic debt). Default read-only except authorized kickoff. Routine technical/mixed: default. Office: builtin-work.",
        }
        for key, hint in hints.items():
            if key in props:
                props[key] = {**props[key], "description": hint}
        return {**tool, "inputSchema": {**spec, "properties": props},
                "description": "Start a Companion thread in a registered project. Choose model and profile_id explicitly. Separate systemic architecture review (astra-global-audit) from delivery acceptance (new read-only builtin-audit). Returns thread_id and Codex reply."}
    if name not in OPTIONS:
        return tool
    spec = tool["inputSchema"]
    extra = {"type": "boolean", "default": False,
             "description": "Include project catalog for preflight." if name == STATUS else "Return original unabridged Companion result."}
    return {**tool, "description": DESCRIPTIONS[name], "inputSchema": {
        **spec, "properties": {**spec.get("properties", {}), OPTIONS[name]: extra},
    }}


def select(row, keys):
    return {k: row[k] for k in keys if k in row}


def summary(name, data):
    def thread(row):
        if not isinstance(row, dict) or not row.get("thread_id") or not row.get("state"):
            raise ValueError
        result = select(row, ("thread_id", "project_id", "title", "state", "updated_at"))
        if name == GET:
            result.update(select(row, ("project_path", "profile_id", "sandbox", "approval_policy",
                                       "model", "created_at", "active_turn_id", "error_note", "last_error", "error")))
            text = row.get("last_reply")
            if text is not None and not isinstance(text, str):
                raise ValueError
            result["last_reply"] = text[:2000] if text else text
            result["last_reply_truncated"] = bool(text and len(text) > 2000)
        return result
    if name == LIST:
        if not isinstance(data.get("threads"), list):
            raise ValueError
        return {"summary": True, "threads": [thread(row) for row in data["threads"]]}
    return {"summary": True, "thread": thread(data["thread"]),
            "trace_count": len(data.get("traces", [])), "artifact_count": len(data.get("artifacts", []))}


def unpack(reply):
    data = json.loads(reply["result"]["content"][0]["text"])
    if not isinstance(data, dict):
        raise ValueError
    return data


def failed(reply):
    return "error" in reply or reply.get("result", {}).get("isError")


async def query(upstream, params):
    name = params["name"]
    args = params.get("arguments", {})
    option = OPTIONS[name]
    allowed = {option, "thread_id"} if name == GET else {option}
    if (not isinstance(args, dict) or args.keys() - allowed or type(args.get(option, False)) is not bool
            or (name == GET and (not isinstance(args.get("thread_id"), str) or not args["thread_id"].strip()))):
        return {"jsonrpc": "2.0", "error": {"code": -32602, "message": "Invalid read arguments or boolean option"}}
    enabled = args.get(option, False)
    clean = {k: v for k,v in args.items() if k != option}
    with phase("upstream_ms"), phase("primary_ms"):
        reply = await upstream.request("tools/call", {**params, "arguments": clean})
    if failed(reply) or (name == STATUS and not enabled) or (name != STATUS and enabled):
        return reply
    try:
        data = unpack(reply)
        if name == STATUS:
            if not all(type(data.get(k)) is bool for k in ("ok", "paused", "dsh_fallback_active")):
                raise ValueError
            ready = data["ok"] and not data["paused"] and not data["dsh_fallback_active"]
            data.update(preflight_ready=False, projects=[])
            if ready:
                with phase("upstream_ms"), phase("catalog_ms"):
                    catalog = await upstream.request("tools/call", {"name":"codex_list_projects","arguments":{}})
                if failed(catalog):
                    return catalog
                projects = unpack(catalog)["projects"]
                if not isinstance(projects, list) or not all(
                    isinstance(p, dict) and all(isinstance(p.get(k), str) and p[k] for k in ("id","path"))
                    for p in projects
                ):
                    raise ValueError
                data.update(preflight_ready=True, projects=[select(p, ("id","name","path","roots")) for p in projects])
        else:
            data = summary(name, data)
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, RecursionError):
        return {"jsonrpc":"2.0","result":{"isError":True,"content":[{"type":"text","text":
            "Invalid preflight data. Do not dispatch." if name == STATUS else "Unable to summarize. Request full=true."}]}}
    return {"jsonrpc":"2.0","result":{"content":[{"type":"text","text":json.dumps(
        data, ensure_ascii=False, separators=(",",":"))}],"isError":False}}
