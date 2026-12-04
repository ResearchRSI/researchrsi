"""Activity log for the dashboard: one line in <root>/.researchrsi/activity.jsonl (.labcrew/ or .gs/ in a project made under an earlier name) per
subagent launch, start and finish.

Events (hook input -> record):
  PreToolUse  Agent|Task  -> {"event": "start", "id": tool_use_id, "agent", "description", "background"}
  PostToolUse Agent|Task  -> {"event": "launched", "id", "agent_id"} for a background subagent (the call returns at
                             launch), else {"event": "stop", "id", "agent_id"}
  SubagentStart           -> {"event": "attach", "agent_id", "agent"}
  SubagentStop            -> {"event": "stop", "agent_id", "agent"}

`researchrsi dash` pairs them (gs/dash.py, pair_activity): a stop names either the tool call or the subagent, and a
launched or attach record links the two. The hook never blocks, never prints, and always exits 0. Outside a
project with a session state.json it does nothing.
"""
import json
import os
import re
import sys
import time

if __package__ in (None, ""):     # run as a file by hooks.json: load the package's session-folder helper
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from gs import sessiondir as SD
else:
    from .. import sessiondir as SD

AGENT_TOOLS = ("Agent", "Task")
MAX_TEXT = 200


def find_root(cwd):
    root = os.environ.get("GS_ROOT")
    if root:
        return root if os.path.isfile(SD.path(root, "state.json")) else None
    return SD.holding(cwd or os.getcwd(), "state.json")[0]


def short(x):
    x = x if isinstance(x, str) else ("" if x is None else str(x))
    x = " ".join(x.split())
    return x if len(x) <= MAX_TEXT else x[:MAX_TEXT - 1] + "…"


def agent_name(x):
    """'researchrsi:subset-coder' -> 'subset-coder'."""
    x = x or ""
    return x.split(":", 1)[1] if ":" in x else x


def response_agent(resp):
    """The subagent id and status from an Agent tool response (a dict, or text with 'agentId: ...')."""
    agent_id, status = None, None
    if isinstance(resp, dict):
        agent_id = resp.get("agentId") or resp.get("agent_id")
        status = resp.get("status")
        if not agent_id:
            resp = json.dumps(resp)
    if not agent_id and isinstance(resp, (str, list)):
        m = re.search(r"agentId[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_-]+)", resp if isinstance(resp, str) else json.dumps(resp))
        agent_id = m.group(1) if m else None
        if status is None and "async_launched" in (resp if isinstance(resp, str) else json.dumps(resp)):
            status = "async_launched"
    return agent_id, status


def record(inp):
    """The activity record for one hook input, or None."""
    ev = inp.get("hook_event_name")
    t = round(time.time(), 3)
    if ev in ("PreToolUse", "PostToolUse"):
        if inp.get("tool_name") not in AGENT_TOOLS:
            return None
        ti = inp.get("tool_input") or {}
        background = bool(ti.get("run_in_background"))
        if ev == "PreToolUse":
            return {"t": t, "event": "start", "id": inp.get("tool_use_id"), "agent": agent_name(ti.get("subagent_type")),
                    "description": short(ti.get("description")), "background": background}
        agent_id, status = response_agent(inp.get("tool_response"))
        launched = background or status == "async_launched"
        return {"t": t, "event": "launched" if launched else "stop", "id": inp.get("tool_use_id"),
                "agent_id": agent_id, "agent": agent_name(ti.get("subagent_type"))}
    if ev == "SubagentStart":
        return {"t": t, "event": "attach", "agent_id": inp.get("agent_id"), "agent": agent_name(inp.get("agent_type"))}
    if ev == "SubagentStop":
        return {"t": t, "event": "stop", "agent_id": inp.get("agent_id"), "agent": agent_name(inp.get("agent_type"))}
    return None


def handle(raw):
    try:
        inp = json.loads(raw) if raw and raw.strip() else {}
    except ValueError:
        return None
    if not isinstance(inp, dict):
        return None
    rec = record(inp)
    if rec is None:
        return None
    root = find_root(inp.get("cwd"))
    if root is None:
        return None
    with open(SD.path(root, "activity.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def main():
    try:
        handle(sys.stdin.read())
    except Exception:  # the log is a convenience; it must never fail a tool call
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
