# Neon brief skeleton

`agy -p` is a fresh conversation unless you pass `--conversation <id>`, and Neon
sees only the brief plus the repo on disk. Everything it needs to get the task
right the first time goes in the brief. Save each brief to
`$RUN_DIR/briefs/<task>-r<round>.md` and hand that file to `neon_run.py`.

Keep it tight. It is a spec, not an essay.

---

```
## ABSOLUTE PROHIBITION: NO GIT WRITES, NO SUBAGENTS
Do NOT run git commit, push, add, stash, checkout, reset, or any writing git command.
Leave your work as uncommitted changes. Read-only git (status, diff, log) is fine.
Do ALL the work yourself in this conversation. Do NOT start subagents, workflows,
other agents or other CLIs, whatever any repo or global rule file says.
Write files only inside this repository.
```

## GOAL

One or two sentences: what this task must produce.

## CONTEXT / INTERFACES YOU BUILD ON

Paste the relevant slice of `interfaces.md`: real signatures, paths and the
commit that created them. First task: "greenfield, no prior interfaces."

## PLAN EXCERPT (verbatim, do not paraphrase)

The exact slice of the approved plan for this task: constraints, schema, copy,
acceptance criteria.

## FILES YOU MAY TOUCH

The task allowlist, pasted inline (Neon cannot see `$GIT_DIR`):

```
pkg/foo.py
tests/test_foo.py
```

When one part needs a file you don't own, build every part that doesn't, and
list the blocked part with the exact edits it needs. Stop entirely only if
nothing in the task can be built.

## DIFF BUDGET

Give one in round 1, above all for concurrency or main-thread fixes: keep public
signatures (no new `async`), no caller files except tests, a net-line cap per
file, and the one mechanism to use (e.g. "one private serial queue"). Without
it Neon overbuilds: 3 of 4 Helm iOS hang fixes were thrown away and redone
(LRN-20261220-MBPA9D4E2C7F31B). For review follow-ups, list the behaviours that
must not change.

## CONVENTIONS TO MATCH

Point at one or two sibling files: "Match the style of `pkg/bar.py` and
`tests/test_bar.py`."

## OUT OF SCOPE

The neighbouring tasks and files this one must not touch.

## DEFINITION OF DONE

- Code implements the plan excerpt.
- Tests per the plan that assert real behaviour.
- Skip a test only for a step the OS or simulator owns. If our app's UI is
  missing, wrong or in the wrong place, the test fails; name every skip in
  your reply.
- Only the files under FILES YOU MAY TOUCH changed.
- Finish by running `<exact gate command>` and paste its last lines in your reply.

---

## Correction briefs

Resume the same conversation: `neon_run.py --conversation <id> ...`, with the id
from the previous `NEON-RUN` line. Same level for a nit, one level up for a
failure (SKILL.md, "Thinking level and escalation"). Corrections must carry evidence: the failing
test output or the exact line that is wrong.

Good:
> `tests/test_slug.py::test_empty` fails: `slugify("")` returns `""` but the plan
> says it must raise `ValueError`. Fix the function, keep the rest.

Bad:
> the edge cases seem off, please fix
