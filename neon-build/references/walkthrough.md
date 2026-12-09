# Walkthrough: a real two-task run (2026-12-04)

Recorded with neon-build 1.0, so the `NEON-RUN` lines below predate the
`served_from=` field; the output is otherwise unchanged.

A throwaway Python repo (`textkit`, pytest in `.venv`) with a local bare repo as
`origin`. Plan: T1 `slugify` basics (Thinking: medium), T2 accent folding, empty
input and `max_length` (Thinking: high). Gate: `.venv/bin/python -m pytest -q`.

**Preflight.** `agy --version` 1.5.24; `agy usage` showed Gemini weekly 84%,
five-hour 38%. Ready probe at medium:

```text
NEON-RUN model=gemini-4-neon-medium level=medium served=medium status=SUCCESS agy_exit=0 exit=0 ... secs=8
```

Branch `feat/slugify`; state in `.git/neon-build/runs/20261204T131655/` with
`allowlists/T1.txt` and `T2.txt`, both:

```text
textkit/slug.py
tests/test_slug.py
```

**T1.** Brief from `neon-brief.md` saved as `briefs/T1-r1.md`, then:

```bash
[ -z "$(git status --porcelain)" ] || exit 1
python3 "$SKILL_DIR/scripts/neon_run.py" --thinking medium "$RUN_DIR/briefs/T1-r1.md" "$REPO_ROOT"
```

```text
NEON-RUN model=gemini-4-neon-medium level=medium served=medium status=SUCCESS agy_exit=0 exit=0 conversation=0507bd48-... secs=28 thinking_tokens=912 head=unchanged
```

Orchestrator checks: `git status --porcelain` showed the two new files; scope
check passed; the diff was a one-line `re.sub(...).strip("-")` plus three tests
asserting the plan's examples. Gate: 5 passed. Commit `d8178ad`, body ends
`Neon level: r1 medium`. Ledger entry `def slugify(text: str) -> str`.

**T2.** Brief carried the T1 ledger entry and the current function body.

```text
NEON-RUN model=gemini-4-neon-high level=high served=high status=SUCCESS agy_exit=0 exit=0 conversation=fa620122-... secs=86 thinking_tokens=5957 head=unchanged
```

Review of the truncation logic: `slug.rfind("-", 0, max_length + 1)` can't
return 0 because the slug is stripped, and the hard cut can't end on `-`
because a hyphen inside the limit would have been found first. Tests covered
every plan bullet, including the hard cut and `max_length` equal to the full
length. Gate: 16 passed. Commit `aad99e8`, `Neon level: r1 high`.

No round failed, so no escalation happened. The escalation mechanics were probed
separately: a `low` conversation resumed with `--thinking medium
--conversation <id>` kept its context and logged `served=medium`.

**Finish.** Full gate 16 passed; `git pull --rebase` and `git push -u origin
feat/slugify` to the bare remote; one PR body written (task, commit, Neon
level table, test evidence, out of scope). No AI attribution anywhere.

```text
aad99e8 feat: fold accents, reject empty slugs, add max_length
d8178ad feat: add basic slugify helper
b8cd819 chore: initial textkit
```
