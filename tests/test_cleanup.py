"""在独立临时目录验证定时清理、归档回执、恢复和备份依赖。"""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

SRC = Path(__file__).resolve().parent
fixtures = runpy.run_path(str(SRC / "test_handoff.py"))


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.f = fixtures["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h = self.f.h
        self.now = int(time.time())
        self.root = self.f.home
        self.key = self.f.key
        self.cp = self.f.doc.parent / "checkpoints"
        self.db = self.root / "state_5.sqlite"
        self.h.STATE.mkdir(mode=0o700)

    def run_cleanup(self, now=None, dry=False, **kw):
        with self.h.locked():
            return self.h.cleanup(self.now if now is None else now, dry=dry, **kw)

    def fill(self, count=5):
        self.f.add("event_msg", type="task_started", turn_id="turn-one")
        self.h.hook(self.f.evt)
        results = []
        for i in range(count):
            body = self.f.body + str(i).encode()
            self.h.checkpoint(body)
            results.append(self.cp / (hashlib.sha256(body).hexdigest() + ".md"))
        return results

    def archive(self):
        self.fill()
        self.child = self.f.prepare_archive()
        self.h.archive_previous(self.key)
        self.h.archive_previous(self.key, "confirmed")
        state = self.h.load(self.key)
        self.now = state["archive_checked_at"]
        self.assertEqual(state["cleanup_due"], self.h.cleanup_dates(self.now))
        self.update_index()

    def update_index(self, archived=1, delay=0):
        con = sqlite3.connect(self.db)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY, archived, archived_at, updated_at)")
            con.execute("INSERT OR REPLACE INTO threads VALUES(?,?,?,?)",
                        (self.key, archived, self.now + delay, self.now + delay))
            con.commit()
        finally:
            con.close()

    def test_expiry_and_compaction(self):
        self.archive()
        project = self.f.root / "HANDOFF.md"
        project.write_bytes(b"own doc")
        first = self.now + 7 * self.h.DAY
        second = self.now + 30 * self.h.DAY
        original = self.h.load(self.key)
        self.assertEqual(self.run_cleanup(first - 1)["bytes"], 0)
        self.assertEqual(len(list(self.cp.iterdir())), 5)
        plan = self.run_cleanup(first, dry=True)
        self.assertEqual((plan["handoffs"], plan["checkpoints"]), (1, 5))
        self.assertEqual(self.h.load(self.key), original)
        self.assertTrue(self.f.doc.exists())
        done = self.run_cleanup(first)
        self.assertFalse(done["errors"])
        self.assertEqual(plan["bytes"], done["bytes"])
        self.assertFalse(self.f.doc.parent.exists())
        self.assertNotIn("checkpoint", self.h.load(self.key))
        self.assertEqual(self.run_cleanup(second - 1)["compacted"], 0)
        self.assertEqual(self.run_cleanup(second)["compacted"], 1)
        state = self.h.load(self.key)
        self.assertEqual(state["child"], self.child)
        self.assertEqual(state["phase"], "received")
        self.assertNotIn("stats", state)
        self.assertNotIn("root", state)
        self.assertEqual(self.h.segment_number(self.child, {"parent": self.key}), 2)
        self.assertIsNone(json.loads(self.f.tool("status", self.key).stdout)["rounds"])
        self.assertEqual(self.run_cleanup(second)["compacted"], 0)
        self.assertEqual(project.read_bytes(), b"own doc")
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key)

    def test_protect_old_project_and_unknown_files(self):
        self.archive()
        state = self.h.load(self.key)
        del state["cleanup_due"], state["storage"]
        self.h.store(self.key, state)
        project = self.f.root / "HANDOFF.md"
        self.f.doc.rename(project)
        extra = self.cp / "mine.md"
        extra.write_text("用户保留")
        self.assertEqual(self.run_cleanup(self.now + 31*self.h.DAY)["compacted"], 1)
        self.assertTrue(project.exists())
        self.assertTrue(extra.exists())

    def test_unconfirmed_unarchived_reopened_missing_or_wrong_child(self):
        self.archive()
        future = self.now + 40*self.h.DAY
        original = self.h.load(self.key)
        for bad in (dict(phase="claimed"), dict(phase="recovered"), dict(phase="recovering"),
                    dict(archive="issued"), dict(archive="unconfirmed"), dict(archive="skipped"),
                    dict(expected_child=str(uuid4())), dict(archive_checked_at=None),
                    dict(meter={"active_children": 1})):
            self.h.store(self.key, dict(original, **bad))
            self.assertEqual(self.run_cleanup(future)["bytes"], 0)
        self.h.store(self.key, original)
        self.update_index(0)
        self.assertEqual(self.run_cleanup(future)["bytes"], 0)
        self.update_index(delay=1)
        self.assertEqual(self.run_cleanup(future)["bytes"], 0)
        self.db.unlink()
        self.assertEqual(self.run_cleanup(future)["bytes"], 0)
        self.assertEqual(self.h.load(self.key), original)
        self.assertTrue(self.f.doc.exists())

    def test_completed_reused_digest_and_current_thread(self):
        paths = self.fill()
        self.h.checkpoint(self.f.body + b"0")
        self.f.add("event_msg", type="task_complete", turn_id="turn-one")
        self.assertEqual(self.run_cleanup(active=self.key)["checkpoints"], 0)
        self.assertEqual(self.run_cleanup()["checkpoints"], 2)
        self.assertEqual(set(self.cp.iterdir()), {paths[0], paths[3], paths[4]})
        state = self.h.load(self.key)
        self.assertEqual(self.h.recovery_data(self.key, state)[1], self.f.body + b"0")

    def test_nonterminal_or_interrupted(self):
        self.fill()
        self.assertEqual(self.run_cleanup()["bytes"], 0)
        self.f.add("event_msg", type="turn_aborted", turn_id="turn-one")
        self.assertEqual(self.run_cleanup()["bytes"], 0)
        self.f.add("event_msg", type="task_complete", turn_id="turn-one", error={"kind":"failure"})
        self.assertEqual(self.run_cleanup()["bytes"], 0)
        self.assertTrue(self.h.report(self.key)["can_recover"])
        self.f.add("event_msg", type="task_complete", turn_id="turn-one")
        original = self.h.load(self.key)
        for phase in ("requested", "ready", "skipped", "claimed", "recovering", "recovered"):
            self.h.store(self.key, dict(original, phase=phase))
            self.assertEqual(self.run_cleanup()["bytes"], 0)
        self.assertEqual(len(list(self.cp.iterdir())), 5)

    def test_tamper_and_links(self):
        self.archive()
        at = self.now + 35*self.h.DAY
        doc = self.f.doc
        outside = self.root / "user.md"
        original = doc.read_bytes()
        doc.rename(outside)
        doc.symlink_to(outside)
        self.assertTrue(self.run_cleanup(at)["errors"])
        doc.unlink()
        os.link(outside, doc)
        self.assertTrue(self.run_cleanup(at)["errors"])
        doc.unlink()
        doc.write_bytes(b"changed")
        self.assertTrue(self.run_cleanup(at)["errors"])
        doc.write_bytes(original)
        before = self.root / "other"
        self.cp.rename(before)
        self.cp.symlink_to(before)
        self.assertTrue(self.run_cleanup(at)["errors"])
        self.assertEqual(len(list(before.iterdir())), 5)
        self.assertEqual(outside.read_bytes(), original)
        self.assertTrue(doc.exists())

    def temp(self, name=".handoff-tmp-abcdefgh", age=86400):
        p = self.h.STATE / name
        p.write_bytes(b"temporary")
        p.chmod(0o600)
        os.utime(p, (self.now - age, self.now - age))
        return p

    def test_preview_pause_daily_and_temp_age(self):
        old = self.temp()
        young = self.temp(".handoff-tmp-abcde123", 86300)
        other = self.temp(".handoff-personal")
        self.assertIsNone(json.loads(self.f.tool("cleanup-status").stdout))
        self.assertEqual(json.loads(self.f.tool("cleanup-preview").stdout)["temporary"], 1)
        self.assertTrue(old.exists())
        self.f.tool("pause")
        self.h.hook(self.f.evt)
        self.assertTrue(self.run_cleanup()["paused"])
        self.assertFalse(self.h.CLEANUP_LOG.exists())
        self.f.tool("resume")
        with patch.object(self.h.time, "time", return_value=self.now):
            self.h.hook(dict(self.f.evt, tool_target_is_remote=True))
            self.assertTrue(old.exists())
            self.h.hook(self.f.evt)
            self.assertFalse(old.exists())
            self.assertTrue(young.exists())
            self.assertTrue(other.exists())
            self.assertEqual(json.loads(self.f.tool("cleanup-status").stdout)["temporary"], 1)
            self.temp()
            self.h.hook(self.f.evt)
            self.assertTrue(old.exists())
        with patch.object(self.h.time, "time", return_value=self.now+86400):
            self.h.hook(self.f.evt)
        self.assertFalse(old.exists())
        self.assertFalse(young.exists())

    def test_legacy_temp_requires_known_format(self):
        path = self.temp(".handoff-xyzabc12")
        path.write_text(json.dumps({"observed_turn": "turn", "stats": {}, "cwd": "project"}))
        os.utime(path, (self.now - 86400, self.now - 86400))
        other = self.temp(".handoff-personal")
        self.assertEqual(self.run_cleanup(self.now - 1)["temporary"], 0)
        self.assertEqual(self.run_cleanup(self.now)["temporary"], 1)
        self.assertFalse(path.exists())
        self.assertTrue(other.exists())

    def test_concurrent_hook_processes_only_one_daily_run(self):
        p = self.temp(age=86410)
        procs = [subprocess.Popen([sys.executable, "-IS", str(self.f.base/"handoff.py"), "hook"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True) for _ in range(4)]
        for proc in procs:
            proc.stdin.write(json.dumps(self.f.evt))
            proc.stdin.close()
        for proc in procs:
            with proc:
                self.assertEqual(proc.wait(timeout=10), 0)
                self.assertEqual(proc.stderr.read(), "")
                self.assertNotIn("systemMessage", json.loads(proc.stdout.read()))
        self.assertFalse(p.exists())
        self.assertEqual(json.loads(self.h.CLEANUP_LOG.read_bytes())["temporary"], 1)
        self.assertEqual(self.h.load(self.key)["events"], 4)

    def test_failure_preserves_handoff_prompt(self):
        (self.h.STATE / (str(uuid4())+".json")).write_text("{")
        result = self.f.trigger()
        self.assertIn("cleanup-status", result["systemMessage"])
        self.assertIn("stage", result["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(json.loads(self.h.CLEANUP_LOG.read_bytes())["errors"])

    def test_budget_cursor(self):
        keys = sorted(str(uuid4()) for _ in range(3))
        for key in keys:
            self.h.store(key, {})
        with patch.object(self.h.time, "monotonic", side_effect=[0, 1, 3]):
            result = self.run_cleanup()
        self.assertEqual(result["next_thread"], keys[1])
        with patch.object(self.h, "clean_thread") as mock:
            self.run_cleanup(start=keys[1])
        self.assertEqual([args.args[0] for args in mock.call_args_list], keys[1:] + keys[:1])

    def backups(self):
        base = self.f.base
        for name in ("README.md", "install.py"):
            shutil.copy(SRC.parent / name, base / name)
        root = self.root / "backups"
        root.mkdir()
        raw = root / "desktop-handoff-20260101-010101"
        raw.mkdir(mode=0o700)
        (raw / "config.toml").write_bytes(b"config")
        meta = {"programs":{n: hashlib.sha256((base/n).read_bytes()).hexdigest() for n in self.h.PROGRAMS},
                "command":shlex.join([sys.executable, "-IS", str(base/"handoff.py"), "hook"]),
                "original":{"config.toml":hashlib.sha256(b"config").hexdigest(), "hooks.json":None},
                "installed":{}, "backup":str(raw)}
        self.manifest = base / "installation.json"
        self.manifest.write_text(json.dumps(meta))
        folders = []
        for i in range(7):
            d = root / f"desktop-handoff-upgrade-2026010{i+1}-120000-abcde123"
            d.mkdir(mode=0o700)
            for name in self.h.PROGRAMS | {"installation.json"}:
                shutil.copy(base / name, d / name)
            folders.append(d)
        self.original = raw
        return folders

    def test_snapshots_preserve_restore_and_foreign(self):
        dirs = self.backups()
        (dirs[1] / "uninstall").mkdir()
        shutil.copy(self.original / "config.toml", dirs[1] / "uninstall")
        meta = json.loads(self.manifest.read_bytes())
        meta["backup"] = str(dirs[1] / "uninstall")
        self.manifest.write_text(json.dumps(meta))
        (dirs[0] / "my-file").touch()
        (dirs[5] / "open.js").unlink()
        self.assertEqual(self.run_cleanup(dry=True)["backups"], 2)
        self.assertTrue(all(p.exists() for p in dirs))
        result = self.run_cleanup()
        self.assertFalse(result["errors"])
        self.assertEqual(result["backups"], 2)
        self.assertTrue(self.original.is_dir())
        self.assertEqual([p.exists() for p in dirs], [True, True, False, False, True, True, True])
        self.assertTrue((dirs[0] / "my-file").exists())
        self.assertTrue((dirs[1] / "uninstall/config.toml").exists())

    def test_protect_old_incremental_dependency_and_valid_three(self):
        dirs = self.backups()
        for i in (0, 4, 5, 6):
            manifest = dirs[i] / "installation.json"
            meta = json.loads(manifest.read_bytes())
            meta["programs"]["open.js"] = hashlib.sha256(b"old script").hexdigest()
            manifest.write_text(json.dumps(meta))
            (dirs[i] / "open.js").write_bytes(b"old script" if i == 0 else b"corrupt")
        self.assertEqual(self.run_cleanup()["backups"], 0)
        self.assertTrue(all(p.exists() for p in dirs))
        (dirs[4] / "open.js").unlink()
        self.assertEqual(self.run_cleanup()["backups"], 1)
        self.assertFalse(dirs[1].exists())
        self.assertTrue(dirs[0].exists())

    def test_protect_backup_symlink_and_bad_restore(self):
        dirs = self.backups()
        p = dirs[0] / "open.js"
        p.unlink()
        p.symlink_to(self.f.base / "open.js")
        self.assertTrue(self.run_cleanup()["errors"])
        self.assertTrue(all(d.exists() for d in dirs))
        p.unlink()
        (self.original / "config.toml").write_bytes(b"changed")
        self.assertTrue(self.run_cleanup()["errors"])
        self.assertTrue(all(d.exists() for d in dirs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
