"""模拟进程中断、旧记录、重复操作与人工更改。所有测试只使用临时安装和合成编号。"""
import contextlib
import json
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
fixtures = runpy.run_path(str(ROOT / "tests/test_group.py"))
Desktop, GROUP = fixtures["Desktop"], fixtures["GROUP"]
migrate = runpy.run_path(str(ROOT / "src/migration.py"))["migrate"]
install = runpy.run_path(str(ROOT / "install.py"))


class Stability(unittest.TestCase):
    def setUp(self):
        self.f = fixtures["FIXTURES"]["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h, self.old, self.child = self.f.h, self.f.key, str(uuid4())
        self.event = dict(self.f.evt, hook_event_name="UserPromptSubmit", turn_id="new-turn")

    def claim(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.job = self.f.claim()
        self.attempt = self.job["attempt"]
        self.ticket = self.h.load(self.old)["ticket"]

    def wait(self):
        with patch.dict(os.environ, CODEX_THREAD_ID=self.child), patch.object(
                self.h.time, "monotonic", side_effect=[0, 31]):
            with self.assertRaisesRegex(self.h.Refuse, "recheck"):
                self.h.receive(self.old, self.ticket)

    def test_unsent_release_invalidates_old_code(self):
        self.claim()
        request = self.h.load(self.old)["request_id"]
        self.h.release()
        self.assertNotIn("ticket", self.h.load(self.old))
        self.assertNotEqual(request, self.h.load(self.old)["request_id"])
        self.assertIn("claim-v3", self.h.show_open())
        self.f.claim()
        with self.assertRaises(self.h.Refuse):
            self.h.delivery_step("dispatch", self.attempt, "high")

    def test_new_prompt_after_unsent_crash(self):
        self.claim()
        self.assertEqual(self.h.hook(self.f.evt), {})
        self.assertIn("stage", self.h.hook(self.event)["hookSpecificOutput"]["additionalContext"])
        state = self.h.load(self.old)
        self.assertEqual(state["phase"], "requested")
        self.assertNotIn("ticket", state)
        with self.assertRaises(self.h.Refuse):
            self.h.delivery_step("dispatch", self.attempt, "high")

    def test_unknown_is_never_reissued(self):
        self.claim()
        self.f.dispatch()
        self.assertIn("禁止重建", self.h.hook(self.event)["systemMessage"])
        for action in (self.f.dispatch, self.h.release, self.f.claim, self.h.show_open):
            with self.assertRaises(self.h.Refuse):
                action()
        self.assertEqual(self.h.diagnose()[0]["delivery"], "unknown")
        self.assertNotIn(self.ticket, json.dumps(self.h.diagnose()))
        self.assertNotIn(self.attempt, self.f.tool("status", self.old).stdout.decode())

    def test_created_wrong_id_cannot_bind(self):
        self.claim()
        self.f.dispatch()
        self.h.delivery_step("created", self.attempt, self.child)
        self.assertEqual(self.h.diagnose()[0]["candidate"], self.child)
        for wrong in (self.old, str(uuid4())):
            with self.assertRaises(self.h.Refuse):
                self.h.delivery_step("bind", self.attempt, wrong)
            with self.assertRaises(self.h.Refuse):
                self.h.verification(wrong)
        with self.assertRaises(self.h.Refuse):
            self.h.release()

    def test_timeout_then_recheck(self):
        self.claim()
        self.f.dispatch()
        self.wait()
        self.assertEqual(self.h.load(self.old)["waiting_child"], self.child)
        self.h.delivery_step("created", self.attempt, self.child)
        self.h.delivery_step("bind", self.attempt, self.child)
        with patch.dict(os.environ, CODEX_THREAD_ID=str(uuid4())):
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.old)
        with patch.dict(os.environ, CODEX_THREAD_ID=self.child):
            self.assertIn(self.f.body, self.f.tool("recheck", self.old, key=self.child).stdout)
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.old)

    def test_wait_config_and_invalid_ticket(self):
        self.claim()
        self.f.dispatch()
        self.h.OPTIONS["bind_timeout_seconds"] = 57
        with patch.dict(os.environ, CODEX_THREAD_ID=self.child):
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.old, "wrong")
            self.assertNotIn("waiting_child", self.h.load(self.old))
            with patch.object(self.h.time, "monotonic", side_effect=[0, 32, 58]), patch.object(
                    self.h.time, "sleep") as sleep:
                with self.assertRaises(self.h.Refuse):
                    self.h.receive(self.old, self.ticket)
                sleep.assert_called_once()

    def test_late_verification_cannot_archive(self):
        self.claim()
        self.f.dispatch()
        with self.assertRaises(self.h.Refuse):
            self.h.verified_bind(self.attempt, self.child)
        self.wait()
        code = self.h.verification(self.child)
        self.assertIn("read_thread", code)
        self.assertNotIn("create_thread", code)
        self.assertNotIn("__PROOF__", code)
        self.h.verified_bind(self.attempt, self.child)
        with patch.dict(os.environ, CODEX_THREAD_ID=self.child):
            self.h.receive(self.old)
            with self.assertRaises(self.h.Refuse):
                self.h.archive_previous(self.old)

    def test_old_claim_cannot_be_released(self):
        state = migrate(dict(phase="claimed", expected_child=None), "keep")
        self.assertEqual(state["delivery"], "unknown")
        self.assertTrue(state["legacy_claim"])
        self.assertEqual(migrate(dict(phase="claimed", expected_child=self.child), "group")["delivery"], "bound")
        self.assertEqual(migrate(state, "keep"), state)

    def test_legacy_pending_requires_new_summary(self):
        for phase in ("ready", "requested"):
            self.f.trigger()
            path = self.h.STATE / (self.old + ".json")
            state = self.h.load(self.old)
            state.update(phase=phase)
            for k in ("schema_version", "request_id", "history_mode", "observed_turn"):
                state.pop(k, None)
            raw = json.dumps(state)
            path.write_text(raw)
            self.assertEqual(self.h.load(self.old)["phase"], "review_required")
            self.assertEqual(path.read_text(), raw)
            with self.assertRaises(self.h.Refuse):
                self.h.show_open()
            self.h.hook(self.event)
            state = self.h.load(self.old)
            self.assertEqual(state["trigger_reason"], "review")
            with self.assertRaises(self.h.Refuse):
                self.f.stage(self.f.body)
            self.f.stage(self.f.body, state["request_id"])

    def test_policy_change_requires_review(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        old = self.h.load(self.old)["request_id"]
        self.h.OPTIONS["history_mode"] = "group"
        self.assertEqual(self.h.diagnose()[0]["phase"], "review_required")
        self.h.hook(self.f.evt)
        state = self.h.load(self.old)
        self.assertNotEqual(state["request_id"], old)
        self.assertEqual(state["phase"], "requested")
        self.f.stage(self.f.body, state["request_id"], "升级   记录")
        self.assertEqual(self.h.load(self.old)["topic"], "升级 记录")

    def test_upgrade_preflight_never_rewrites_state(self):
        self.claim()
        self.f.dispatch()
        folder = self.h.STATE
        legacy = folder / (str(uuid4()) + ".json")
        legacy.write_text('{"phase":"ready"}')
        cfg = (self.f.base / "config.toml").read_bytes()
        plan = install["preflight"]
        with patch.dict(plan.__globals__, TARGET=self.f.base):
            self.assertEqual(plan(cfg)["states"]["review_required"], 1)
            self.assertFalse(plan(cfg)["blocked"])
            self.assertTrue(plan(None, remove=True)["blocked"])
            self.assertEqual(legacy.read_text(), '{"phase":"ready"}')
            legacy.write_text('{"schema_version":999}')
            with self.assertRaises(ValueError):
                plan(cfg)

    def test_legacy_config_and_rejection(self):
        raw = (ROOT / "examples/config.toml").read_bytes()
        parse = self.h.SETTINGS["parse"]
        old = raw.replace(b"bind_timeout_seconds = 30", b"").replace(b"config_version = 1", b"")
        self.assertEqual(parse(old)["handoff"]["bind_timeout_seconds"], 30)
        for bad in (b"0", b"301", b"true"):
            with self.assertRaises(ValueError):
                parse(raw.replace(b"seconds = 30", b"seconds = " + bad))
        for rule in ('[projects."relative"]\nmax_rounds=80', '[projects."/demo"]\nauto_create=true',
                     '[projects."/demo"]\nmax_rounds=3', '[projects."/demo"]\nparallel_max_rounds=false'):
            with self.assertRaises(ValueError):
                parse(raw + ("\n" + rule).encode())
        with self.assertRaises(ValueError):
            parse(raw.replace(b"config_version = 1", b"config_version = 2"))

    def test_project_limits_follow_original_root(self):
        path = self.f.base / "config.toml"
        path.write_text(path.read_text() + f'\n[projects."{self.f.root}"]\nmax_rounds=8\nparallel_max_rounds=6\nmax_context_tokens=6000\n')
        self.f.record(self.f.log, self.old, "new", 6300)
        out = self.f.tool("hook", body=json.dumps(self.f.evt).encode())
        self.assertIn("1/8", out.stdout.decode())
        self.assertEqual(self.h.load(self.old)["phase"], "requested")
        self.h.CFG = self.h.SETTINGS["load_config"](path)
        self.h.select_limits(dict(root=str(self.f.root), cwd="elsewhere"))
        self.assertEqual(self.h.TOKENS, 6000)
        self.h.select_limits(dict(root=str(self.f.root / "child")))
        self.assertEqual(self.h.TOKENS, 180000)

    def test_history_reuse_retains_both_edges(self):
        first = self.f.prepare_archive()
        self.assertEqual(self.h.hook(self.f.evt), {})
        self.assertIn("stage", self.h.hook(self.event)["hookSpecificOutput"]["additionalContext"])
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.old)
        os.environ["CODEX_THREAD_ID"] = self.old
        self.f.stage(self.f.body + b"next", self.h.load(self.old)["request_id"])
        self.f.claim()
        second = self.f.bind()
        with patch.dict(os.environ, CODEX_THREAD_ID=second):
            self.h.receive(self.old, self.h.load(self.old)["ticket"])
        rows = self.h.chain(first)
        self.assertEqual([r["thread"] for r in rows], [self.old, first, second])
        self.assertEqual([r["depth"] for r in rows], [0, 1, 1])
        self.assertEqual(next((self.f.doc.parent / "summaries").glob("*.md")).read_bytes(), self.f.body)
        self.assertIn(first, self.h.tree(rows))
        page = self.h.dashboard(rows)
        self.assertIn("<meter", page)
        self.assertIn("—", page)
        for private in (str(self.f.root), "真实摘要", "https://", "<script"):
            self.assertNotIn(private, page)
        self.assertEqual(json.loads(self.f.tool("chain", first, "--json").stdout), rows)

    def test_broken_chain_and_loop(self):
        self.f.trigger()
        self.h.store(self.old, dict(parent=self.child))
        with self.assertRaises(self.h.Refuse):
            self.h.chain(self.old)
        self.h.store(self.child, dict(parent=self.old))
        with self.assertRaises(self.h.Refuse):
            self.h.chain(self.old)

    def test_english_refusal(self):
        (self.f.base / "config.toml").write_bytes((ROOT / "examples/config.toml").read_bytes())
        result = self.f.tool("show-open", check=False)
        self.assertIn(b"Creation code unavailable", result.stderr)

    def test_no_old_script_dispatch(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        result = self.f.tool("claim", "same-model", str(self.f.root), self.h.load(self.old)["request_id"], check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.h.load(self.old)["phase"], "ready")


if __name__ == "__main__":
    unittest.main(verbosity=2)
