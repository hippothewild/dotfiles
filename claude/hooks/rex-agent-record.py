#!/usr/bin/env python3
"""Remember which agent session runs in which Rex block, for blocks Rex can't resume itself.

After a server or laptop restart Rex restores the blocks (same IDs, same cwd) and
restarts programs that support its Program Resume. Claude Code does, so most
Claude blocks need nothing from here. This covers the rest: Codex, and Claude
started with flags Rex doesn't trust. One tiny file per block,

    ~/.local/state/rex-agents/<block>.json   {agent, session_id, cwd}

is read once by the restored shell (rex_resume_agent in .zshrc).

Usage:
    rex-agent-record.py codex             Codex SessionStart hook (event on stdin)
    rex-agent-record.py resumed ID        `codex resume ID` starts in $REX_BLOCK (.zshrc)
    rex-agent-record.py claude            Claude SessionStart/SessionEnd hook
    rex-agent-record.py sync [--dry-run]  make the records match what runs now
                                          (optional: the hooks keep them current)

Every start of a session also schedules one background pass a little later, when
Rex knows whether it can resume the program and the screen has text to compare.
That pass only adds and corrects records. It never removes one because its agent
is gone, since that is what a shutdown looks like. No daemon, no polling.

The hook can't use $REX_BLOCK: Codex runs hooks in a daemon shared by all its
windows, so it names the block that first started the daemon. Blocks are looked
up by what runs in them instead. When several Codex windows share a directory,
the text on screen is compared with the session's transcript, and an unclear
result is not recorded: resuming nothing beats resuming the wrong session.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

STATE = os.environ.get("REX_AGENTS_STATE") or os.path.expanduser("~/.local/state/rex-agents")
CODEX_DB = os.path.expanduser("~/.codex/state_*.sqlite")
CLAUDE_SESSIONS = os.path.expanduser("~/.claude/sessions")
REX = shutil.which("rex") or os.path.expanduser(
    "~/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/"
    "Rex Server.app/Contents/MacOS/rex"
)
TAIL_BYTES = 2_000_000
INTENTIONAL_END = {"prompt_input_exit", "logout"}
PASS_DELAY = float(os.environ.get("REX_AGENTS_DELAY") or 20)  # seconds
SNIPPET = 24  # characters; long enough not to match by accident


# --- Rex -------------------------------------------------------------------

def rex(*args):
    r = subprocess.run([REX, *args], capture_output=True, text=True, timeout=15)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or f"rex {args[0]} failed")
    return r.stdout


def block_info(block):
    """What runs in the foreground of a block; None if that can't be read."""
    at = ("-s", block, "-b", block)
    try:
        fg = json.loads(rex("block", "call", *at, "process")).get("foreground") or {}
        records = json.loads(rex("block", "call", *at, "program_resume_records"))["records"]
    except (RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None
    path = fg.get("path", "")
    agent = None
    if fg.get("name") == "codex":
        agent = "codex"
    elif "/claude/versions/" in path or fg.get("name") == "claude":
        agent = "claude"
    return {
        "block": block,
        "agent": agent,
        "pid": fg.get("pid"),
        "cwd": fg.get("cwd"),
        "native": any(r.get("chosen") and r.get("trusted") for r in records),
    }


def all_blocks():
    from concurrent.futures import ThreadPoolExecutor  # slow import, not needed by every hook

    ids = sorted(set(rex("block", "ls", "-A", "-q", "--short=false").split()))
    with ThreadPoolExecutor(6) as pool:
        return ids, list(pool.map(block_info, ids))


def screen(block):
    try:
        return squash(rex("block", "capture", "-s", block, "-b", block))
    except (RuntimeError, subprocess.TimeoutExpired):
        return ""


# --- Codex transcripts -------------------------------------------------------

def squash(text):
    """Drop whitespace and markdown marks, which differ between screen and transcript."""
    return re.sub(r"[\s*`_#>|│─•›-]+", "", text)


def codex_meta(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.loads(f.readline()).get("payload") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def is_main_session(meta):
    """Subagent threads and `codex exec` runs have no window of their own."""
    return bool(meta.get("id")) and not isinstance(meta.get("source"), dict) and meta.get("source") != "exec"


def snippets(path):
    """Pieces of the session's latest messages, to look for on screen."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - TAIL_BYTES))
            lines = f.read().decode("utf-8", "replace").split("\n")
    except OSError:
        return []
    found = []
    for line in reversed(lines):
        try:
            p = json.loads(line).get("payload") or {}
        except (ValueError, AttributeError):
            continue
        if p.get("type") != "message" or p.get("role") not in ("assistant", "user"):
            continue
        text = squash("".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict)))
        # The end of a message is what stays on screen.
        found += [text[i:i + SNIPPET] for i in range(max(0, len(text) - 8 * SNIPPET), len(text) - SNIPPET + 1, SNIPPET)]
        if len(found) >= 24:
            break
    return found


def score(path, shown):
    return sum(s in shown for s in snippets(path))


def best(scored):
    """The key that clearly wins, else None."""
    ranked = sorted(scored.items(), key=lambda kv: -kv[1])
    if not ranked or ranked[0][1] < 2:
        return None
    if len(ranked) > 1 and ranked[1][1] * 2 > ranked[0][1]:
        return None
    return ranked[0][0]


def codex_sessions(cwds):
    """{cwd: {session_id: transcript}} for the main sessions in these directories."""
    out = {c: {} for c in cwds}
    dbs = sorted(glob.glob(CODEX_DB), key=os.path.getmtime)
    if not cwds or not dbs:
        return out
    import sqlite3

    db = sqlite3.connect(f"file:{dbs[-1]}?mode=ro", uri=True, timeout=2)
    try:
        rows = db.execute(
            f"SELECT id, cwd, source, rollout_path FROM threads WHERE archived = 0 AND cwd IN ({','.join('?' * len(out))})",
            list(out),
        ).fetchall()
    finally:
        db.close()
    for sid, cwd, source, path in rows:
        # Subagents have a JSON object as their source.
        if source != "exec" and not source.startswith("{") and os.path.exists(path):
            out[cwd][sid] = path
    return out


# --- Records -----------------------------------------------------------------

def record_path(block):
    return os.path.join(STATE, block.split(":", 1)[-1] + ".json")


def read_records():
    out = {}
    for path in glob.glob(STATE + "/*.json"):
        try:
            with open(path) as f:
                out["block:" + os.path.basename(path)[:-5]] = json.load(f)
        except (OSError, ValueError):
            pass
    return out


def write_record(block, agent, session_id, cwd):
    os.makedirs(STATE, exist_ok=True)
    tmp = record_path(block) + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"agent": agent, "session_id": session_id, "cwd": cwd}, f)
    os.replace(tmp, record_path(block))


def drop_record(block):
    try:
        os.unlink(record_path(block))
    except FileNotFoundError:
        pass


# --- Commands ----------------------------------------------------------------

def codex_hook(ev):
    sid, cwd, transcript = ev.get("session_id"), ev.get("cwd"), ev.get("transcript_path")
    if ev.get("hook_event_name") not in ("SessionStart", None) or not sid or not cwd:
        return
    if transcript and os.path.exists(transcript) and not is_main_session(codex_meta(transcript)):
        return
    detach()
    schedule_pass()
    _, infos = all_blocks()
    here = [i["block"] for i in infos if i and i["agent"] == "codex" and i["cwd"] == cwd and not i["native"]]
    records = read_records()
    owner = [b for b in here if records.get(b, {}).get("session_id") == sid]
    if len(here) == 1:
        block = here[0]
    elif owner:
        return
    else:
        block = best({b: score(transcript, screen(b)) for b in here}) if transcript else None
        if not block:
            # A new session has no text to compare yet. It can only be in a
            # window whose session isn't known.
            free = [b for b in here if b not in records]
            block = free[0] if len(free) == 1 else None
    if block:
        write_record(block, "codex", sid, cwd)


def detach():
    """Let the hook return now and finish in a background process.

    Asking Rex about every block can take seconds on a busy machine, and the
    agent waits for its hooks before it starts.
    """
    if os.environ.get("REX_AGENTS_FOREGROUND"):
        return
    if os.fork():
        os._exit(0)
    os.setsid()
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)


def schedule_pass():
    """Run background_pass() detached from the hook, which must return at once."""
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "background"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def background_pass():
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, ".pass.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return  # one is already waiting and will see this session too
        time.sleep(PASS_DELAY)
    # Released before the work, so that a session starting now gets its own pass.
    sync(dry_run=False, keep_gone=True)


def claude_hook(ev):
    block = os.environ.get("REX_BLOCK", "")
    if not block.startswith("block:"):
        return
    if ev.get("hook_event_name") == "SessionStart":
        schedule_pass()
    elif ev.get("hook_event_name") == "SessionEnd" and ev.get("reason") in INTENTIONAL_END:
        if read_records().get(block, {}).get("session_id") == ev.get("session_id"):
            drop_record(block)


def sync(dry_run, keep_gone=False):
    ids, infos = all_blocks()
    old = read_records()
    codex = [i for i in infos if i and i["agent"] == "codex" and not i["native"]]
    sessions = codex_sessions({i["cwd"] for i in codex})
    problems = 0
    keep = set()
    for block, i in zip(ids, infos):
        name = block.split(":", 1)[-1]
        if i is None:
            problems += 1
            keep.add(block)
            print(f"?  {name}  could not be read; its record is left alone")
            continue
        if i["native"]:
            print(f"=  {name}  {i['agent'] or 'program'}: Rex resumes it")
            continue
        if not i["agent"]:
            if keep_gone:
                keep.add(block)
            print(f"-  {name}  no agent running")
            continue
        sid, cwd = None, i["cwd"]
        if i["agent"] == "claude":
            try:
                with open(f"{CLAUDE_SESSIONS}/{i['pid']}.json") as f:
                    d = json.load(f)
                sid, cwd = d["sessionId"], d["cwd"]
            except (OSError, ValueError, KeyError):
                pass
        else:
            shown = screen(block)
            sid = best({s: score(p, shown) for s, p in sessions[cwd].items()})
        known = old.get(block, {})
        if not sid and known.get("agent") == i["agent"] and known.get("cwd") == cwd:
            # The window may be scrolled up or covered by a menu. The hooks wrote
            # this record for the agent that still runs here, so trust it.
            keep.add(block)
            print(f"=  {name}  {i['agent']} {known.get('session_id')} in {cwd} (from its record, screen unclear)")
            continue
        if not sid:
            problems += 1
            if keep_gone:
                keep.add(block)
            print(f"!  {name}  {i['agent']} in {cwd}: session not identified, will NOT be resumed")
            continue
        keep.add(block)
        same = known.get("session_id") == sid
        print(f"{'=' if same else '+'}  {name}  {i['agent']} {sid} in {cwd}")
        if not dry_run:
            write_record(block, i["agent"], sid, cwd)
    if keep_gone:
        keep |= set(old) - set(ids)
    for block in sorted(set(old) - keep):
        print(f"x  {block.split(':', 1)[-1]}  stale record {'would be ' if dry_run else ''}removed")
        if not dry_run:
            drop_record(block)
    print(("dry run, nothing written" if dry_run else "records updated") + (f"; {problems} problem(s)" if problems else ""))
    return 1 if problems else 0


def main(argv):
    if argv[:1] == ["sync"] and set(argv[1:]) <= {"--dry-run"}:
        return sync("--dry-run" in argv)
    if argv[:1] == ["resumed"] and len(argv) == 2:
        try:
            write_record(os.environ["REX_BLOCK"], "codex", argv[1], os.getcwd())
        except (OSError, KeyError) as e:
            print(f"rex-agent-record: session not recorded: {e}", file=sys.stderr)
        return 0  # never keep Codex from starting
    if argv in (["codex"], ["claude"], ["background"]):
        try:
            if argv == ["background"]:
                background_pass()
            else:
                (codex_hook if argv == ["codex"] else claude_hook)(json.load(sys.stdin))
        except Exception:
            pass  # never break an agent session over bookkeeping
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
