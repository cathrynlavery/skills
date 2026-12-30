---
name: neon-build
description: "Execute an approved plan with Gemini 4 Neon (through the agy CLI) as the coder: one task per commit, tests before every commit, one PR."
license: MIT
metadata:
  version: "2.0.0"
---

# neon-build

You are the **orchestrator**. Gemini 4 Neon, run headless through the `agy` CLI,
is the **coder**. You sequence the plan, write each brief, review each diff, run
the tests, commit and open the PR. Neon writes the product code, the tests and
the refactors. The one exception: a build-breaking fix of 5 lines or fewer is
yours to make, named as such in the commit body. Disk state is the truth and
chat renders it. A live instruction from the user beats the plan; note it in
the PR body. Secrets stay out of briefs, commits and PRs.

`SKILL_DIR` is the absolute path of the directory that holds this file. Shell
variables may not survive between your commands, so start each command with
the assignments it uses (`SKILL_DIR=... RUN_DIR=...`) or write the paths out.

## Input

`neon-build <plan-file> [--thinking low|medium|high|xhigh]`

The plan is Markdown with an ordered task list (T1..Tn). Each task names its
files, constraints and test command; [plan-example.md](references/plan-example.md)
shows the shape. A plan with prose but no task list: extract one and show it to
the user before any coding.

## Thinking level and escalation

`--thinking` (default `high`) sets the level of tasks the plan leaves unpinned;
a task's own pin ("Thinking: xhigh") wins. [agy.md](references/agy.md) says
which level suits which work.

A round **fails** when the diff is empty, the gate is red after Neon reported
done, or the approach needs a rewrite rather than a line note. After a failed
round, resume the same conversation one level up (xhigh retries at xhigh) with
the failure evidence. A **nit**, a finding with an exact fix, goes back at the
same level. After three failed rounds on one task, stop and report the diff
and your diagnosis to the user; the coding stays with Neon.

## The round runner

```bash
python3 "$SKILL_DIR/scripts/neon_run.py" --thinking "$LEVEL" \
  [--conversation "$ID"] "$RUN_DIR/briefs/T1-r1.md" "$REPO_ROOT"
```

It pins the model, puts the prompt last, closes stdin and stops the round
after `--timeout` (default `30m`, or `NEON_TIMEOUT`). Then it reads back which
model served the round and whether HEAD moved, prints Neon's reply and one
`NEON-RUN` line (`served=`, `exit=`, `conversation=`, `head=`, `log=`), and
appends that line to `$STATE_DIR/neon-runs.log`.

| Exit | Meaning | Your move |
| --- | --- | --- |
| 0 | The asked level served; HEAD unchanged | Review the round (Step 1.3) |
| 1 | agy finished without `status=SUCCESS`, or its output was not JSON | Read the reply; a failed round |
| 2 | Bad arguments or an empty brief | Fix the call |
| 3 | A different level served | Stop and tell the user |
| 4 | HEAD moved: Neon committed | Stop; show the user `git log -3` |
| 5 | agy is missing or exited non-zero | Read the printed stderr; check `agy usage` |
| 6 | The served model could not be read back | Recover by hand: [agy.md](references/agy.md), Readback |

If your own shell runs in a sandbox (Codex does), approve the round runner to
run with network access and writes outside the repository, since agy needs
both. Writes under `.git` (run state, commits) may need approval too.

## Step 0: Preflight, once

1. `agy --version`, `agy models` (lists `gemini-4-neon-<level>`), `agy usage`
   ("Gemini Models" above 0%). Neon missing or out of quota: stop and tell the
   user; Neon stays the coder unless the user picks another.
2. Ready probe at the run's level; it must exit 0:
   ```bash
   T="${TMPDIR:-/tmp}"; printf 'Reply with the single word READY\n' > "$T/neon-ready.md"
   python3 "$SKILL_DIR/scripts/neon_run.py" --thinking <level> "$T/neon-ready.md" "$T"
   ```
3. Read the plan end to end: tasks, dependency order, per-task test commands,
   guardrails, branch, PR target, per-task levels.
4. Set `REPO_ROOT` (`git rev-parse --show-toplevel`) and
   `STATE_DIR="$(git rev-parse --absolute-git-dir)/neon-build"`, private to
   this worktree; the repo needs one commit. If `$STATE_DIR/current` names a
   run for this branch whose last commit is `HEAD`, resume it: set `RUN_DIR`,
   reload its files, scope-check a dirty tree against the open task's
   allowlist, continue at the first open task. Any other run: stop and ask.
5. New run: `git status --porcelain` must be empty (dirty: work in a separate
   worktree, or ask). Create or check out the plan's branch, never the default
   branch. Create `RUN_DIR="$STATE_DIR/runs/<run-id>"` and write the id to
   `current`. In a linked worktree, `git worktree lock --reason neon-build`
   it now and unlock it after Step 2.5: the worktree sweep deletes a clean,
   merged worktree and its git folder, run state included
   (LRN-20261229-SWEEPTAKESBUILDNOTES):

   ```text
   $STATE_DIR/
     current                  # active run id
     neon-runs.log  agy-logs/ # written by neon_run.py
     runs/<run-id>/
       run.md                 # plan path and hash, branch, base, level policy, status
       tasks.md               # per task: goal, verbatim plan excerpt, levels, commit
       interfaces.md          # public surface each task created
       allowlists/T1.txt      # the task's files: exact paths, both sides of a rename
       briefs/T1-r1.md
   ```
6. Fill `tasks.md` and the allowlists for every task, show the user the ordered
   tasks with their levels in one short message, and start. Amend an allowlist
   only before Neon touches the file, with the reason in `tasks.md`.

## Step 1: Per task

1. **Claim.** A task's first round starts from a clean tree, checked in the
   same command: `[ -z "$(git status --porcelain)" ] && python3 .../neon_run.py ...`.
   Correction rounds run on top of Neon's uncommitted work.
2. **Brief.** Fill [neon-brief.md](references/neon-brief.md) into
   `$RUN_DIR/briefs/<task>-r1.md` and run the round. Keep the `conversation=` id.
3. **Verify, then review.** agy reports success with or without a diff.
   - The `NEON-RUN` line shows `exit=0`.
   - `git status --porcelain` is not empty. Empty: a failed round.
   - The scope check passes. Non-zero is a hard stop: report it to the user
     and leave the files and the allowlist as they are.
     ```bash
     python3 "$SKILL_DIR/scripts/check_scope.py" --repo "$REPO_ROOT" \
       --allowlist "$RUN_DIR/allowlists/<task>.txt"
     ```
   - Read `git diff`: every line of a small diff; the interfaces and risky
     seams of a large one. Look for, in order: a bug, a risk, a scaling
     problem, risky logic without a test, a slow path, code the task did not
     need. Back each finding with a concrete failing case.
   - Open the tests Neon says it wrote; confirm they exist and assert behaviour.
     Read the skipped count, not only `TEST SUCCEEDED`. A skip is allowed only
     for an OS or simulator step; a skip for our app's missing or misplaced
     UI is a hidden failure: open the screenshot at the skip and send it back
     (LRN-20261229-UITESTSKIPHIDBUG).
   - Findings go in `briefs/<task>-r<n>.md` with evidence, run with
     `--conversation <id>` at the level the escalation rule gives.
4. **Gate.** Run the task's test command yourself (the plan's full gate when
   the task names none). Red: back to step 3 with the output, as a failed
   round. Commit only on green.
5. **Commit.** Re-run the scope check, `git add` the task's paths by name, and
   commit `<type>: <imperative summary>` with a body: what changed, why and
   the gate evidence. Never name a model or agent in a commit: no Neon level,
   co-author, session or "generated with" lines (Cat's no-attribution rule).
   Levels go in `tasks.md` (step 7).
6. **Ledger.** Append the public surface this task created to `interfaces.md`
   from the committed source (signatures, types, routes, config keys, paths),
   tagged with task id and commit; or "no public interface changes".
7. **Close.** In `tasks.md`: commit hash, gate result, levels, conversation id.
   Tell the user one line of progress.

## Step 2: Finish

1. Run the full gate once more: all tests, the build, any lint the plan names.
2. `git fetch`, `git rebase origin/<base>`, rerun the gate if the rebase moved
   anything, then `git push -u origin <branch>` (never forced).
3. Open one PR against the plan's target: `gh pr create --base <target>`,
   `glab mr create --target-branch <target>`, or `<repo>/compare/<target>...<branch>`.
   Body: context, a table of task and commit, test evidence, out
   of scope, follow-ups.
4. Stay with the PR: each review finding becomes a correction round through
   the same loop, until it merges or the user takes it over. A committed task
   that later tasks built on turned out wrong gets fixed forward, as a new task.
5. Mark `run.md` complete with the final commit, gate evidence and PR URL, and
   report: tasks done or blocked, commits, levels, PR URL, anything deferred.

[walkthrough.md](references/walkthrough.md) traces a real two-task run.
