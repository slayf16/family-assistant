"""Приёмочный контракт CLI PIPE-001. Запуск из корня: python3 -m unittest discover -s pipeline/tests."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Фиксируем только настенные часы в отдельном процессе. Время таймаутов остаётся реальным.
CLOCK = """
import datetime, runpy, sys, time
from unittest.mock import patch
stamp = 1767312000 + int(sys.argv.pop(1))
class Clock(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(stamp, tz)
sys.argv.pop(0)
sys.path.insert(0, "pipeline")
with patch.object(datetime, "datetime", Clock), patch.object(time, "time", lambda: stamp):
    runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Metrics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()
        shutil.copy(ROOT / "AGENTS.md", self.root)
        for folder in (".codex", "pipeline"):
            shutil.copytree(ROOT / folder, self.root / folder,
                            ignore=shutil.ignore_patterns(".git", ".metrics", "dashboard.html", "__pycache__"))
        self.runs = self.root / ".metrics/runs"
        self.dashboard = self.root / "dashboard.html"

    def cli(self, *args, error=False, at=None):
        clock = [] if at is None else ["-c", CLOCK, str(at)]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = str(self.root.parent.resolve())
        result = subprocess.run([sys.executable, "-B", *clock, "pipeline/metrics.py", *args],
                                cwd=self.root, env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode != 0, error, f"{args}: {result.stderr}")
        return result.stdout

    def show(self, run="R"):
        data = json.loads(self.cli("show", run))
        self.assertEqual(data, json.loads((self.runs / f"{run}.json").read_text()))
        return data

    def test_ac01_ac06_separate_runs_and_report(self):
        self.cli("report")
        self.assertTrue(self.dashboard.read_text().strip())
        for mode in ("light", "standard", "full"):
            self.cli("start", mode, mode, "--task", "TEST-10")
            data = self.show(mode)
            self.assertEqual((data["run_id"], data["task_id"], data["mode"], data["status"]),
                             (mode, "TEST-10", mode, "running"))
            self.assertIsNone(data["finished_at"])
        self.assertEqual({p.stem for p in self.runs.glob("*.json")}, {"light", "standard", "full"})
        self.assertIn("TEST-10", self.dashboard.read_text())

    def test_ac02_overlap_wait_and_rework(self):
        self.cli("start", "R", "full", at=0)
        self.cli("begin", "R", "a", "coder", "--model", "example", "--effort", "high", at=0)
        self.cli("begin", "R", "b", "checks", at=2)
        self.cli("end", "R", "a", "failed", at=5)
        self.cli("begin", "R", "c", "coder", "--rework", at=5)
        self.cli("begin", "R", "w", "wait", at=6)
        self.cli("end", "R", "w", "ok", at=8)
        self.cli("end", "R", "b", "ok", at=9)
        self.cli("end", "R", "c", "ok", at=12)
        self.cli("event", "R", "pass", "accept_pass", at=12)
        self.cli("finish", "R", "completed", at=16)
        data = self.show()
        steps = {step["id"]: step for step in data["steps"]}
        self.assertEqual((steps["a"]["attempt"], steps["c"]["attempt"]), (1, 2))
        self.assertEqual(steps["a"]["role"], "coder")
        self.assertIn("example", json.dumps(steps["a"]))
        for stamp in (data["started_at"], data["finished_at"], data["events"][0]["at"],
                      steps["a"]["started_at"], steps["a"]["ended_at"]):
            self.assertEqual(datetime.fromisoformat(stamp).utcoffset(), timedelta(0))
        summary = data["summary"]
        self.assertEqual(summary["acceptance_s"], 10)
        self.assertEqual((summary["active_s"], summary["wait_s"], summary["rework_s"]), (14, 2, 5))

    def test_ac03_exclusive_tokens_and_first_pass(self):
        self.cli("start", "R", "standard")
        for step, role, count in (("a", "coder", "13"), ("b", "code_reviewer", "7")):
            self.cli("begin", "R", step, role)
            self.cli("end", "R", step, "ok", "--tokens", count)
        self.cli("event", "R", "one", "accept_pass")
        self.cli("finish", "R", "completed", "--tokens", "5", "--ac-total", "2", "--ac-passed", "2")
        data = self.show()
        self.assertEqual(data["status"], "completed")
        self.assertIs(data["summary"]["clean"], True)
        self.assertEqual(data["summary"]["tokens"], 25)

    def test_ac03_missing_measurements(self):
        self.cli("start", "R", "light")
        self.cli("begin", "R", "a", "coder")
        self.cli("end", "R", "a", "ok")
        self.cli("finish", "R", "completed", "--tokens", "0")
        data = self.show()
        self.assertIsNone(data["steps"][0]["tokens"])
        self.assertIsNone(data["summary"]["tokens"])
        self.assertIsNone(data["summary"]["clean"])

    def test_ac03_ac05_defect_once_and_failed_first_pass(self):
        self.cli("start", "R", "full")
        self.cli("event", "R", "d1", "defect")
        self.cli("event", "R", "d1", "defect")
        self.cli("event", "R", "first", "accept_fail")
        self.cli("event", "R", "second", "accept_pass")
        self.cli("finish", "R", "completed")
        data = self.show()
        self.assertEqual(len(data["events"]), 3)
        self.assertEqual(data["summary"]["defects"], 1)
        self.assertIs(data["summary"]["clean"], False)
        self.assertIsNone(data["summary"]["tokens"])

    def test_ac03_ac05_concurrent_events(self):
        self.cli("start", "R", "standard")
        ids = [f"help-{n}" for n in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: self.cli("event", "R", i, "intervention"), ids))
        self.cli("event", "R", "first", "accept_pass")
        self.cli("finish", "R", "completed")
        data = self.show()
        self.assertCountEqual([event["id"] for event in data["events"]], [*ids, "first"])
        self.assertEqual(data["summary"]["interventions"], len(ids))
        self.assertIs(data["summary"]["clean"], False)

    def test_ac04_ac05_snapshot_and_private_instructions(self):
        self.cli("start", "R", "light")
        original = self.show()["pipeline"]
        self.assertEqual(original["version"], (self.root / "pipeline/VERSION").read_text().strip())
        self.assertRegex(original["sha256"], r"^[0-9a-fA-F]{64}$")
        self.assertIsNone(original["git_sha"])
        self.assertIn("coder", json.dumps(original["profiles"]))
        marker = "FICTITIOUS_PRIVATE_MESSAGE"
        with (self.root / "AGENTS.md").open("a") as doc:
            doc.write(f"\n{marker}\n")
        self.cli("start", "S", "light")
        updated = self.show("S")["pipeline"]
        self.assertNotEqual(updated["sha256"], original["sha256"])
        config = self.root / ".codex/agents/coder.toml"
        config.write_text(config.read_text().replace("developer_instructions = '''",
                                                     f"developer_instructions = '''\n{marker}"))
        self.cli("start", "T", "light")
        self.assertNotEqual(self.show("T")["pipeline"]["sha256"], updated["sha256"])
        self.assertEqual(self.show()["pipeline"], original)
        for text in [self.cli("version"), self.dashboard.read_text(), *(p.read_text() for p in self.runs.glob("*.json"))]:
            self.assertNotIn(marker, text)

    def test_ac05_replay_and_conflict(self):
        for command, value, conflict in (
            ("start R", "standard", "full"),
            ("begin R dev", "coder", "analyst"),
            ("end R dev ok --tokens", "3", "7"),
            ("event R issue", "intervention", "defect"),
            ("finish R", "failed", "cancelled"),
        ):
            self.cli(*command.split(), value)
            before = self.show()
            self.cli(*command.split(), value)
            self.assertEqual(self.show(), before)
            self.cli(*command.split(), conflict, error=True)
            self.assertEqual(self.show(), before)

    def test_ac05_reject_bad_inputs_without_changes(self):
        self.cli("start", "R", "light")
        before = self.show()
        for args in (("start", "../escape", "light"), ("start", "кириллица", "light"),
                     ("event", "R", "../id", "mr"), ("event", "R", "x", "text"),
                     ("begin", "R", "y", "unknown"), ("event", "R", "log", "mr", "--text", "FAKE"),
                     ("finish", "R", "completed", "--tokens", "-1"),
                     ("finish", "R", "completed", "--ac-total", "1", "--ac-passed", "2")):
            with self.subTest(args=args):
                self.cli(*args, error=True)
                self.assertEqual(self.show(), before)
        self.assertEqual(list(self.runs.glob("*.json")), [self.runs / "R.json"])
        self.assertFalse((self.runs.parent / "escape.json").exists())

    def test_ac05_ac06_corrupt_file_isolated(self):
        self.cli("start", "HEALTHY_RUN", "full")
        broken = self.runs / "broken.json"
        broken.write_text('{"task_id":"DO_NOT_DISPLAY"')
        self.dashboard.unlink()
        self.cli("report")
        html = self.dashboard.read_text()
        self.assertIn("HEALTHY_RUN", html)
        self.assertNotIn("DO_NOT_DISPLAY", html)
        self.assertEqual(broken.read_text(), '{"task_id":"DO_NOT_DISPLAY"')

    def test_ac02_ac05_finish_requires_closed_steps(self):
        self.cli("start", "R", "standard")
        self.cli("begin", "R", "dev", "coder")
        before = self.show()
        self.cli("finish", "R", "completed", error=True)
        self.assertEqual(self.show(), before)
        self.cli("end", "R", "dev", "ok")
        self.cli("finish", "R", "completed")

    def test_ac04_ac05_invalid_snapshot_or_summary(self):
        self.cli("start", "HEALTHY_RUN", "light")
        self.cli("start", "R", "standard", "--task", "REJECTED_TASK")
        path = self.runs / "R.json"
        original = path.read_bytes()
        for field in ("files", "sha256", "summary"):
            data = json.loads(original)
            if field == "files":
                # Согласованный хеш пустого объекта изолирует проверку состава снимка.
                data["pipeline"].update(files={}, sha256=hashlib.sha256(b"{}").hexdigest())
            elif field == "sha256":
                data["pipeline"]["sha256"] = "0" * 64
            else:
                data["summary"]["unapproved"] = "FAKE"
            corrupted = json.dumps(data).encode()
            path.write_bytes(corrupted)
            with self.subTest(field=field, command="show"):
                self.cli("show", "R", error=True)
            with self.subTest(field=field, command="report"):
                self.cli("report")
                html = self.dashboard.read_text()
                self.assertIn("HEALTHY_RUN", html)
                self.assertNotIn("REJECTED_TASK", html)
                self.assertEqual(path.read_bytes(), corrupted)

    def test_ac05_ac06_replay_restores_report(self):
        self.cli("start", "R", "standard")
        event = ("event", "R", "RECOVER_EVENT", "intervention")
        self.cli(*event)
        path = self.runs / "R.json"
        saved = path.read_bytes()
        self.dashboard.unlink()
        self.cli(*event)
        self.assertEqual(path.read_bytes(), saved)
        self.assertTrue(self.dashboard.is_file())
        self.assertIn("RECOVER_EVENT", self.dashboard.read_text())

    def test_ac05_dashboard_temp_is_ignored(self):
        # os.replace вызывает аудит os.rename. Смотрим имя до атомарной замены.
        trace = """
import os, runpy, sys
def observe(event, args):
    if event == "os.rename" and os.path.basename(args[1]) == "dashboard.html":
        print(os.path.basename(args[0]))
sys.addaudithook(observe)
sys.argv = ["pipeline/metrics.py", "report"]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        output = subprocess.check_output([sys.executable, "-B", "-c", trace], cwd=self.root,
                                         text=True, timeout=15)
        self.assertIn("/dashboard.html.*.tmp", (ROOT / ".gitignore").read_text().splitlines())
        self.assertRegex(output.strip(), r"^dashboard\.html\..+\.tmp$")
