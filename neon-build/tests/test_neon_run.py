from __future__ import annotations

import contextlib
import io
import os
import shutil
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import neon_run  # noqa: E402


class BuildCommandTests(unittest.TestCase):
    def test_prompt_is_last_and_model_carries_level(self) -> None:
        for level in neon_run.LEVELS:
            cmd = neon_run.build_command(level, "do it", "/x.log", "30m", "abc")
            self.assertEqual(cmd[-2:], ["-p", "do it"])
            self.assertEqual(cmd[cmd.index("--model") + 1], f"gemini-4-neon-{level}")
            self.assertEqual(cmd[cmd.index("--conversation") + 1], "abc")
            self.assertIn("--sandbox", cmd)
            self.assertNotIn("--effort", cmd)  # agy rejects --effort that disagrees with the id

    def test_rejects_unknown_level_and_empty_prompt(self) -> None:
        with self.assertRaises(ValueError):
            neon_run.build_command("max", "x", "/x.log", "30m")
        with self.assertRaises(ValueError):
            neon_run.build_command("high", "  \n", "/x.log", "30m")


def make_db(path: Path, rows: list[bytes]) -> None:
    with sqlite3.connect(path) as con:
        con.execute("create table gen_metadata (idx integer primary key, data blob, size integer)")
        for i, blob in enumerate(rows):
            con.execute("insert into gen_metadata values (?, ?, 0)", (i, blob))


class ServedLevelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "c.db"
        make_db(self.db, [b"\x00gemini-4-neon-low\x12flash gemini-4-hydrogen-tiered-xhigh",
                          b"\x08gemini-4-neon-xhigh\x00"])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_reads_only_rows_after_index(self) -> None:
        self.assertEqual(neon_run.served_levels(self.db, -1), {"low", "xhigh"})
        self.assertEqual(neon_run.served_levels(self.db, 0), {"xhigh"})

    def test_missing_db_is_empty(self) -> None:
        self.assertEqual(neon_run.served_levels(Path(self.tmp.name) / "none.db", -1), set())

    def test_changed_db_format_is_empty_not_a_crash(self) -> None:
        other = Path(self.tmp.name) / "other.db"
        with sqlite3.connect(other) as con:
            con.execute("create table generations (id integer, payload text)")
        self.assertEqual(neon_run.served_levels(other, -1), set())
        (Path(self.tmp.name) / "junk.db").write_bytes(b"not sqlite")
        self.assertEqual(neon_run.served_levels(Path(self.tmp.name) / "junk.db", -1), set())

    def test_log_label_fallback(self) -> None:
        log = Path(self.tmp.name) / "a.log"
        log.write_text('x label="Gemini 4 Neon (XHigh)"\ny label="Gemini Neon (XHigh)"\n')
        self.assertEqual(neon_run.log_levels(log), {"xhigh"})


# A stand-in for agy. FAKE_* variables pick its behaviour; it writes the label
# line to --log-file, optional gen_metadata rows, and can commit to the repo.
FAKE_AGY = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sqlite3, subprocess, sys
    args = sys.argv[1:]
    env = os.environ
    label = env.get("FAKE_LABEL")
    if label:
        with open(args[args.index("--log-file") + 1], "a") as f:
            f.write(f'model label="Gemini 4 Neon ({label})"\\n')
    conv = env.get("FAKE_CONV", "conv-1")
    if env.get("FAKE_DB_LEVEL"):
        with sqlite3.connect(os.path.join(env["FAKE_CONV_DIR"], conv + ".db")) as con:
            con.execute("create table if not exists gen_metadata (idx integer primary key, data blob, size integer)")
            con.execute("insert into gen_metadata (data, size) values (?, 0)",
                        (("x gemini-4-neon-" + env["FAKE_DB_LEVEL"]).encode(),))
    if env.get("FAKE_COMMIT"):
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "neon"], check=True)
    if "FAKE_STDOUT" in env:
        sys.stdout.buffer.write(env["FAKE_STDOUT"].encode("utf-8", "surrogateescape"))
    else:
        json.dump({"status": env.get("FAKE_STATUS", "SUCCESS"), "response": "done",
                   "conversation_id": conv, "usage": {"thinking_tokens": 42}}, sys.stdout)
    sys.stderr.write(env.get("FAKE_STDERR", ""))
    sys.exit(int(env.get("FAKE_EXIT", "0")))
    """)


class MainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.bin = root / "bin"
        self.bin.mkdir()
        agy = self.bin / "agy"
        agy.write_text(FAKE_AGY)
        agy.chmod(0o755)
        self.conv_dir = root / "conversations"
        self.conv_dir.mkdir()
        self.repo = root / "repo"
        self.repo.mkdir()
        for args in (["init", "-q"], ["config", "user.email", "t@example.test"],
                     ["config", "user.name", "t"], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)
        self.brief = root / "brief.md"
        self.brief.write_text("Reply READY\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_main(self, *extra: str, path: str | None = None, **fake: str) -> tuple[int, str]:
        env = {"PATH": path if path is not None else f"{self.bin}{os.pathsep}{os.environ['PATH']}",
               "FAKE_CONV_DIR": str(self.conv_dir)}
        env.update({f"FAKE_{k.upper()}": v for k, v in fake.items()})
        argv = ["neon_run.py", *extra, str(self.brief), str(self.repo)]
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(neon_run, "CONVERSATIONS", self.conv_dir), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = neon_run.main()
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_success_read_from_conversation_db(self) -> None:
        code, out = self.run_main(db_level="high")
        self.assertEqual(code, 0)
        self.assertIn("served=high served_from=db", out)
        self.assertIn("exit=0 conversation=conv-1", out)
        self.assertIn("thinking_tokens=42", out)
        self.assertIn("NEON-RUN", (self.repo / ".git" / "neon-build" / "neon-runs.log").read_text())

    def test_success_from_log_label_when_db_format_changed(self) -> None:
        with sqlite3.connect(self.conv_dir / "conv-1.db") as con:
            con.execute("create table something_else (x integer)")
        code, out = self.run_main(label="High")
        self.assertEqual(code, 0)
        self.assertIn("served=high served_from=log", out)

    def test_model_menu_in_db_does_not_hide_the_served_level(self) -> None:
        make_db(self.conv_dir / "conv-1.db", [b"gemini-4-neon-high gemini-4-neon-xhigh gemini-4-neon-low"])
        code, out = self.run_main(label="High")
        self.assertEqual(code, 0, out)
        self.assertIn("served=high served_from=log", out)
        self.assertEqual(self.run_main(label="Low")[0], 3)

    def test_resume_reads_only_rows_from_this_round(self) -> None:
        make_db(self.conv_dir / "conv-1.db", [b"gemini-4-neon-low"])
        code, out = self.run_main("--thinking", "medium", "--conversation", "conv-1", db_level="medium")
        self.assertEqual(code, 0)
        self.assertIn("served=medium served_from=db", out)

    def test_other_level_served_is_3(self) -> None:
        code, out = self.run_main(db_level="low")
        self.assertEqual(code, 3)
        self.assertIn("served=low", out)

    def test_served_unknown_is_6(self) -> None:
        code, out = self.run_main()
        self.assertEqual(code, 6)
        self.assertIn("served=unknown served_from=none", out)

    def test_agy_failure_is_5_not_its_own_code(self) -> None:
        code, out = self.run_main(exit="3", label="High", stdout="", stderr="quota exhausted")
        self.assertEqual(code, 5)
        self.assertIn("agy_exit=3 exit=5", out)
        self.assertIn("quota exhausted", out)

    def test_agy_missing_is_5(self) -> None:
        git_only = Path(self.tmp.name) / "git-only"
        git_only.mkdir()
        (git_only / "git").symlink_to(shutil.which("git"))
        code, _ = self.run_main(path=str(git_only))
        self.assertEqual(code, 5)

    def test_unparsed_output_is_1(self) -> None:
        code, out = self.run_main(stdout="Error: model not available", label="High")
        self.assertEqual(code, 1)
        self.assertIn("status=UNPARSED", out)

    def test_json_that_is_not_an_object_is_1(self) -> None:
        code, out = self.run_main(stdout="[1, 2]", label="High")
        self.assertEqual(code, 1)
        self.assertIn("status=UNPARSED", out)

    def test_non_success_status_is_1(self) -> None:
        code, _ = self.run_main(status="ERROR", label="High")
        self.assertEqual(code, 1)

    def test_head_moved_is_4_and_overrides(self) -> None:
        code, out = self.run_main(commit="1", label="High")
        self.assertEqual(code, 4)
        self.assertIn("head=MOVED", out)

    def test_empty_brief_and_missing_brief_are_2(self) -> None:
        self.brief.write_text("  \n")
        self.assertEqual(self.run_main()[0], 2)
        self.brief.unlink()
        self.assertEqual(self.run_main()[0], 2)

    def test_odd_agy_output_still_writes_the_line(self) -> None:
        code, out = self.run_main(stdout='{"status": "SUCCESS", "usage": [], "response": "ok \udcff"}',
                                  label="High")
        self.assertEqual(code, 0)
        self.assertIn("thinking_tokens=None", out)

    def test_missing_workdir_is_2_not_5(self) -> None:
        self.repo = Path(self.tmp.name) / "no-such-dir"
        self.assertEqual(self.run_main(label="High")[0], 2)

    def test_dry_run_hides_prompt(self) -> None:
        code, out = self.run_main("--dry-run", "--thinking", "low")
        self.assertEqual(code, 0)
        self.assertIn("--model gemini-4-neon-low", out)
        self.assertIn("<prompt 12 bytes>", out)
        self.assertNotIn("READY", out)


if __name__ == "__main__":
    unittest.main()
