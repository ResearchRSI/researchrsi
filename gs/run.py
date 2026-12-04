"""Headless runner: `researchrsi run` drives the scientist with `claude -p` until the loop is done or stopped.

  researchrsi run [--dir .] [--model sonnet] [--max-sessions 8] [--session-timeout-h 8] [--wait-on-limit]
         [--prompt-file problem.txt] [--prompt-extra "..."] [--until STAGE] [--dry-run]

Each session is one `claude -p --agent researchrsi:scientist` process with stream-json output. All state is on
disk, so when a session ends while the stage is not terminal (a timeout, a crash, a model that stopped early), the
next session resumes from `researchrsi next`. The runner stops when:

  the stage is done or stopped                          exit 0
  the loop reached the --until stage                    exit 0 (the Stop hook and `researchrsi advance` hold it there)
  the usage limit was hit, without --wait-on-limit      exit 3 (with it: sleep until the reset time, then resume)
  two sessions in a row made no progress (state seq)    exit 4
  --max-sessions sessions ran                           exit 5
  a protocol question waits for a person                exit 6 (`researchrsi note list --kind protocol`; answer it
                                                        with `researchrsi note answer`, then rerun)

Per session it keeps .researchrsi/runs/<n>/session.jsonl (.labcrew/ or .gs/ in a project made under an earlier name), stderr.txt and prompt.txt, and adds the session's token usage per
model (input, cache read, cache write, output) to runs/summary.json there. ANTHROPIC_API_KEY is removed from the
session's environment, so sessions run on the Claude subscription.
"""
import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import time

from . import sessiondir as SD
from . import stages as S

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = "researchrsi:scientist"
TERMINAL = ("done", "stopped")
LIMIT_RE = re.compile(r"(hit your (?:\w+[ -])*limit|usage limit reached|rate limit reached for|limit will reset|"
                      r"reached your (?:\w+[ -])*limit)", re.I)
RESET_RE = re.compile(r"resets?\s+(?:at\s+|on\s+)?([^·\n(|]+)", re.I)
MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                          "dec"))}
EXIT_DONE, EXIT_LIMIT, EXIT_STALLED, EXIT_MAX, EXIT_PERSON = 0, 3, 4, 5, 6
RETRY_PAST_RESET_S = 1800

START_PROMPT = ("Run the research loop in this repository with researchrsi. If there is no session yet, start with `researchrsi init` "
                "and fill the task card. Then follow `researchrsi next` through every stage until it reports that the loop is "
                "done or stopped. Work autonomously; there is no one to ask.")
RESUME_PROMPT = ("Resume the research loop in this repository. A previous session ended before the loop finished; the "
                 "state on disk is the truth. Run `researchrsi status` and `researchrsi next --json`, check what the last agents left "
                 "in their folders, and continue through every stage until `researchrsi next` reports that the loop is done "
                 "or stopped. Work autonomously; there is no one to ask.")

# Injectable for tests.
SLEEP = time.sleep
NOW = time.time


# ---------------------------------------------------------------- state on disk

def open_protocol(root):
    """Seqs of the protocol questions no person has answered yet."""
    try:
        from . import notebook as NB
        return [q.get("seq") for q in NB.open_protocol(os.path.dirname(SD.path(root, "state.json")))]
    except (SystemExit, Exception):  # noqa: BLE001
        return []


def read_state(root):
    try:
        with open(SD.path(root, "state.json"), encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def progress_key(st):
    return (st.get("stage"), st.get("seq"))


# ---------------------------------------------------------------- the session transcript

def parse_session(path):
    """(final result event or None, usage per model) from a stream-json transcript."""
    final, by_msg = None, {}
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return None, {}
    with f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("type") == "result":
                final = d
            elif d.get("type") == "assistant":
                m = d.get("message") or {}
                u = m.get("usage")
                if isinstance(u, dict) and m.get("id"):
                    by_msg[m["id"]] = (m.get("model") or "unknown", u)
    usage = {}
    mu = (final or {}).get("modelUsage")
    if isinstance(mu, dict) and mu:
        for model, u in mu.items():
            if isinstance(u, dict):
                usage[model] = {"input": int(u.get("inputTokens") or 0),
                                "cache_read": int(u.get("cacheReadInputTokens") or 0),
                                "cache_write": int(u.get("cacheCreationInputTokens") or 0),
                                "output": int(u.get("outputTokens") or 0)}
        return final, usage
    for model, u in by_msg.values():  # no result event (killed): sum the assistant messages, each id once
        x = usage.setdefault(model, {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "partial": True})
        x["input"] += int(u.get("input_tokens") or 0)
        x["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        x["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
        x["output"] += int(u.get("output_tokens") or 0)
    return final, usage


def limit_text(final, stderr_path=None):
    """The usage-limit message when the session ended on one, else None."""
    texts = []
    if final and (final.get("is_error") or final.get("subtype") not in (None, "success")):
        texts.append(str(final.get("result") or ""))
    if final and final.get("is_error") and not texts[-1]:
        texts.append(json.dumps(final))
    if stderr_path:
        try:
            with open(stderr_path, encoding="utf-8", errors="replace") as f:
                texts.append(f.read()[-4000:])
        except OSError:
            pass
    for t in texts:
        if LIMIT_RE.search(t or ""):
            return t.strip()[:300]
    return None


def reset_time(text, now=None):
    """The local datetime the limit resets at, parsed from text like 'resets Nov 23', 'resets 3pm' or
    'resets Nov 23, 5:30pm (America/Chicago)'; None when it does not parse."""
    now = dt.datetime.fromtimestamp(now if now is not None else NOW())
    m = RESET_RE.search(text or "")
    if not m:
        return None
    s = m.group(1).strip().rstrip(".").lower()
    tm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", s) or re.search(r"\b(\d{1,2}):(\d{2})\b()", s)
    dm = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", s)
    if not tm and not dm:
        return None
    hour, minute = 0, 0
    if tm:
        hour, minute = int(tm.group(1)), int(tm.group(2) or 0)
        ampm = tm.group(3)
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return None
    if dm:
        try:
            t = dt.datetime(now.year, MONTHS[dm.group(1)], int(dm.group(2)), hour, minute)
        except ValueError:
            return None
        if t < now - dt.timedelta(days=180):
            t = t.replace(year=now.year + 1)
        return t
    t = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if t <= now:
        t += dt.timedelta(days=1)
    return t


# ---------------------------------------------------------------- one session

# An unattended session cannot answer approval prompts, so the tools the loop needs are pre-approved. The sealed
# test split, the protected protocol and the script-written evidence stay enforced by the plugin's PreToolUse hooks.
ALLOWED_TOOLS = "Bash Read Write Edit MultiEdit Grep Glob Agent Task Skill WebSearch WebFetch TodoWrite"


def build_command(a):
    cmd = [a.claude, "-p", "--model", a.model, "--agent", AGENT, "--plugin-dir", PLUGIN_ROOT,
           "--output-format", "stream-json", "--verbose", "--permission-mode", a.permission_mode]
    if a.allowed_tools:
        cmd += ["--allowedTools", a.allowed_tools]
    if a.max_turns:
        cmd += ["--max-turns", str(a.max_turns)]
    for x in a.claude_arg or []:
        cmd += [x]
    return cmd


def session_env(until=None):
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] = "0"
    bindir = os.path.join(PLUGIN_ROOT, "bin")   # agents call `researchrsi`; put this plugin's launcher first on PATH
    env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    env.pop("GS_UNTIL", None)
    if until:   # the Stop hook, `researchrsi next` and `researchrsi advance` read it, so the session ends at that stage
        env["GS_UNTIL"] = until
    return env


def run_session(cmd, prompt, cwd, out_dir, timeout_s, until=None):
    """Run one claude -p session; returns (outcome, return code, seconds). Outcome: ended, timeout or error."""
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "prompt.txt"), "w", encoding="utf-8") as f:
        f.write(prompt)
    t0 = NOW()
    with open(os.path.join(out_dir, "session.jsonl"), "w", encoding="utf-8") as out, \
            open(os.path.join(out_dir, "stderr.txt"), "w", encoding="utf-8") as err:
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=out, stderr=err, cwd=cwd, env=session_env(until),
                                 text=True, start_new_session=(os.name != "nt"))
        except OSError as e:
            err.write(f"researchrsi run: could not start {cmd[0]}: {e}\n")
            return "error", None, 0.0
        try:
            p.stdin.write(prompt)
            p.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            rc = p.wait(timeout=timeout_s)
            outcome = "ended"
        except subprocess.TimeoutExpired:
            kill(p)
            rc, outcome = p.returncode, "timeout"
    return outcome, rc, round(NOW() - t0, 1)


def kill(p):
    try:
        if os.name != "nt":
            os.killpg(p.pid, signal.SIGTERM)
        else:
            p.terminate()
        p.wait(timeout=15)
    except (subprocess.TimeoutExpired, OSError):
        try:
            if os.name != "nt":
                os.killpg(p.pid, signal.SIGKILL)
            else:
                p.kill()
        except OSError:
            pass
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass


# ---------------------------------------------------------------- the summary

def add_usage(total, usage):
    for model, u in usage.items():
        t = total.setdefault(model, {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0})
        for k in ("input", "cache_read", "cache_write", "output"):
            t[k] += int(u.get(k) or 0)


def fmt_tokens(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def usage_line(usage):
    parts = []
    for model, u in sorted(usage.items()):
        short = re.sub(r"^claude-", "", model)
        parts.append(f"{short}: in {fmt_tokens(u['input'])}, cache read {fmt_tokens(u['cache_read'])}, cache write "
                     f"{fmt_tokens(u['cache_write'])}, out {fmt_tokens(u['output'])}"
                     + (" (partial)" if u.get("partial") else ""))
    return "; ".join(parts) or "no usage recorded"


def load_summary(path):
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s, dict):
            s.setdefault("sessions", [])
            s.setdefault("total", {})
            return s
    except (OSError, ValueError):
        pass
    return {"schema": 1, "sessions": [], "total": {}}


def save_summary(path, s):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    os.replace(tmp, path)


def next_index(runs_dir):
    n = 0
    if os.path.isdir(runs_dir):
        for x in os.listdir(runs_dir):
            if x.isdigit():
                n = max(n, int(x))
    return n + 1


# ---------------------------------------------------------------- the loop

def say(msg):
    print(f"[researchrsi run {dt.datetime.fromtimestamp(NOW()).strftime('%H:%M:%S')}] {msg}", flush=True)


def set_writer(root, writer):
    """`researchrsi run --writer`: record the paper writer in the session's config, or, before `researchrsi init`, ask the
    scientist to pass it to init. Returns text for the prompt ("" when the config was set)."""
    from . import state as ST
    d = ST.find_session(None, root)
    cfg_path = os.path.join(d, "config.json")
    if os.path.isfile(os.path.join(d, "state.json")) and os.path.isfile(cfg_path):
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg.get("writer") != writer:
            cfg["writer"] = writer
            ST.write_json(cfg_path, cfg)
            say(f"paper writer set to {writer}")
        return ""
    return f"When you run `researchrsi init`, pass `--writer {writer}`."


def run(a):
    root = os.path.abspath(a.dir or os.getcwd())
    runs_dir = SD.path(root, "runs")
    summary_path = os.path.join(runs_dir, "summary.json")
    cmd = build_command(a)
    if a.dry_run:
        print(" ".join(_q(x) for x in cmd))
        print(f"cwd: {root}")
        print("env: CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0, ANTHROPIC_API_KEY removed"
              + (f", GS_UNTIL={a.until}" if a.until else ""))
        return EXIT_DONE
    first_prompt = START_PROMPT
    writer_note = set_writer(root, a.writer) if getattr(a, "writer", None) else ""
    if writer_note:
        a.prompt_extra = ((a.prompt_extra + "\n\n") if a.prompt_extra else "") + writer_note
    if a.prompt_file:
        with open(a.prompt_file, encoding="utf-8") as f:
            first_prompt = f.read().strip()
    os.makedirs(runs_dir, exist_ok=True)
    summary = load_summary(summary_path)
    sessions, stalled, limit_waits = 0, 0, 0
    while True:
        st = read_state(root)
        if st.get("stage") in TERMINAL:
            say(f"the loop is {st['stage']}")
            return EXIT_DONE
        if a.until and S.until_reached(st.get("stage"), a.until):
            say(f"the loop reached stage {st['stage']} (--until {a.until})")
            return EXIT_DONE
        waiting = open_protocol(root) if st else []
        if waiting:
            say(f"protocol question(s) {', '.join(f'[{x}]' for x in waiting)} wait for a person: read them with "
                "`researchrsi note list --kind protocol`, answer with `researchrsi note answer <seq> --text \"...\"`, then "
                "rerun `researchrsi run`")
            return EXIT_PERSON
        if sessions >= a.max_sessions:
            say(f"stopping after {sessions} sessions (--max-sessions); the loop is at stage {st.get('stage')}")
            return EXIT_MAX
        n = next_index(runs_dir)
        resumed = bool(st) or bool(summary["sessions"])
        prompt = (RESUME_PROMPT if resumed else first_prompt) + (("\n\n" + a.prompt_extra) if a.prompt_extra else "")
        if a.until:
            prompt += (f"\n\nThis run ends at stage {a.until}: when `researchrsi next` reports that stage, stop without "
                       "starting its work.")
        before = progress_key(st)
        out_dir = os.path.join(runs_dir, str(n))
        say(f"session {n}: start at stage {before[0] or '(no session yet)'}")
        started = NOW()
        outcome, rc, secs = run_session(cmd, prompt, root, out_dir, a.session_timeout_h * 3600, a.until)
        final, usage = parse_session(os.path.join(out_dir, "session.jsonl"))
        lim = limit_text(final, os.path.join(out_dir, "stderr.txt"))
        after_st = read_state(root)
        after = progress_key(after_st)
        progressed = after != before
        rec = {"n": n, "started": round(started, 1), "seconds": secs, "outcome": "limit" if lim else outcome,
               "rc": rc, "stage_before": before[0], "stage_after": after[0], "seq_before": before[1],
               "seq_after": after[1], "progress": progressed, "usage": usage,
               "num_turns": (final or {}).get("num_turns"), "limit": lim}
        summary["sessions"].append(rec)
        add_usage(summary["total"], usage)
        summary["updated"] = round(NOW(), 1)
        save_summary(summary_path, summary)
        say(f"session {n}: {rec['outcome']} after {secs / 60:.0f} min; stage {before[0]} -> {after[0]}, seq "
            f"{before[1]} -> {after[1]}; {usage_line(usage)}")
        if after[0] in TERMINAL or (a.until and S.until_reached(after[0], a.until)):
            say(f"the loop is {'at ' + after[0] if after[0] not in TERMINAL else after[0]}; "
                f"total {usage_line(summary['total'])}")
            return EXIT_DONE
        if lim:
            reset = reset_time(lim)
            if not a.wait_on_limit:
                say(f"usage limit: {lim}. Rerun `researchrsi run` after the reset, or pass --wait-on-limit.")
                return EXIT_LIMIT
            if reset is None:
                say(f"usage limit: {lim}. The reset time did not parse, so the runner stops.")
                return EXIT_LIMIT
            limit_waits += 1
            if limit_waits > a.max_limit_waits:
                say(f"usage limit hit {limit_waits} times; stopping (--max-limit-waits)")
                return EXIT_LIMIT
            wait = (reset - dt.datetime.fromtimestamp(NOW())).total_seconds() + 120
            if wait <= 0:
                wait = RETRY_PAST_RESET_S
            wait = min(wait, a.max_wait_h * 3600)
            say(f"usage limit: {lim}. Waiting {wait / 3600:.1f} h (until about "
                f"{dt.datetime.fromtimestamp(NOW() + wait).strftime('%b %d %H:%M')}).")
            SLEEP(wait)
            continue  # a session that hit the limit does not count toward --max-sessions or the stall rule
        sessions += 1
        stalled = 0 if progressed else stalled + 1
        if stalled >= 2:
            say("two sessions in a row made no progress (the state's seq did not change); stopping. See "
                f"{os.path.relpath(out_dir, root)}/session.jsonl.")
            return EXIT_STALLED


def _q(x):
    return x if re.match(r"^[A-Za-z0-9_./:=@%+,-]+$", x) else "'" + x.replace("'", "'\\''") + "'"


def cmd_run(a):
    return run(a)


def add_parsers(sub):
    p = sub.add_parser("run", help="drive the scientist headless with claude -p, resuming until the loop is done")
    p.add_argument("--dir", help="project folder (default: the working directory)")
    p.add_argument("--model", default="sonnet", help="model of the scientist session (default sonnet)")
    p.add_argument("--max-sessions", type=int, default=8, help="sessions that count (limit hits do not); default 8")
    p.add_argument("--session-timeout-h", type=float, default=8.0, help="wall-clock limit per session (default 8)")
    p.add_argument("--wait-on-limit", action="store_true", help="on a usage limit, sleep until its reset and resume")
    p.add_argument("--max-wait-h", type=float, default=168.0, help="cap on one wait for a limit reset (default 168)")
    p.add_argument("--max-limit-waits", type=int, default=24)
    p.add_argument("--prompt-file", help="first session's prompt (default: a generic start prompt)")
    p.add_argument("--prompt-extra", help="text appended to every session's prompt")
    p.add_argument("--permission-mode", default="acceptEdits")
    p.add_argument("--allowed-tools", default=ALLOWED_TOOLS,
                   help="tools the unattended session may use without approval (the plugin's hooks still guard "
                        "every call); empty string to pass none")
    p.add_argument("--max-turns", type=int, default=None)
    p.add_argument("--until", choices=[x for x in S.STAGES if x not in S.TERMINAL], metavar="STAGE",
                   help="end the run when the loop reaches STAGE, before its work (e.g. --until review)")
    p.add_argument("--claude", default=os.environ.get("GS_CLAUDE", "claude"), help="the claude executable")
    p.add_argument("--claude-arg", action="append", help="extra argument for claude (repeatable)")
    p.add_argument("--writer", choices=("auto", "scientistcrew", "builtin"),
                   help="who writes the paper: auto is ScientistCrew when the scientistcrew command is on PATH, else "
                        "the built-in drafter (default: the session's setting, auto for a new session)")
    p.add_argument("--dry-run", action="store_true", help="print the command and exit")
    p.set_defaults(fn=cmd_run)
