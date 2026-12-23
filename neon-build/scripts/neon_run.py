#!/usr/bin/env python3
"""Run one Gemini 4 Neon coding round through agy and prove which model served it.

Usage: neon_run.py [--thinking LEVEL] [--conversation ID] BRIEF_FILE [WORKDIR]

Prints Neon's reply, then one NEON-RUN summary line (also appended to
$GIT_DIR/neon-build/neon-runs.log). Exit codes:
  0  the asked level served the round and HEAD did not move
  1  agy finished but its status was not SUCCESS, or its output was not JSON
  2  bad arguments or an empty brief
  3  a different Neon level served the round
  4  HEAD moved during the round (overrides every other code)
  5  agy failed: not on PATH, or it exited non-zero
  6  the served model could not be read back (see references/agy.md, Readback)
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

LEVELS = ("low", "medium", "high", "xhigh")
NEON_ID = re.compile(rb"gemini-4-neon-(xhigh|high|medium|low)\b")
LABEL = re.compile(r'label="Gemini (?:4 )?Neon \((XHigh|High|Medium|Low)\)"')
CONVERSATIONS = Path.home() / ".gemini" / "antigravity-cli" / "conversations"


def build_command(level: str, prompt: str, log_file: str, timeout: str,
                  conversation: str | None = None, sandbox: bool = True) -> list[str]:
    if level not in LEVELS:
        raise ValueError(f"thinking level must be one of {', '.join(LEVELS)}, got {level!r}")
    if not prompt.strip():
        raise ValueError("brief is empty")
    cmd = ["agy", "--dangerously-skip-permissions"]
    if sandbox:
        cmd.append("--sandbox")
    cmd += ["--model", f"gemini-4-neon-{level}", "--print-timeout", timeout,
            "--output-format", "json", "--log-file", log_file]
    if conversation:
        cmd += ["--conversation", conversation]
    # -p must be last: agy takes the NEXT token as the prompt, so a flag after it is swallowed.
    return cmd + ["-p", prompt]


def query_db(db: Path, sql: str, *params: object) -> list[tuple] | None:
    """Read agy's private conversation DB; None when it is missing or its format changed."""
    if not db.is_file():
        return None
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
            return con.execute(sql, params).fetchall()
    except sqlite3.Error:
        return None


def max_gen_idx(conversation: str | None) -> int:
    rows = query_db(CONVERSATIONS / f"{conversation}.db", "select max(idx) from gen_metadata") if conversation else None
    return rows[0][0] if rows and rows[0][0] is not None else -1


def served_levels(db: Path, after_idx: int) -> set[str]:
    """Neon levels recorded in generation metadata rows written by this round."""
    rows = query_db(db, "select data from gen_metadata where idx > ?", after_idx) or []
    return {m.decode() for (blob,) in rows if isinstance(blob, bytes) for m in NEON_ID.findall(blob)}


def log_levels(log_file: Path) -> set[str]:
    if not log_file.exists():
        return set()
    return {m.lower() for m in LABEL.findall(log_file.read_text(errors="replace"))}


def git(workdir: Path, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", str(workdir), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--thinking", default=os.environ.get("NEON_THINKING", "high"), choices=LEVELS)
    ap.add_argument("--conversation", help="resume this agy conversation id (corrections)")
    ap.add_argument("--timeout", default=os.environ.get("NEON_TIMEOUT", "30m"))
    ap.add_argument("--no-sandbox", action="store_true", help="drop agy --sandbox (only if the task's tools break under it)")
    ap.add_argument("--dry-run", action="store_true", help="print the agy command and exit")
    ap.add_argument("prompt_file", type=Path)
    ap.add_argument("workdir", nargs="?", type=Path, default=Path.cwd())
    a = ap.parse_args()

    workdir = a.workdir.resolve()
    if not workdir.is_dir():
        ap.error(f"workdir is not a directory: {workdir}")
    try:
        prompt = a.prompt_file.read_text()
    except OSError as e:
        ap.error(f"cannot read brief: {e}")
    git_dir = git(workdir, "rev-parse", "--absolute-git-dir")
    state = Path(git_dir) / "neon-build" if git_dir else Path(os.environ.get("TMPDIR", "/tmp")) / "neon-build"
    try:
        (state / "agy-logs").mkdir(parents=True, exist_ok=True)
    except OSError as e:
        ap.error(f"cannot create state dir (a sandbox blocking .git?): {e}")
    log_file = state / "agy-logs" / f"{time.strftime('%Y%m%dT%H%M%S')}-{a.thinking}.log"
    try:
        cmd = build_command(a.thinking, prompt, str(log_file), a.timeout, a.conversation, not a.no_sandbox)
    except ValueError as e:
        ap.error(str(e))
    if a.dry_run:
        print(" ".join(cmd[:-1]), f"<prompt {len(prompt.encode())} bytes>")
        return 0

    head_before = git(workdir, "rev-parse", "HEAD")
    after_idx = max_gen_idx(a.conversation)
    start = time.monotonic()
    try:
        r = subprocess.run(cmd, cwd=workdir, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, errors="replace")
    except FileNotFoundError:
        print("neon_run: agy not found on PATH; install the Antigravity CLI first", file=sys.stderr)
        return 5
    secs = time.monotonic() - start
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        out = None
    if not isinstance(out, dict):
        out = {"status": "UNPARSED", "response": r.stdout, "error": r.stderr[-2000:]}
    conv = out.get("conversation_id") or a.conversation or ""
    # Since agy 1.5.31 the db rows also hold the whole model menu, so the log's label goes first.
    served, source = log_levels(log_file), "log"
    if not served:
        served, source = served_levels(CONVERSATIONS / f"{conv}.db", after_idx), "db"
    if not served:
        source = "none"
    head_after = git(workdir, "rev-parse", "HEAD")

    code = 0
    if r.returncode != 0:
        code = 5
    elif out.get("status") != "SUCCESS":
        code = 1
    elif not served:
        code = 6
    elif served != {a.thinking}:
        code = 3
    if head_before != head_after:
        code = 4

    print(out.get("response") or out.get("error") or r.stderr[-2000:])
    usage = out.get("usage") if isinstance(out.get("usage"), dict) else {}
    line = (f"NEON-RUN model=gemini-4-neon-{a.thinking} level={a.thinking} "
            f"served={','.join(sorted(served)) or 'unknown'} served_from={source} status={out.get('status')} "
            f"agy_exit={r.returncode} exit={code} conversation={conv} secs={secs:.0f} "
            f"thinking_tokens={usage.get('thinking_tokens')} "
            f"head={'MOVED' if head_before != head_after else 'unchanged'} log={log_file}")
    print(line)
    with open(state / "neon-runs.log", "a") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
