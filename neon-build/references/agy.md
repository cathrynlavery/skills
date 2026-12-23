# Driving agy

Facts about the Antigravity CLI (`agy`) that `scripts/neon_run.py` depends on.
Verified with agy 1.5.24 on macOS, 2026-12-04. Re-check them after an agy
upgrade: `agy --version`, `agy models`, then a ready probe.

## The command

`neon_run.py` runs exactly this:

```bash
agy --dangerously-skip-permissions --sandbox --model gemini-4-neon-<level> \
  --print-timeout 30m --output-format json --log-file <log> \
  [--conversation <id>] -p "<brief>"
```

- The model id carries the thinking level. `agy models` lists
  `gemini-4-neon-low`, `-medium`, `-high` and `-xhigh`.
  `--model gemini-4-neon --effort <level>` also works; `neon_run.py` uses the id
  alone because agy exits 1 when `--effort` disagrees with the id, when the
  effort is `max`, and for any unknown id.
- `-p "<brief>"` goes last. agy takes the next token as the prompt, so a flag
  placed after `-p` becomes the prompt and agy answers it with exit 0.
- `--dangerously-skip-permissions` approves every tool call Neon makes, with no
  prompt. That is what makes a headless round possible, and it is why the
  orchestrator reviews every diff and runs the scope check.
- `--sandbox` blocks terminal writes into `.git` (a `git commit` from Neon fails
  on `index.lock: Operation not permitted`) and terminal reads of `~/.config`.
  agy also lets the model retry a command with `BypassSandbox: true`, and with
  every permission approved that retry may run. The HEAD guard (exit 4) is the
  check that holds either way.
  It does not fence agy's own file tools: a probe write to `../outside.txt`
  succeeded. The scope check only sees the repository, so every brief says
  "write files only inside this repository".
- The JSON reply carries `status`, `response`, `conversation_id` and
  `usage.thinking_tokens`.

## Thinking levels

| Level | Probe time | Real task | Use for |
| --- | --- | --- | --- |
| `low` | 5 s | | Mechanical edits with an exact spec: renames, copy, config values, one-line fixes |
| `medium` | 4 s | one function, 28 s, 912 thinking tokens | Small work in one or two files that follows an existing pattern |
| `high` | 5 s | three-rule extension, 86 s, 5,957 thinking tokens | The default: a new function or module plus tests, multi-file changes |
| `xhigh` | 9 s | | Cross-cutting or architectural work, tricky algorithms, concurrency, security-sensitive code, retries after a failed round |

Probe: "What is 17 * 23?" headless; thinking tokens 43, 43, 50 and 285. The
real-task numbers come from [walkthrough.md](walkthrough.md).

## Readback

`served=` in the `NEON-RUN` line comes from two places. The log goes first: since
agy 1.5.31 the db rows also hold the whole model menu (checked 2026-12-23).

- `db`: the generation metadata agy writes for the round, in
   `~/.gemini/antigravity-cli/conversations/<conversation_id>.db`, table
   `gen_metadata`, rows newer than the round's start. This is agy's private
   format and may change in any release.
- `log`: the `label="Gemini Neon (<Level>)"` line (older agy: `Gemini 4 Neon`) in the round's `--log-file`.

`served_from=` says which one answered. When neither does, `neon_run.py` exits 6
with `served=unknown`. To recover:

```bash
grep -oE 'label="Gemini (4 )?Neon \([A-Za-z]+\)"' <log path from the NEON-RUN line>
sqlite3 ~/.gemini/antigravity-cli/conversations/<id>.db .tables
```

If the grep shows the level you asked for, the round is good: review it as
usual and record the manual readback in `tasks.md`. If it shows nothing, agy
changed both formats: stop and tell the user, since no round can be verified
until `NEON_ID` or `LABEL` in `neon_run.py` matches the new format.

## Running by hand

If `neon_run.py` itself breaks, run the command above by hand and do its checks
yourself: the grep above for the served level, `git rev-parse HEAD` before and
after for the HEAD guard.

## Field notes

- **Exit 0 proves nothing.** agy narrates success with or without a diff.
- **Resume keeps context, and the level can change.** A `low` conversation
  resumed with `--thinking medium --conversation <id>` kept its context and
  logged `served=medium`.
- **Quota.** `agy usage` shows weekly and five-hour limits for "Gemini Models".
  An xhigh round spends far more thinking tokens than high.
- **Neon's shell is your login shell.** Under `--sandbox`, rc-file lines that
  read files under `~/.config` print `Operation not permitted` in every command
  Neon runs. That is noise, not a task failure.
- **Python test gates.** agy's shell may find a `python3` that lacks your test
  runner. Put the repo's venv in the brief's gate command
  (`.venv/bin/python -m pytest`) and keep `.venv/` gitignored.
- **Rule files load.** agy reads `~/.gemini/GEMINI.md` and the repo's
  `AGENTS.md` and `GEMINI.md`. The brief's first block overrides any rule there
  that tells Neon to delegate or commit.
- **MCP servers start every round.** agy launches every server in
  `agy mcp list` as a child of each headless run, outside `--sandbox`. There is
  no per-run switch: `--settings '{"mcpServers":{}}'` fails with
  `unknown setting "mcpServers"`, and `agy mcp disable <name>` is global.
- **Sandboxed orchestrators.** agy needs the network and writes under
  `~/.gemini`. An orchestrator that runs shell commands in its own sandbox
  (Codex, for one) has to run `neon_run.py` with network access and write
  access outside the repository, usually by approving that one command. A
  blocked agy shows up as exit 5.
