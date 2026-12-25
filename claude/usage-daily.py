#!/usr/bin/env python3
"""Prints `ccusage daily --json` without rereading every transcript.

ccusage opens all transcripts on each run, which here means tens of thousands of files and over
100 GB, and an endpoint scanner checks each one as well. Transcripts only grow, so this keeps the
usage records of recent days, reads what was appended since, and runs ccusage on those records.
Days that are over come from the previous result.

Usage: usage-daily.py PREVIOUS_RESULT.json > NEW_RESULT.json
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
CACHE = os.path.join(HOME, "Library/Caches/claude-usage-daily")
STATE = os.path.join(CACHE, "state.json")
# bunx with @latest downloads and unpacks the program on every run.
VERSION = "20.1.4"
SOURCES = [
    ("claude", os.path.join(HOME, ".claude"), "projects"),
    ("codex", os.path.join(HOME, ".codex"), "sessions"),
    ("codex", os.path.join(HOME, ".codex"), "archived_sessions"),
]
# A compaction counts only if both its record and its usage record are there.
CODEX = (
    b'"token_count"',
    b'"token_usage_record"',
    b'"compacted"',
    b'"turn_context"',
    b'"session_meta"',
)


def transcripts(root):
    stack = [root]
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
            elif entry.name.endswith(".jsonl"):
                yield entry.path, entry.stat()


def record(source, line, since):
    """The line as ccusage needs it, or None. Conversation text is left out."""
    if source == "codex":
        return line if any(key in line for key in CODEX) else None
    if b'"usage"' not in line:
        return None
    try:
        row = json.loads(line)
    except ValueError:
        return None
    message = row.get("message")
    if not isinstance(message, dict) or "usage" not in message:
        return None
    if row.get("timestamp", "") < since:
        return None
    message.pop("content", None)
    row.pop("toolUseResult", None)
    return json.dumps(row, separators=(",", ":")).encode() + b"\n"


def begin(path, size, since):
    """Where to start in a transcript whose older part is of no use. Records are in order of time."""
    low, high = 0, size
    with open(path, "rb") as file:
        while high - low > 8 << 20:
            middle = (low + high) // 2
            file.seek(middle)
            file.readline()
            stamp = None
            while stamp is None and file.tell() < high:
                line = file.readline()
                at = line.rfind(b'"timestamp":"')
                # Quoted text escapes its quotes, so this is a field of the record.
                if at >= 0:
                    stamp = line[at + 13 : at + 32].decode("ascii", "replace")
            if stamp is not None and stamp < since:
                low = middle
            else:
                high = middle
        # Some slack for records written slightly out of order.
        file.seek(max(0, low - (4 << 20)))
        if file.tell():
            file.readline()
        return file.tell()


def follow(source, path, kept, offset, since):
    """Adds the records after `offset` and returns where the next run goes on."""
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    with open(path, "rb") as file, open(kept, "ab" if offset else "wb") as out:
        if source == "claude" and not offset:
            offset = begin(path, os.path.getsize(path), since)
        file.seek(offset)
        for line in file:
            if not line.endswith(b"\n"):
                break  # Still being written.
            offset += len(line)
            found = record(source, line, since)
            if found:
                out.write(found)
    return offset


def ccusage():
    for path in (shutil.which("ccusage"), os.path.join(HOME, ".bun/bin/ccusage")):
        if path and os.path.exists(path):
            return [path]
    return ["bunx", f"ccusage@{VERSION}"]


def load(path):
    try:
        with open(path) as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def save(first, files):
    with open(STATE + ".tmp", "w") as file:
        json.dump({"first": first.isoformat(), "files": files}, file)
    os.replace(STATE + ".tmp", STATE)


def main():
    os.makedirs(CACHE, mode=0o700, exist_ok=True)
    previous = {day["period"]: day for day in load(sys.argv[1]).get("daily", [])}
    today = datetime.date.today()
    first = today - datetime.timedelta(days=6)
    if previous:
        # The last known day may have been counted before it was over.
        last = datetime.date.fromisoformat(max(previous))
        first = max(first, min(last, today - datetime.timedelta(days=1)))
    start = datetime.datetime.combine(first, datetime.time()).astimezone()
    since = start.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    state = load(STATE)
    known = state.get("files", {})
    if state.get("first", "9") > first.isoformat():
        known = {}  # The kept records do not reach back far enough.
    files = dict(known)
    wanted = set()
    saved = time.monotonic()
    for source, root, folder in SOURCES:
        for path, stat in transcripts(os.path.join(root, folder)):
            if stat.st_mtime < start.timestamp():
                continue
            kept = os.path.join(CACHE, source, os.path.relpath(path, root))
            offset = known.get(path, 0)
            if offset > stat.st_size or not os.path.exists(kept):
                offset = 0
            if offset != stat.st_size:
                offset = follow(source, path, kept, offset, since)
            files[path] = offset
            wanted.add(kept)
            if time.monotonic() - saved > 5:
                # The first run is long, and the next one goes on from here if it is cut short.
                save(first, files)
                saved = time.monotonic()
    for source, _, folder in SOURCES:
        for kept, _ in transcripts(os.path.join(CACHE, source, folder)):
            if kept not in wanted:
                os.remove(kept)
    files = {path: offset for path, offset in files.items() if os.path.exists(path)}
    save(first, files)

    env = {
        **os.environ,
        "CLAUDE_CONFIG_DIR": os.path.join(CACHE, "claude"),
        "CODEX_HOME": os.path.join(CACHE, "codex"),
    }
    command = [*ccusage(), "daily", "--json", "--since", first.strftime("%Y%m%d")]
    run = subprocess.run(command, env=env, capture_output=True, text=True, timeout=300)
    days = {day["period"]: day for day in json.loads(run.stdout)["daily"]}
    old = {period: day for period, day in previous.items() if period < first.isoformat()}
    merged = {**old, **days}
    # The status line reads the age of the result from here.
    result = {"at": int(time.time()), "daily": [merged[period] for period in sorted(merged)]}
    json.dump(result, sys.stdout)


main()
