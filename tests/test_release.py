"""候选版本的授权、告警、跨轮次约束和安装器合并回归。"""
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
fixtures = runpy.run_path(str(ROOT/"tests/test_handoff.py"))


class Release(unittest.TestCase):
    def setUp(self):
        self.f = fixtures["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h, self.key = self.f.h, self.f.key

    def test_invalid_config(self):
        raw = (ROOT/"examples/config.toml").read_bytes()
        parse = self.h.SETTINGS["parse"]
        for old, bad in [(b"max_rounds = 78", b"max_rounds = false"),
                         (b"enabled = false", b"enabled = 1"), (b'history_mode = "keep"', b'history_mode = "archive"'),
                         (b"= 30", b"= 1"), (b"[40, 55]", b"[55, 40]"), (b"show_progress", b"typo")]:
            with self.assertRaises(ValueError):
                parse(raw.replace(old,bad))

    def test_safe_defaults_and_language(self):
        (self.f.base/"config.toml").write_bytes((ROOT/"examples/config.toml").read_bytes())
        self.f.add("token_usage_record", usage={"total_tokens": 200000})
        body = json.dumps(self.f.evt).encode()
        result = self.f.tool("hook",body=body)
        msg = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Automatic creation is off",msg)
        self.assertNotIn("stage ",msg)
        self.assertFalse(self.h.load(self.key).get("phase"))
        self.assertFalse(self.h.CLEANUP_LOG.exists())
        self.assertNotEqual(self.f.tool("stage",body=self.f.body,check=False).returncode,0)

    def test_disable_features(self):
        self.h.OPTIONS["history_mode"] = "keep"
        self.h.DISPLAY["show_progress"] = False
        self.h.CFG["checkpoint"]["enabled"] = False
        msg = self.f.trigger()["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("普通最终回复", msg)
        with self.assertRaises(self.h.Refuse):
            self.h.checkpoint(self.f.body)
        self.h.stage(self.f.body)
        prompt = self.f.claim()["prompt"]
        self.assertNotIn("archive-check", prompt)
        self.assertEqual(self.h.load(self.key)["archive"],"disabled")

    def test_persistent_needs_consent(self):
        self.h.OPTIONS["persistent_effort"] = "stop"
        self.f.add("turn_context", effort="persistent")
        self.f.trigger()
        self.h.stage(self.f.body)
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        self.assertEqual(self.h.load(self.key)["phase"],"ready")

    def test_skip_reason_and_reopen(self):
        self.f.trigger()
        self.assertNotEqual(self.f.tool("skip",check=False).returncode,0)
        self.assertNotEqual(self.f.tool("skip","other",check=False).returncode,0)
        self.f.tool("skip","completed")
        self.assertEqual(self.h.hook(self.f.evt),{})
        self.assertIn("stage", self.h.hook(self.f.evt)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.h.load(self.key)["trigger_reason"],"review")

    def test_pause_does_not_renew_authority(self):
        self.f.trigger()
        old = self.h.load(self.key)["request_id"]
        self.f.tool("skip","paused")
        self.assertEqual(self.h.hook(self.f.evt),{})
        self.h.hook(dict(self.f.evt,turn_id="other"))
        with self.assertRaises(self.h.Refuse):
            self.h.stage(self.f.body,old)
        state = self.h.load(self.key)
        self.h.stage(self.f.body,state["request_id"])
        with self.assertRaises(self.h.Refuse):
            self.h.claim("same-model",str(self.f.root), old)

    def test_pre_guard_excludes_exec_and_wait(self):
        self.f.trigger()
        event = dict(self.f.evt,hook_event_name="PreToolUse",tool_name="apply_patch")
        self.assertEqual(self.h.hook(event),{})
        self.h.OPTIONS["pre_tool_guard"] = True
        for name in ("exec","functions.exec","wait_agent","exec_command","read_thread","unknown"):
            self.assertEqual(self.h.hook(dict(event,tool_name=name)),{})
        for name in ("spawn_agent","apply_patch"):
            value = self.h.hook(dict(event,tool_name=name))["hookSpecificOutput"]
            self.assertEqual(value["permissionDecision"],"deny")
        self.assertEqual(self.h.load(self.key)["pre_denied"], 2)
        self.assertEqual(self.h.hook(dict(event,turn_id="new")),{})

    def test_custom_limits_and_checkpoint(self):
        cfg = (ROOT/"examples/auto.zh-CN.toml").read_text().replace("78","7").replace("65","5").replace("[40, 55]","[2, 4]")
        (self.f.base/"config.toml").write_text(cfg)
        body = json.dumps(self.f.evt).encode()
        for n in range(1,8):
            self.f.record(self.f.log,self.key,str(n))
            out = json.loads(self.f.tool("hook",body=body).stdout)["hookSpecificOutput"]["additionalContext"]
            if n == 2:
                self.assertIn("checkpoint 2",out)
                self.f.tool("checkpoint","2",body=self.f.body)
        self.assertIn("7/7",out)
        self.assertIn(" stage ",out)


class Merge(unittest.TestCase):
    def setUp(self):
        self.api = runpy.run_path(str(ROOT/"install.py"))

    def test_toml_merge(self):
        key = "test:0:0"
        raw = b'[hooks.state."test:0:0"]\ntrusted_hash = "ours"\n# user\nenabled = true\n[other]\nx = 1\n'
        restore = self.api["remove_trust"]
        changed = restore(raw,{key:"ours"},{key:None})
        self.assertEqual(changed,raw.replace(b'trusted_hash = "ours"',b""))
        self.assertIn(b'"prior"',restore(raw,{key:"ours"},{key:"prior"}))
        with self.assertRaises(RuntimeError):
            restore(raw,{key:"foreign"},{key:None})

    def test_never_remove_extra_hooks(self):
        transform = self.api["hook_bytes"]
        raw = b'{"hooks":{"Stop":[{"hooks":[{"command":"another"}]}]}}'
        updated = transform(raw,[],["Stop"])
        self.assertEqual(json.loads(transform(updated,["Stop"],[])),json.loads(raw))
        with self.assertRaises(RuntimeError):
            transform(raw,["Stop"],[])

    def test_concurrent_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve()/"file"
            p.write_bytes(b"one")
            with self.assertRaises(RuntimeError):
                with self.api["writes"]() as put:
                    put(p,b"one",b"two")
                    p.write_bytes(b"other")
                    put(p,b"two",b"three")
            self.assertEqual(p.read_bytes(),b"other")


if __name__ == "__main__":
    unittest.main(verbosity=2)
