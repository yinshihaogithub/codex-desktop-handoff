"""以临时 CODEX_HOME 和合成事件验证，无需模型和网络。"""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.base = self.home / "desktop-handoff"
        self.base.mkdir(mode=0o700)
        settings = (REPO / "examples/auto.zh-CN.toml").read_text()
        settings = settings.replace('[cleanup]\nenabled = false', '[cleanup]\nenabled = true')
        (self.base / "config.toml").write_text(settings.replace('persistent_effort = "stop"', 'persistent_effort = "ultra"'))
        for f in (p.name for p in SRC.iterdir() if p.suffix in (".py", ".js")):
            shutil.copy(SRC / f, self.base / f)
        spec = importlib.util.spec_from_file_location("handoff", self.base / "handoff.py")
        h = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(h)
        self.h = h = h.runtime
        self.cfg = self.home / "config.toml"
        self.cfg.write_text('model_provider="custom"\n[model_providers.custom]\nbase_url="https://example.org/v1"\nwire_api="responses"\n')
        self.root = self.home / "测试项目 空格"
        self.root.mkdir()
        self.key = str(uuid4())
        self.doc = self.base / "state" / self.key / "HANDOFF.md"
        env = patch.dict(os.environ, {"CODEX_THREAD_ID": self.key})
        env.start()
        self.addCleanup(env.stop)
        self.log = self.home / "sessions" / ("rollout-" + self.key + ".jsonl")
        self.log.parent.mkdir()
        self.meta = dict(id=self.key, cwd=str(self.root), originator="Codex Desktop",
                         source="vscode", thread_source="user", model_provider="custom")
        self.add("session_meta", **self.meta)
        self.evt = dict(hook_event_name="PostToolUse", session_id=self.key, model="same-model",
                        turn_id="turn-one", transcript_path=str(self.log))
        self.body = ("\n".join("## " + s + "\n真实摘要。" for s in h.SECTIONS) + "\n").encode()

    def add(self, event, **data):
        with self.log.open("ab") as f:
            f.write((json.dumps(dict(type=event, payload=data)) + "\n").encode())

    def trigger(self):
        self.add("token_usage_record", usage={"total_tokens": 180000})
        return self.h.hook(self.evt)

    recap = "DONE | 模拟开发\nCHECKED | 尚未验证\nNEXT | 执行回归\n\n".encode()

    def stage(self, body, *args):
        return self.h.stage(self.recap + body, *args, recap=True)

    def claim(self):
        return self.h.claim("same-model", str(self.root), self.h.load(self.h.current()).get("request_id", "legacy"))

    def dispatch(self):
        state = self.h.load(self.h.current())
        effort = state.get("effort") or "high"
        self.h.delivery_step("dispatch", state["attempt"], "ultra" if effort == "persistent" else effort)
        return state["attempt"]

    def bind(self):
        child = str(uuid4())
        attempt = self.dispatch()
        self.h.delivery_step("created", attempt, child)
        self.h.delivery_step("bind", attempt, child)
        return child

    def record(self, path, thread, name, tokens=12000, session=None):
        payload = dict(session_id=session or self.key, thread_id=thread,
                       response_id=name, usage=dict(total_tokens=tokens))
        with path.open("a") as f:
            f.write(json.dumps(dict(type="token_usage_record",payload=payload))+"\n")

    def make_child(self):
        thread = str(uuid4())
        path = self.log.parent / ("rollout-" + thread + ".jsonl")
        meta = dict(self.meta, id=thread, session_id=self.key, parent_thread_id=self.key,
                    thread_source="subagent", source={"subagent": {}})
        path.write_text(json.dumps(dict(type="session_meta",payload=meta))+"\n")
        return thread, path

    def split_log(self, thread, stamp="12-50-25", **overrides):
        path = self.log.parent / f"rollout-2026-12-28T{stamp}-{thread}_{uuid4()}.jsonl"
        meta = dict(self.meta, id=thread, session_id=self.key)
        if thread != self.key:
            meta.update(thread_source="subagent", parent_thread_id=self.key, source={"subagent": {}})
        meta.update(overrides)
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n")
        return path

    def make_index(self, paths, edges):
        with contextlib.closing(sqlite3.connect(self.home / "state_5.sqlite")) as conn:
            conn.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT)")
            conn.execute("CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT)")
            conn.executemany("INSERT INTO threads VALUES (?,?)", [(k, str(v)) for k,v in paths.items()])
            conn.executemany("INSERT INTO thread_spawn_edges VALUES (?,?)", edges)
            conn.commit()

    def test_split_after_aborted_turn_and_incremental_refresh(self):
        self.h.hook(dict(self.evt, hook_event_name="UserPromptSubmit"))
        self.log = self.split_log(self.key)
        self.evt.update(transcript_path=str(self.log), turn_id="second")
        self.make_index({self.key: self.log}, [])
        self.record(self.log, self.key, "a", 12345)
        result = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("主 1 · 子 0 ｜ 上下文 12K", result)
        self.assertEqual(self.h.load(self.key)["events"], 2)
        self.assertEqual(self.h.session_files(self.key)[self.key], self.log)
        prior = self.h.load(self.key)
        self.record(self.log, self.key, "b", 23000)
        state = self.h.load(self.key)
        self.h.refresh_status(self.key, state)
        self.assertEqual(self.h.totals(state), (2, 2, 0))
        self.assertFalse(state.get("snapshot_stale"))
        self.assertEqual(self.h.load(self.key), prior)
        self.assertIn("主 2 · 子 0", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.h.hook(self.evt), {})

    def test_multisegment_main_and_child_cold_start(self):
        self.log.unlink()  # 此用例仅构造两个主分段和两个子分段。
        previous = self.split_log(self.key, "12-40-01")
        with previous.open("a") as f:
            f.write(json.dumps(dict(type="turn_context", payload=dict(effort="low"))) + "\n")
        self.record(previous, self.key, "shared")
        self.record(previous, self.key, "earlier", 210000)
        self.log = self.split_log(self.key)
        self.evt.update(transcript_path=str(self.log))
        self.add("turn_context", effort="ultra")
        self.record(self.log, self.key, "shared")
        self.record(self.log, self.key, "latest", 17000)
        child, old = self.make_child()
        new = self.split_log(child)
        self.record(old, child, "shared")
        self.record(old, child, "a")
        self.record(new, child, "a")
        self.record(new, child, "b", 220000)
        self.make_index({self.key: self.log, child: new}, [(self.key, child)])
        state = {"segment": 2}
        self.h.refresh_status(self.key, state)
        self.assertEqual(self.h.totals(state), (5, 3, 2))
        self.assertEqual(state["stats"]["tokens"], 17000)
        self.assertEqual(state["effort"], "ultra")
        self.assertEqual(len(state["meter"]["segments"]), 3)
        self.record(old, child, "c")
        self.record(previous, self.key, "b")
        self.h.refresh_status(self.key, state)
        self.assertEqual(self.h.totals(state), (6, 4, 2))
        self.assertEqual(state["stats"]["tokens"], 17000)
        self.assertEqual(state["effort"], "ultra")
        self.assertNotIn("phase", state)

    def test_split_child_notice_and_main_threshold(self):
        self.log = self.split_log(self.key)
        self.evt.update(transcript_path=str(self.log))
        self.record(self.log, self.key, "main")
        self.h.hook(self.evt)
        saved = self.h.load(self.key)
        thread = str(uuid4())
        path = self.split_log(thread)
        for i in range(81):
            self.record(path, thread, str(i))
        sub = dict(self.evt, transcript_path=str(path), session_id=thread, agent_id=thread)
        for event in (sub, dict(self.evt, transcript_path=str(path))):
            context = self.h.hook(event)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("立即收尾", context)
            self.assertNotIn("stage", context)
        self.assertEqual(self.h.hook(dict(sub, session_id=str(uuid4()))), {})
        self.assertEqual(self.h.load(self.key), saved)
        self.assertFalse(self.h.load(thread))
        text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("82/78 次", text)
        self.assertIn("stage", text)
        self.assertEqual(self.h.hook(self.evt), {})

    def test_split_strict_filename_and_directory(self):
        log = self.split_log(self.key)
        self.record(log, self.key, "a")
        other = str(uuid4())
        for name in (f"rollout-{other}_{self.key}.jsonl", f"rollout-{self.key}_short.jsonl",
                     f"rollout-{self.key}_{other}_extra.jsonl", f"rollout-{self.key}X{other}.jsonl",
                     f"prefix-{self.key}.jsonl", f"rollout-{self.key}_{other}.jsonl.bak"):
            with self.subTest(name=name), self.assertRaises(self.h.Refuse):
                path = log.with_name(name)
                shutil.copy(log, path)
                self.h.hook(dict(self.evt, transcript_path=str(path)))
        outside = self.root / log.name
        shutil.copy(log, outside)
        link = log.with_name(f"rollout-{self.key}_{other}.jsonl")
        link.symlink_to(outside)
        for path in (outside, link):
            with self.assertRaises(self.h.Refuse):
                self.h.hook(dict(self.evt, transcript_path=str(path)))
        with self.assertRaises(self.h.Refuse):
            self.h.hook(dict(self.evt, transcript_path=str(log), session_id=log.stem.split("_")[-1]))
        self.assertFalse(self.h.load(self.key))

    def test_split_rejects_invalid_metadata_and_foreign_usage(self):
        for overrides in (dict(id=str(uuid4())), dict(session_id=str(uuid4())),
                          dict(thread_source="agent_created_thread"), dict(source="cli"),
                          dict(originator="other"), dict(parent_thread_id=str(uuid4()))):
            path = self.split_log(self.key, **overrides)
            with self.assertRaises(self.h.Refuse):
                self.h.hook(dict(self.evt, transcript_path=str(path)))
        missing = self.split_log(self.key)
        missing.write_bytes(self.log.read_bytes())
        with self.assertRaises(self.h.Refuse):
            self.h.hook(dict(self.evt, transcript_path=str(missing)))
        other = self.split_log(self.key, cwd=str(self.home))
        self.record(other, self.key, "different-project")
        self.log = self.split_log(self.key)
        self.evt.update(transcript_path=str(self.log))
        self.record(self.log, self.key, "valid", 15000)
        self.record(self.log, str(uuid4()), "foreign-thread", 200000)
        self.record(self.log, self.key, "foreign-session", 200000, session=str(uuid4()))
        self.add("token_usage_record", response_id="no-ids", usage=dict(total_tokens=200000))
        output = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("主 1 · 子 0 ｜ 上下文 15K", output)

    def test_no_index_nested_archive_orphans_and_cycles(self):
        ids = [str(uuid4()) for _ in range(5)]
        archive = self.home / "archived_sessions"
        archive.mkdir()
        for i, parent in enumerate((self.key, ids[0], str(uuid4()), ids[4], ids[3])):
            path = self.split_log(ids[i], parent_thread_id=parent)
            self.record(path, ids[i], str(i))
            if i == 0:
                path.rename(archive / path.name)
        self.record(self.log, self.key, "main")
        self.h.hook(self.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (3, 1, 2))

    def test_index_excludes_wrong_parent_and_unlinked_child(self):
        child, first = self.make_child()
        other, unlinked = self.make_child()
        nested = str(uuid4())
        wrong = self.split_log(nested, parent_thread_id=self.key)
        self.make_index({self.key: self.log, child: first, nested: wrong},
                        [(self.key, child), (child, nested)])
        for thread, path in ((child, first), (other, unlinked), (nested, wrong)):
            self.record(path, thread, thread)
        self.record(self.log, self.key, "main")
        self.h.hook(self.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (2, 1, 1))
        self.assertEqual(set(self.h.session_files(self.key)), {self.key, child})

    def test_index_preferred_even_when_another_filename_is_later(self):
        active = self.split_log(self.key, "12-51-01")
        newer = self.split_log(self.key, "13-42-00")
        self.record(active, self.key, "main", 24300)
        self.record(newer, self.key, "main", 250000)
        self.make_index({self.key: active}, [])
        state = {"segment": 1, "snapshot_stale": True}
        self.h.refresh_status(self.key, state)
        self.assertEqual(state["stats"]["tokens"], 24300)
        self.assertEqual(self.h.totals(state), (1, 1, 0))
        self.assertFalse(state.get("snapshot_stale"))

    def test_legacy_header_and_split_history(self):
        self.record(self.log, self.key, "before", 200000)
        active = self.split_log(self.key)
        self.record(active, self.key, "after", 12000)
        state = {"segment": 1}
        self.h.refresh_status(self.key, state)
        self.assertEqual(self.h.totals(state), (2, 2, 0))
        self.assertEqual(state["stats"]["tokens"], 12000)

    def test_unindexed_refresh_respects_registered_cwd(self):
        current = self.split_log(self.key, "12-00-01")
        self.record(current, self.key, "valid", 1000)
        self.h.hook(dict(self.evt, transcript_path=str(current)))
        other = self.split_log(self.key, "12-30-00", cwd=str(self.home))
        self.record(other, self.key, "unrelated", 205000)
        state = self.h.load(self.key)
        self.h.refresh_status(self.key, state)
        self.assertEqual(state["cwd"], str(self.root))
        self.assertEqual(self.h.totals(state), (1, 1, 0))
        self.assertEqual(state["stats"]["tokens"], 1000)
        with self.assertRaises(self.h.Refuse):
            self.h.hook(dict(self.evt, transcript_path=str(other)))
        current.unlink()
        self.log.unlink()
        self.h.refresh_status(self.key, state)
        self.assertTrue(state["snapshot_stale"])

    def test_legacy_meter_rebuilt_from_verified_edges_once(self):
        child = str(uuid4())
        wrong = self.split_log(child, parent_thread_id=str(uuid4()))
        self.make_index({self.key: self.log, child: wrong}, [(self.key, child)])
        self.record(self.log, self.key, "main")
        self.record(wrong, child, "not-ours")
        self.h.hook(self.evt)
        state = self.h.load(self.key)
        state["meter"] = {"ids": {str(i):False for i in range(77)}, "children": {child:{}}}
        state.update(events=12, segment=4)
        self.h.store(self.key, state)
        self.h.hook(self.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (1, 1, 0))
        self.assertEqual((state["events"],state["segment"]), (13, 4))
        self.assertNotIn("phase",state)
        self.assertIn("segments",state["meter"])
        self.assertNotIn("children",state["meter"])

    def test_session_usage_and_format(self):
        thread, path = self.make_child()
        self.add("turn_context",effort="persistent")
        self.add("response_item", type="message", role="assistant")
        self.add("response_item", type="custom_tool_call", call_id="c")
        self.record(self.log, self.key, "first", 24567)
        self.record(path, thread, "first")
        self.record(path, thread, "sensitive-response-id", 220000)
        self.record(path, thread, "sensitive-response-id")
        self.record(path, thread, "foreign",session=str(uuid4()))
        self.record(path, self.key, "wrong-thread")
        snap = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("\n\n`🟢 第 1 段会话 ｜ 2/78 次 ｜ 主 1 · 子 1 ｜ 上下文 24K/180K`",snap)
        state = self.h.load(self.key)
        self.assertEqual(state["effort"],"persistent")
        self.assertNotIn("sensitive-response-id", json.dumps(state))
        self.assertEqual(self.h.hook(self.evt), {})
        self.record(path, thread, "third")
        self.assertIn("主 1 · 子 2", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        path.unlink()
        self.assertEqual(self.h.hook(self.evt), {})
        self.assertEqual(self.h.totals(self.h.load(self.key)),(3,1,2))

    def lifecycle(self, path, event):
        with path.open("a") as f:
            f.write(json.dumps(dict(type="event_msg", payload=dict(type=event))) + "\n")

    def test_live_parallel_limits_and_child_warning(self):
        child, path = self.make_child()
        self.lifecycle(path, "task_started")
        sub = dict(self.evt, agent_id=child, session_id=child, transcript_path=str(path))
        self.record(self.log, self.key, "main")
        for count in range(2, 66):
            self.record(path, child, f"child-{count}")
            if count not in (49, 50, 54, 55, 59, 60, 64, 65):
                continue
            text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
            self.assertIn(f"{count}/65 次", text)
            self.assertIn("timeout_ms=20000" if count < 50 else "timeout_ms=10000", text)
            self.assertIn("🟢" if count < 50 else "🟡" if count < 55 else "🟠" if count < 60
                          else "🔴" if count < 65 else "🔄", text)
            self.assertEqual("停止派发" in text, count >= 50)
            self.assertEqual("只收集" in text, count >= 60)
            self.assertEqual(" stage " in text, count >= 65)
            prior = self.h.load(self.key)
            notice = self.h.hook(sub)
            self.assertEqual(bool(notice), count >= 55)
            self.assertEqual(self.h.load(self.key), prior)
            self.assertFalse(self.h.load(child))
        self.assertEqual(self.h.load(self.key)["phase"], "requested")

    def test_completion_and_abort_restore_solo_limit(self):
        child, path = self.make_child()
        second, other = self.make_child()
        for p in (path, other):
            self.lifecycle(p, "task_started")
        for n in range(64):
            self.record(path, child, str(n))
        self.h.hook(self.evt)
        self.assertEqual(self.h.active_children(self.h.load(self.key)), 2)
        self.lifecycle(path, "task_complete")
        self.h.hook(self.evt)
        self.assertEqual(self.h.active_children(self.h.load(self.key)), 1)
        self.lifecycle(other, "turn_aborted")
        self.assertIn("64/78 次", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        self.record(self.log, self.key, "main")
        self.assertIn("65/78 次", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("phase", self.h.load(self.key))
        self.lifecycle(other, "task_started")
        self.assertIn("65/65 次", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        self.lifecycle(other, "task_complete")
        follow = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("交接尚未写入", follow)
        self.assertIn("65/65 次", follow)
        self.assertEqual(self.h.hook(self.evt), {})
        old = self.h.load(self.key)["request_id"]
        self.assertIn("65/78 次", self.h.hook(dict(self.evt,turn_id="new"))["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.h.load(self.key)["trigger_reason"], "review")
        self.assertNotEqual(self.h.load(self.key)["request_id"], old)
        with self.assertRaises(self.h.Refuse):
            self.stage(self.body)
        self.stage(self.body, self.h.load(self.key)["request_id"])
        with self.assertRaises(self.h.Refuse):
            self.h.claim("same-model", str(self.root), old)

    def test_legacy_cursor_reads_lifecycle_once(self):
        child, path = self.make_child()
        self.lifecycle(path, "task_started")
        self.record(path, child, "child")
        self.h.hook(self.evt)
        state = self.h.load(self.key)
        for cursor in state["meter"]["segments"].values():
            cursor.pop("running")
        state["meter"].pop("active_children")
        self.h.store(self.key, state)
        self.h.hook(self.evt)
        self.assertEqual(self.h.active_children(self.h.load(self.key)), 1)
        archive = self.home / "archived_sessions"
        archive.mkdir()
        path.rename(archive / path.name)
        self.h.hook(self.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.active_children(state), 0)
        self.assertEqual(self.h.totals(state), (1, 0, 1))

    def test_finished_split_and_orphan_dont_lower_limit(self):
        child, old = self.make_child()
        self.lifecycle(old, "task_started")
        self.record(old, child, "verified")
        current = self.split_log(child)
        self.lifecycle(current, "task_complete")
        orphan = self.split_log(str(uuid4()), parent_thread_id=str(uuid4()))
        self.lifecycle(orphan, "task_started")
        self.h.hook(self.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.active_children(state), 0)
        self.assertEqual(self.h.rounds_limit(state), 78)

    def test_dispatch_aborted_prompts_bounded_and_ready(self):
        self.trigger()
        self.assertEqual(self.h.hook(self.evt), {})
        for n in range(4):
            self.add("response_item", type="custom_tool_call_output", output="aborted before dispatch")
            result = self.h.hook(self.evt)
            self.assertEqual(bool(result), n < 2)
            if result:
                self.assertIn("交接尚未写入", result["hookSpecificOutput"]["additionalContext"])
            self.assertEqual(self.h.hook(self.evt), {})
        self.assertEqual(self.h.load(self.key)["reminders"], 2)
        self.assertFalse(self.doc.exists())
        js = self.stage(self.body)
        state = self.h.load(self.key)
        self.assertEqual(self.h.show_open(), js)
        self.assertEqual(self.h.load(self.key), state)
        result = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("不要重写", result)
        self.assertNotIn(" stage ", result)
        self.assertEqual(self.h.hook(self.evt), {})
        stop = dict(self.evt, hook_event_name="Stop")
        self.assertIn("不要重写", self.h.hook(stop)["reason"])
        self.assertEqual(self.h.hook(stop), {})
        self.claim()
        self.assertEqual(self.h.hook(self.evt), {})
        with self.assertRaises(self.h.Refuse):
            self.h.show_open()
        with self.assertRaises(self.h.Refuse):
            self.claim()

    def test_reminder_interval_and_no_reissue_after_skip(self):
        for i in range(78):
            self.record(self.log, self.key, str(i))
        self.h.hook(self.evt)
        for n in range(1, 11):
            self.record(self.log, self.key, "extra"+str(n))
            self.assertEqual(bool(self.h.hook(self.evt)), n in (3, 6, 9))
        self.stage(self.body)
        subprocess.run([sys.executable, "-IS", str(self.base / "handoff.py"), "skip", "completed"],
                       check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(self.h.hook(self.evt), {})
        self.assertEqual(self.h.hook(dict(self.evt,hook_event_name="Stop")), {})
        with self.assertRaises(self.h.Refuse):
            self.h.show_open()

    def test_ready_readback_checks_and_context_trigger(self):
        child, path = self.make_child()
        self.lifecycle(path, "task_started")
        self.assertIn("stage", self.trigger()["hookSpecificOutput"]["additionalContext"])
        with self.assertRaises(self.h.Refuse):
            self.h.show_open()
        self.stage(self.body)
        flag = self.base / "PAUSED"
        flag.touch()
        self.assertEqual(self.h.hook(self.evt), {})
        with self.assertRaises(self.h.Refuse):
            self.h.show_open()
        flag.unlink()
        self.doc.write_text("new file")
        with self.assertRaises(self.h.Refuse):
            self.h.show_open()
        with self.assertRaises(self.h.Refuse):
            self.claim()

    def test_agent_and_wait_bound(self):
        child,path = self.make_child()
        self.record(self.log, self.key, "main")
        for n in range(59):
            self.record(path, child, str(n))
        text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("10 秒",text)
        self.assertIn("🟡",text)
        sub = dict(self.evt,agent_id=child,session_id=child,transcript_path=str(path))
        self.assertIn("立即收尾", self.h.hook(sub)["hookSpecificOutput"]["additionalContext"])
        for n in range(59,69):
            self.record(path, child, str(n))
        text = self.h.hook(sub)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("立即收尾",text)
        self.assertNotIn("stage",text)
        self.assertFalse(self.h.load(child))
        self.assertIn("停止派发", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        for n in range(69,77):
            self.record(path, child, str(n))
        self.assertNotIn("stage", self.h.hook(sub)["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("phase",self.h.load(self.key))
        text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("78/78 次",text)
        self.assertIn("stage",text)
        self.assertEqual(self.h.hook(self.evt),{})

    def test_old_cursor_upgrade_and_submit(self):
        self.record(self.log,self.key,"main")
        child,path = self.make_child()
        for i in range(77):
            self.record(path,child,str(i))
        st = self.log.stat()
        with self.h.locked():
            self.h.store(self.key,dict(segment=5,events=9,stats=dict(file=[st.st_dev,st.st_ino],
                offset=st.st_size,calls=15,messages=3,tokens=15,recent=[])))
        out = self.h.hook(dict(self.evt,hook_event_name="UserPromptSubmit"))["hookSpecificOutput"]
        self.assertIn("第 5 段会话 ｜ 78/78 次",out["additionalContext"])
        self.assertIn("stage",out["additionalContext"])
        self.assertEqual(self.h.load(self.key)["events"],10)

    def test_truncated_child_and_cross_session(self):
        child,path=self.make_child()
        self.record(self.log,self.key,"one")
        self.record(path,child,"two")
        raw=path.read_bytes()
        path.write_bytes(raw[:-2])
        self.assertIn("主 1 · 子 0",self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        path.write_bytes(raw)
        self.assertIn("主 1 · 子 1",self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        other,unrelated=self.make_child()
        unrelated.write_text(unrelated.read_text().replace(self.key,str(uuid4())))
        self.record(unrelated,other,"forged")
        self.assertEqual(self.h.hook(self.evt),{})
        archived=self.home/"archived_sessions"
        archived.mkdir()
        path=path.rename(archived/path.name)
        self.record(path,child,"three")
        self.assertIn("主 1 · 子 2",self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])

    def test_threshold_and_duplicates(self):
        for n in range(76):
            self.add("response_item", type="custom_tool_call", call_id=str(n))
            self.add("response_item", type="custom_tool_call_output", call_id=str(n))
        self.add("response_item", type="message", role="assistant")
        self.add("response_item", type="message", role="user")
        self.add("response_item", type="function_call", call_id="1")
        self.add("event_msg", type="token_count", info={"last_token_usage":{"total_tokens":179999},
                                                       "total_token_usage":{"total_tokens":900000}})
        self.assertIn("77/78 轮", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.h.hook(self.evt), {})
        self.add("response_item", type="function_call", call_id="new")
        result = self.h.hook(self.evt)["hookSpecificOutput"]
        self.assertIn("78 次", result["additionalContext"])
        self.assertEqual(self.h.hook(self.evt), {})
        stop = dict(self.evt, hook_event_name="Stop")
        self.assertEqual(self.h.hook(stop)["decision"], "block")
        self.assertEqual(self.h.hook(stop), {})
        self.assertEqual(self.h.hook(dict(stop, stop_hook_active=True)), {})

    def test_progress_thresholds(self):
        for n, color in [(0,"🟢"),(59,"🟢"),(60,"🟡"),(69,"🟡"),(70,"🔴"),(77,"🔴"),(78,"🔄")]:
            line = self.h.progress(dict(segment=3, stats=dict(calls=n, tokens=107999)))
            self.assertEqual(line, f"{color} 第 3 段会话 ｜ {n}/78 轮（估算） ｜ 上下文 107K/180K")
        self.assertTrue(self.h.progress(dict(segment=2, stats=dict(tokens=180000))).startswith("🔄"))

    def test_progress_plain_turn(self):
        submit = dict(self.evt, hook_event_name="UserPromptSubmit")
        first = self.h.hook(submit)["hookSpecificOutput"]
        self.assertEqual(first["hookEventName"], "UserPromptSubmit")
        self.assertIn("待统计", first["additionalContext"])
        self.add("response_item", type="message", role="assistant")
        self.add("token_usage_record", usage={"total_tokens": 18050})
        self.assertEqual(self.h.hook(dict(self.evt, hook_event_name="Stop")), {})
        next_evt = self.h.hook(dict(submit, turn_id="next"))["hookSpecificOutput"]
        self.assertIn("1/78 轮（估算） ｜ 上下文 18K/180K", next_evt["additionalContext"])
        self.assertNotIn("phase", self.h.load(self.key))
        self.assertEqual(self.h.hook(dict(submit, agent_id="child")), {})

    def test_progress_legacy_chain(self):
        parent = str(uuid4())
        with self.h.locked():
            self.h.store(parent, {"parent": str(uuid4())})
            self.h.store(self.key, {"parent": parent})
        self.assertIn("第 3 段会话", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        self.trigger()
        self.stage(self.body)
        self.assertEqual(self.claim()["next_segment"],4)
        key = self.bind()
        os.environ["CODEX_THREAD_ID"] = key
        self.h.receive(self.key, self.h.load(self.key)["ticket"])
        self.assertEqual(self.h.load(key)["segment"],4)
        self.assertNotIn("stats", self.h.load(key))

    def test_token_bound_and_partial_row(self):
        self.add("token_usage_record", usage={"total_tokens": 179999}, thread_token_usage={"total_tokens":900000})
        self.add("token_usage_record", thread_id=str(uuid4()), usage={"total_tokens": 200000})
        with self.log.open("ab") as f:
            f.write(b'{"type":"event_msg","payload":{"type":"token_count","info":')
        self.assertIn("179K/180K", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])
        with self.log.open("ab") as f:
            f.write(b'{"last_token_usage":{"total_tokens":180000}}}}\n')
        self.assertIn("180000", self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"])

    def test_stop_only_once(self):
        self.evt.update(hook_event_name="Stop", stop_hook_active=True)
        self.assertEqual(self.trigger(), {})
        self.evt.update(stop_hook_active=False)
        self.assertIn("stage", self.h.hook(self.evt)["reason"])
        self.assertEqual(self.h.hook(self.evt), {})

    def test_filter(self):
        for k, v in (("agent_type","default"),("agent_id","sub"),("tool_target_is_remote",True),
                     ("transcript_path",None),("hook_event_name","SessionStart")):
            self.assertEqual(self.h.hook(dict(self.evt, **{k:v})), {})
        for k, v in (("originator","codex_cli_rs"),("source","cli"),("thread_source","subagent"),
                     ("parent_thread_id",str(uuid4())),("id",str(uuid4()))):
            self.log.write_text("")
            self.add("session_meta", **dict(self.meta, **{k:v}))
            with self.assertRaises(self.h.Refuse):
                self.trigger()
        self.assertFalse(self.h.load(self.key))

    def test_provider_independent_full_handoff(self):
        cases = (
            ("openai", ""),
            ("custom", self.cfg.read_text()),
            ("local", 'model_provider="local"\n[model_providers.local]\nbase_url="http://127.0.0.1:9000/v1"\n'),
            ("project-specific", 'model_provider="different-default"\n'),
            (None, None),
        )
        for provider, config in cases:
            with self.subTest(provider=provider):
                if config is None:
                    self.cfg.unlink(missing_ok=True)
                else:
                    self.cfg.write_text(config)
                key = str(uuid4())
                os.environ["CODEX_THREAD_ID"] = key
                self.log = self.log.parent / ("rollout-" + key + ".jsonl")
                meta = dict(self.meta, id=key, model_provider=provider)
                if provider is None:
                    del meta["model_provider"]
                self.add("session_meta", **meta)
                self.evt.update(session_id=key, transcript_path=str(self.log))
                self.assertIn("hookSpecificOutput", self.trigger())
                self.stage(self.body)
                self.assertEqual(self.claim()["model"], "same-model")
                os.environ["CODEX_THREAD_ID"] = self.bind()
                self.assertIn(self.body.decode(), self.h.receive(key, self.h.load(key)["ticket"]))
                self.assertEqual(self.h.load(key)["phase"], "received")

    def test_missing_model_still_blocks_claim(self):
        self.evt.pop("model")
        self.trigger()
        self.stage(self.body)
        with self.assertRaises(self.h.Refuse):
            self.claim()

    def test_origin_mismatch_does_not_consume_claim(self):
        self.trigger()
        self.stage(self.body)
        for model, cwd in (("other", str(self.root)), ("same-model", "/different")):
            with self.assertRaises(self.h.Refuse):
                self.h.claim(model, cwd, self.h.load(self.key)["request_id"])
            self.assertEqual(self.h.load(self.key)["phase"], "ready")
        self.assertIn("prompt", self.claim())

    def test_bind_and_receive_only_once(self):
        self.trigger()
        self.stage(self.body)
        self.claim()
        ticket = self.h.load(self.key)["ticket"]
        with self.assertRaises(self.h.Refuse):
            self.h.delivery_step("created", self.h.load(self.key)["attempt"], self.key)
        child = self.bind()
        with self.assertRaises(self.h.Refuse):
            self.bind()
        with patch.dict(os.environ, {"CODEX_THREAD_ID": str(uuid4())}):
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.key, ticket)
        os.environ["CODEX_THREAD_ID"] = child
        flag = self.base / "PAUSED"
        flag.touch()
        with self.assertRaises(self.h.Refuse):
            self.h.receive(self.key, ticket)
        self.assertFalse(self.h.load(child))
        flag.unlink()
        self.h.receive(self.key, ticket)
        self.assertNotIn("ticket", self.h.load(self.key))
        with self.assertRaises(self.h.Refuse):
            self.h.receive(self.key, ticket)

    def test_receive_waits_for_creation_result(self):
        self.trigger()
        self.stage(self.body)
        self.claim()
        child = str(uuid4())
        attempt = self.dispatch()
        ticket = self.h.load(self.key)["ticket"]
        def bind_after_delay(_):
            with patch.dict(os.environ, {"CODEX_THREAD_ID": self.key}):
                self.h.delivery_step("created", attempt, child)
                self.h.delivery_step("bind", attempt, child)
        os.environ["CODEX_THREAD_ID"] = child
        with patch.object(self.h.time, "sleep", side_effect=bind_after_delay) as delay:
            self.assertIn(self.body.decode(), self.h.receive(self.key, ticket))
            delay.assert_called_once()

    def test_receive_requires_creation_result(self):
        self.trigger()
        self.stage(self.body)
        self.claim()
        self.dispatch()
        os.environ["CODEX_THREAD_ID"] = str(uuid4())
        with patch.object(self.h.time, "monotonic", side_effect=[0, 31]):
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.key, self.h.load(self.key)["ticket"])
        self.assertNotIn("child", self.h.load(self.key))
        self.assertFalse(self.h.load(self.h.current()))

    def test_no_early_write_or_sensitive_doc(self):
        with self.assertRaises(self.h.Refuse):
            self.stage(self.body)
        self.trigger()
        for content in (b"", self.body[:-16], self.body + b"\n-----BEGIN PRIVATE KEY-----",
                        self.body + b"\nAuthorization: Bearer " + b"x" * 20,
                        self.body + b"\npassword=" + b"x" * 13, self.body + b"X"*33000,
                        self.body.replace("真实摘要。".encode(), b""), self.body+b"\n## extra\nmore"):
            with self.assertRaises((self.h.Refuse, ValueError)):
                self.stage(content)
        self.assertFalse(self.doc.exists())

    def test_round_trip(self):
        self.doc.parent.mkdir(parents=True, mode=0o700)
        self.doc.parent.parent.chmod(0o700)
        self.doc.write_text("previous")
        self.trigger()
        js = self.stage(self.body)
        self.assertIn("mcp__codex_app__create_thread", js)
        self.assertNotIn("__COMMAND__", js)
        self.assertIn(" bind ", js)
        self.assertEqual(self.doc.read_bytes(), self.body)
        self.assertEqual(self.doc.stat().st_mode & 0o777, 0o600)
        job = self.claim()
        self.assertEqual(job["model"], "same-model")
        self.assertTrue(job["prompt"].startswith("**[上段总结]"))
        self.assertIn("阅读 HANDOFF.md 继续执行", job["prompt"])
        self.assertNotIn("真实摘要", job["prompt"])
        self.assertEqual(self.h.hook(dict(self.evt, hook_event_name="Stop")), {})
        with self.assertRaises(self.h.Refuse):
            self.claim()
        ticket = self.h.load(self.key)["ticket"]
        with self.assertRaises(self.h.Refuse):
            self.h.receive(self.key, ticket)
        child = self.bind()
        os.environ["CODEX_THREAD_ID"] = child
        with self.assertRaises(self.h.Refuse):
            self.h.receive(self.key, "wrong")
        self.assertIn(self.body.decode(), self.h.receive(self.key, ticket))
        self.assertEqual(self.h.load(self.key)["child"], child)
        self.assertEqual(self.h.load(child)["root"], str(self.root))
        os.environ["CODEX_THREAD_ID"] = str(uuid4())
        with self.assertRaises(self.h.Refuse):
            self.h.receive(self.key, ticket)

    def prepare_archive(self):
        self.trigger()
        self.stage(self.body)
        job = self.claim()
        self.assertIn("mcp__codex_app__set_thread_archived", job["prompt"])
        self.assertNotIn("__SOURCE__", job["prompt"])
        self.assertNotIn("__COMMAND__", job["prompt"])
        child = self.bind()
        os.environ["CODEX_THREAD_ID"] = child
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key)
        self.h.receive(self.key, self.h.load(self.key)["ticket"])
        return child

    def test_archive_current_pair_once(self):
        child = self.prepare_archive()
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(child)
        with patch.dict(os.environ, {"CODEX_THREAD_ID":str(uuid4())}):
            with self.assertRaises(self.h.Refuse):
                self.h.archive_previous(self.key)
        self.assertEqual(self.h.archive_previous(self.key),
                         {"old": self.key, "child": child, "turn": self.evt["turn_id"]})
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key)
        self.h.archive_previous(self.key, "confirmed")
        self.assertEqual(self.h.load(self.key)["archive"], "confirmed")
        self.assertEqual(self.h.load(self.key)["phase"], "received")
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key, "skipped")

    def test_archive_excludes_earlier_handoffs(self):
        self.prepare_archive()
        old = self.h.load(self.key)
        del old["archive"]
        self.h.store(self.key, old)
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key)

    def test_archive_blocks_pause_or_changed_doc(self):
        self.prepare_archive()
        flag = self.base / "PAUSED"
        flag.touch()
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key)
        flag.unlink()
        self.doc.write_text("different")
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key)

    def test_recheck_after_wait(self):
        self.prepare_archive()
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key, recheck=True)
        ref = self.h.archive_previous(self.key)
        self.assertEqual(self.h.archive_previous(self.key, recheck=True), ref)
        flag = self.base / "PAUSED"
        flag.touch()
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key, recheck=True)
        flag.unlink()
        self.doc.write_text("changed while waiting")
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key, recheck=True)
        self.h.archive_previous(self.key, "skipped")
        self.doc.write_bytes(self.body)
        with self.assertRaises(self.h.Refuse):
            self.h.archive_previous(self.key, recheck=True)

    def test_archive_requires_creation_record(self):
        self.prepare_archive()
        parent = self.h.load(self.key)
        for expected in (str(uuid4()), None):
            if expected:
                parent["expected_child"] = expected
            else:
                del parent["expected_child"]
            self.h.store(self.key, parent)
            with self.assertRaises(self.h.Refuse):
                self.h.archive_previous(self.key)

    def test_concurrent_archive(self):
        self.prepare_archive()
        cmd = [sys.executable, "-IS", str(self.base / "handoff.py"), "archive-check", self.key]
        procs = [subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(5)]
        self.assertEqual(sorted(p.wait(timeout=8) for p in procs), [0, 1, 1, 1, 1])

    def test_concurrent_claim(self):
        self.trigger()
        self.stage(self.body)
        cmd = [sys.executable, "-IS", str(self.base / "handoff.py"), "claim-v3", "same-model", str(self.root), self.h.load(self.key)["request_id"]]
        procs = [subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(5)]
        self.assertEqual(sorted(p.wait(timeout=8) for p in procs), [0,1,1,1,1])

    def test_desktop_created_thread_requires_receipt(self):
        self.trigger()
        self.stage(self.body)
        self.claim()
        child = self.bind()
        os.environ["CODEX_THREAD_ID"] = child
        self.log = self.log.parent / ("rollout-" + child + ".jsonl")
        self.add("session_meta", **dict(self.meta, id=child, cwd=str(self.home),
                                       thread_source="agent_created_thread"))
        self.evt.update(session_id=child, transcript_path=str(self.log))
        with self.assertRaises(self.h.Refuse):
            self.trigger()
        self.h.receive(self.key, self.h.load(self.key)["ticket"])
        self.assertIn("hookSpecificOutput", self.h.hook(self.evt))
        self.assertEqual(self.h.load(child)["root"], str(self.root))
        self.assertEqual(self.h.load(child)["cwd"], str(self.home))
        self.stage(self.body + b"\ncontinued")
        self.assertTrue((self.base / "state" / child / "HANDOFF.md").read_text().endswith("continued"))
        self.assertEqual(self.doc.read_bytes(), self.body)
        self.assertFalse((self.root / "HANDOFF.md").exists())
        self.assertFalse((self.home / "HANDOFF.md").exists())

    def test_racing_file_change(self):
        self.trigger()
        self.doc.write_text("others")
        with self.assertRaises(self.h.Refuse):
            self.stage(self.body)
        self.assertEqual(self.doc.read_text(), "others")

    def test_tamper_after_claim(self):
        self.trigger()
        self.stage(self.body)
        self.claim()
        os.environ["CODEX_THREAD_ID"] = self.bind()
        self.doc.write_text("changed")
        with self.assertRaises(self.h.Refuse):
            self.h.receive(self.key, self.h.load(self.key)["ticket"])

    def test_symlink(self):
        self.doc.parent.mkdir(parents=True, mode=0o700)
        self.doc.parent.parent.chmod(0o700)
        self.doc.symlink_to(self.cfg)
        self.assertIn("systemMessage", self.trigger())
        with self.assertRaises(self.h.Refuse):
            self.stage(self.body)
        self.assertIn("model_provider", self.cfg.read_text())

    def test_pause_and_skip(self):
        flag = self.base / "PAUSED"
        flag.touch()
        self.assertEqual(self.trigger(), {})
        flag.unlink()
        self.assertIn("hookSpecificOutput", self.h.hook(self.evt))
        subprocess.run([sys.executable, "-IS", str(self.base / "handoff.py"), "skip", "completed"],
                       check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(self.h.hook(dict(self.evt, hook_event_name="Stop")), {})
        self.assertIn("hookSpecificOutput", self.h.hook(dict(self.evt, turn_id="turn-two")))

    def test_shell_event_and_no_transcript_copy(self):
        self.add("response_item", type="message", role="assistant", content="SYNTHETIC_PRIVATE_TEXT")
        self.add("token_usage_record", usage={"total_tokens":190000})
        result = subprocess.run([sys.executable, "-IS", str(self.base / "handoff.py"), "hook"],
                                input=json.dumps(self.evt), capture_output=True, check=True, text=True)
        self.assertIn("hookSpecificOutput", json.loads(result.stdout))
        self.assertNotIn("SYNTHETIC_PRIVATE_TEXT", result.stdout + str(self.h.load(self.key)))
        self.assertEqual(result.stderr, "")


    def other_thread(self, root=None):
        key = str(uuid4())
        path = self.log.parent / f"rollout-{key}.jsonl"
        meta = dict(self.meta, id=key, cwd=str(root or self.root))
        turn = str(uuid4())
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n" +
                        json.dumps(dict(type="event_msg", payload=dict(type="task_started", turn_id=turn))) + "\n")
        event = dict(self.evt, session_id=key, turn_id=turn, transcript_path=str(path),
                     hook_event_name="UserPromptSubmit")
        self.h.hook(event)
        return key, event

    def tool(self, *args, key=None, body=None, check=True):
        return subprocess.run([sys.executable, "-IS", str(self.base / "handoff.py"), *args],
                              input=body, capture_output=True, check=check,
                              env=dict(os.environ, CODEX_THREAD_ID=key or self.key), timeout=8)

    def test_same_project_concurrent_independent_stage_and_claim(self):
        existing = self.root / "HANDOFF.md"
        existing.write_bytes(b"original project notes")
        self.trigger()
        other, event = self.other_thread()
        self.record(Path(event["transcript_path"]), other, "b", 180000, session=other)
        self.h.hook(dict(event, hook_event_name="PostToolUse"))
        bodies = {self.key: self.body + b"A", other: self.body + b"B"}
        procs = {k: subprocess.Popen([sys.executable, "-IS", str(self.base / "handoff.py"), "stage",
                                  self.h.load(k)["request_id"], "--recap"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env=dict(os.environ, CODEX_THREAD_ID=k)) for k in bodies}
        for k, proc in procs.items():
            proc.stdin.write(self.recap + bodies[k])
            proc.stdin.close()
        for k, proc in procs.items():
            self.assertEqual(proc.wait(timeout=8), 0)
            proc.stdout.close()
            proc.stderr.close()
            private = self.base / "state" / k
            self.assertEqual(private.stat().st_mode & 0o777, 0o700)
            self.assertEqual((private / "HANDOFF.md").read_bytes(), bodies[k])
            self.tool("claim-v3", "same-model", str(self.root), self.h.load(k)["request_id"], key=k)
            child = str(uuid4())
            attempt = self.h.load(k)["attempt"]
            self.tool("dispatch", attempt, "high", key=k)
            self.tool("created", attempt, child, key=k)
            self.tool("bind", attempt, child, key=k)
            out = self.tool("receive", k, self.h.load(k)["ticket"], key=child).stdout
            self.assertIn(bodies[k], out)
        self.assertEqual(existing.read_bytes(), b"original project notes")

    def test_private_symlink_directory_and_hardlink_blocked(self):
        self.h.hook(self.evt)
        self.doc.parent.symlink_to(self.root)
        self.assertIn("systemMessage", self.trigger())
        self.assertFalse((self.root / "HANDOFF.md").exists())
        self.doc.parent.unlink()
        self.doc.parent.mkdir(mode=0o700)
        os.link(self.cfg, self.doc)
        self.assertIn("systemMessage", self.h.hook(dict(self.evt, turn_id="next")))
        self.assertTrue(self.cfg.read_text().startswith("model_provider"))

    def test_legacy_ready_is_read_only_and_round_trips(self):
        self.trigger()
        legacy = self.root / "HANDOFF.md"
        legacy.write_bytes(self.body)
        state = self.h.load(self.key)
        del state["storage"]
        del state["recap_required"]
        state.update(phase="ready", before=self.h.digest(legacy))
        self.h.store(self.key, state)
        with self.assertRaises(self.h.Refuse):
            self.stage(self.body + b"changed")
        self.assertIn("create_thread", self.h.show_open())
        self.claim()
        child = self.bind()
        with patch.dict(os.environ, {"CODEX_THREAD_ID": child}):
            self.assertIn(self.body.decode(), self.h.receive(self.key, self.h.load(self.key)["ticket"]))
            self.h.archive_previous(self.key)
            self.assertEqual(legacy.read_bytes(), self.body)
            legacy.write_text("external modification")
            with self.assertRaises(self.h.Refuse):
                self.h.archive_previous(self.key, recheck=True)
        self.assertFalse(self.doc.exists())
        self.assertEqual(legacy.read_text(), "external modification")

    def test_legacy_requested_migrates_without_overwrite(self):
        self.trigger()
        legacy = self.root / "HANDOFF.md"
        legacy.write_text("manual notes")
        state = self.h.load(self.key)
        del state["storage"]
        del state["recap_required"]
        state["before"] = self.h.digest(legacy)
        self.h.store(self.key, state)
        self.stage(self.body)
        self.assertEqual(self.doc.read_bytes(), self.body)
        self.assertEqual(legacy.read_text(), "manual notes")

    def test_checkpoint_thresholds_dedup_and_no_generated_summary(self):
        for n in range(1, 57):
            self.record(self.log, self.key, str(n))
            if n not in (39, 40, 41, 54, 55, 56):
                continue
            text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
            self.assertEqual("<<'CHECKPOINT_END'" in text, n in (40, 55))
            self.assertEqual(self.h.hook(self.evt), {})
            if n in (40, 55):
                self.assertIn(" checkpoint " + str(n), text)
                self.assertNotIn(" stage ", text)
        state = self.h.load(self.key)
        self.assertNotIn("checkpoint", state)
        self.assertEqual(state["notices"], ["40", "55"])
        self.assertFalse(self.doc.parent.exists())
        self.assertNotIn("phase", state)

    def test_threshold_jump_and_milestone(self):
        hint = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("checkpoint milestone", hint)
        event = dict(self.evt, tool_name="apply_patch", tool_input="PRIVATE_INPUT", tool_response="PRIVATE_RESULT")
        self.assertIn("checkpoint milestone", self.h.hook(event)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.h.hook(event), {})
        for i in range(58):
            self.record(self.log, self.key, str(i))
        text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("checkpoint 55", text)
        self.assertNotIn("checkpoint 40", text)
        self.assertNotIn("PRIVATE_", str(self.h.load(self.key)))
        self.tool("checkpoint", "55", body=self.body)
        self.assertEqual(json.loads(self.tool("status").stdout)["checkpoint"]["reason"], "55")

    def test_checkpoint_versions_rejection_and_crash(self):
        self.h.hook(self.evt)
        with self.assertRaises(self.h.Refuse):
            self.h.checkpoint(self.body, "40")
        self.h.checkpoint(self.body)
        state = self.h.load(self.key)
        path = self.h.checkpoint_file(self.key, state["checkpoint"]["digest"])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for bad in (b"", b"incomplete", b"\xff", self.body + b"X"*8192,
                    self.body + b"\npassword=abcdefghij", self.body.replace("真实摘要。".encode(), b"")):
            with self.assertRaises((ValueError, self.h.Refuse)):
                self.h.checkpoint(bad)
        with patch.object(self.h, "store", side_effect=OSError):
            with self.assertRaises(OSError):
                self.h.checkpoint(self.body + b"orphan")
        self.assertEqual(self.h.load(self.key), state)
        self.assertEqual(self.h.recovery_data(self.key, state)[1], self.body)
        self.assertIn("未变化", self.h.checkpoint(self.body))
        self.h.checkpoint(self.body + b"update")
        self.assertEqual(path.read_bytes(), self.body)
        self.assertEqual(self.h.recovery_data(self.key, self.h.load(self.key))[1], self.body + b"update")
        self.assertFalse(self.doc.exists())

    def test_checkpoint_pause_skip_and_new_turn(self):
        self.h.hook(self.evt)
        self.h.checkpoint(self.body)
        self.tool("pause")
        self.assertEqual(self.h.hook(self.evt), {})
        self.assertTrue(json.loads(self.tool("monitor").stdout)["paused"])
        with self.assertRaises(self.h.Refuse):
            self.h.checkpoint(self.body)
        self.tool("resume")
        self.tool("skip", "paused")
        with self.assertRaises(self.h.Refuse):
            self.h.checkpoint(self.body)
        self.assertEqual(self.h.report(self.key)["status"], "skipped")
        self.assertEqual(self.h.hook(self.evt), {})
        self.h.hook(dict(self.evt, turn_id="another"))
        self.assertEqual(self.h.recovery_data(self.key, self.h.load(self.key)), ("none", None))
        self.h.checkpoint(self.body + b"new")

    def test_forecast_rate_children_and_upper_bounds(self):
        children = [self.make_child() for _ in range(4)]
        for _, path in children:
            self.lifecycle(path, "task_started")
        for start, end, now in ((0, 20, 0), (20, 40, 20), (40, 52, 40)):
            for n in range(start, end):
                self.record(self.log, self.key, str(n))
            with patch.object(self.h.time, "time", return_value=now):
                text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
        state = self.h.load(self.key)
        self.assertIn("约 16.2 秒", text)
        self.assertIn(" stage ", text)
        self.assertEqual(state["trigger_reason"], "forecast")
        self.assertEqual(state["trigger_limit"], 65)
        self.assertEqual(state["prediction"]["rounds_left"], 13)
        self.assertEqual(state["prediction"]["horizon_seconds"], 28)
        self.assertFalse(self.h.forecast(state, 200)["urgent"])

    def test_forecast_context_growth_and_reset(self):
        for n, tokens in enumerate((120000, 140000, 153000, 168000)):
            self.record(self.log, self.key, str(n), tokens)
            with patch.object(self.h.time, "time", return_value=n*5):
                text = self.h.hook(self.evt)["hookSpecificOutput"]["additionalContext"]
            if n == 2:
                self.assertIn("checkpoint forecast", text)
                self.assertNotIn(" stage ", text)
        state = self.h.load(self.key)
        self.assertEqual(state["prediction"]["cause"], "tokens")
        self.assertEqual(state["trigger_limit"], 78)
        self.assertIn(" stage ", text)
        self.h.hook(dict(self.evt, turn_id="later"))
        self.assertEqual(self.h.load(self.key)["trigger_reason"], "review")
        self.assertEqual(len(self.h.load(self.key)["samples"]), 1)

    def test_forecast_ignores_estimated_stale_and_backwards_time(self):
        state = dict(stats=dict(messages=70, tokens=175000),
                     samples=[[0, 20, 130000], [6, 45, 150000], [10, 70, 175000]])
        self.assertFalse(self.h.forecast(state, 10)["urgent"])
        state["meter"] = dict(ids={str(i): True for i in range(70)})
        self.assertTrue(self.h.forecast(state, 10)["urgent"])
        self.assertFalse(self.h.forecast(state, 200)["urgent"])
        self.h.sample(state, 2)
        self.assertEqual(len(state["samples"]), 1)

    def failing(self, *, ready=False):
        self.add("event_msg", type="task_started", turn_id=self.evt["turn_id"])
        self.h.hook(self.evt)
        self.h.checkpoint(self.body)
        if ready:
            self.trigger()
            self.stage(self.body + b"latest")
        self.add("event_msg", type="task_complete", turn_id=self.evt["turn_id"],
                 error={"message": "SYNTHETIC_PRIVATE_ERROR"}, last_agent_message="SYNTHETIC_PRIVATE_BODY")

    def test_monitor_sees_terminal_error_without_hook_or_mutation(self):
        self.failing()
        original = self.h.load(self.key)
        result = self.tool("monitor")
        self.assertNotIn(b"SYNTHETIC_PRIVATE", result.stdout)
        self.assertNotIn(self.body, result.stdout)
        self.assertEqual(json.loads(result.stdout)["reports"],
                         [dict(thread=self.key, status="failed", summary="checkpoint", can_recover=True)])
        self.assertIn(self.body, self.tool("preview", self.key).stdout)
        self.assertEqual(original, self.h.load(self.key))
        self.assertNotIn("SYNTHETIC_PRIVATE", str(original))
        self.tool("pause")
        self.assertNotEqual(self.tool("preview", self.key, check=False).returncode, 0)

    def test_watch_suppresses_duplicate_output_and_observes_changes(self):
        import io
        self.failing()
        output = io.StringIO()
        def advance(delay):
            self.assertEqual(delay, 30)
            if sleep.call_count == 2:
                self.add("event_msg", type="task_started", turn_id="next")
            if sleep.call_count == 3:
                raise KeyboardInterrupt()
        with patch.object(self.h.time, "sleep", side_effect=advance) as sleep, contextlib.redirect_stdout(output):
            with self.assertRaises(KeyboardInterrupt):
                self.h.monitor(watch=True)
        rows = [json.loads(r)["reports"] for r in output.getvalue().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0][0]["can_recover"])
        self.assertFalse(rows[1])

    def test_recover_once_only_no_archive_or_create(self):
        self.failing(ready=True)
        target, event = self.other_thread()
        out = self.tool("recover", self.key, key=target).stdout
        self.assertIn(self.body + b"latest", out)
        self.assertNotIn(b"create_thread", out)
        self.assertNotIn(b"archive-check", out)
        self.assertEqual(self.h.load(target)["segment"], 2)
        self.assertEqual(self.h.load(self.key)["phase"], "recovered")
        self.assertEqual(self.h.load(self.key)["recovered_by"], target)
        self.assertEqual(self.h.hook(self.evt), {})
        self.assertIn("第 2 段", self.h.hook(event)["hookSpecificOutput"]["additionalContext"])
        self.assertIn(self.body + b"latest", self.tool("preview", self.key, key=target).stdout)
        self.assertNotEqual(self.tool("preview", self.key, key=self.key, check=False).returncode, 0)
        for args in (("recover", self.key), ("archive-check", self.key)):
            self.assertNotEqual(self.tool(*args, key=target, check=False).returncode, 0)
        with self.assertRaises(self.h.Refuse):
            self.claim()

    def test_recovery_race_only_one_target(self):
        self.failing()
        targets = [self.other_thread()[0] for _ in range(4)]
        procs = [subprocess.Popen([sys.executable, "-IS", str(self.base / "handoff.py"), "recover", self.key],
                 env=dict(os.environ, CODEX_THREAD_ID=t), stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL) for t in targets]
        self.assertEqual(sorted(p.wait(timeout=8) for p in procs), [0, 1, 1, 1])
        self.assertEqual(sum(self.h.load(t).get("parent") == self.key for t in targets), 1)

    def test_recovery_refuses_active_claim_or_new_user_event(self):
        self.add("event_msg", type="task_started", turn_id=self.evt["turn_id"])
        self.trigger()
        self.stage(self.body)
        target, _ = self.other_thread()
        self.claim()
        self.add("event_msg", type="task_complete", turn_id=self.evt["turn_id"], error={"message":"fixture"})
        with self.assertRaises(self.h.Refuse):
            self.dispatch()
        self.assertEqual(self.h.report(self.key)["status"], "reserved")
        self.assertNotEqual(self.tool("recover", self.key, key=target, check=False).returncode, 0)
        self.assertEqual(self.h.load(self.key)["phase"], "claimed")

    def test_recovery_refuses_other_directory_turn_and_tamper(self):
        self.failing()
        target, _ = self.other_thread(self.home)
        self.assertNotEqual(self.tool("recover", self.key, key=target, check=False).returncode, 0)
        target, event = self.other_thread()
        self.h.hook(dict(event, turn_id="next"))
        self.assertNotEqual(self.tool("recover", self.key, key=target, check=False).returncode, 0)
        path = self.h.checkpoint_file(self.key, self.h.load(self.key)["checkpoint"]["digest"])
        path.write_bytes(self.body + b"tampered")
        self.assertEqual(self.h.report(self.key)["summary"], "invalid")
        self.assertNotEqual(self.tool("preview", self.key, check=False).returncode, 0)
        self.add("event_msg", type="task_started", turn_id="next")
        self.assertEqual(self.h.report(self.key)["status"], "different_turn")

    def test_stall_and_abort_are_preview_only(self):
        self.add("event_msg", type="task_started", turn_id="turn-one")
        self.h.hook(self.evt)
        self.h.checkpoint(self.body)
        self.assertEqual(self.h.report(self.key)["status"], "running")
        with patch.object(self.h.time, "time", return_value=self.log.stat().st_mtime + 601):
            self.assertEqual(self.h.report(self.key)["status"], "stalled")
            self.assertIn(self.body.decode(), self.h.recover(self.key, preview=True))
            with self.assertRaises(self.h.Refuse):
                self.h.recover(self.key)
        self.add("event_msg", type="turn_aborted", turn_id="turn-one")
        self.assertEqual(self.h.report(self.key)["status"], "interrupted")
        self.assertFalse(self.h.report(self.key)["can_recover"])
        self.add("event_msg", type="task_complete", turn_id="turn-one", error=None)
        self.assertEqual(self.h.report(self.key)["status"], "completed")
        self.assertNotEqual(self.tool("preview", self.key, check=False).returncode, 0)

    def test_recovery_missing_checkpoint_and_partial_tail(self):
        self.h.hook(self.evt)
        self.add("event_msg", type="task_complete", turn_id="turn-one", error={"message":"failure"})
        self.assertEqual(self.h.report(self.key)["summary"], "none")
        self.assertFalse(self.h.report(self.key)["can_recover"])
        with self.log.open("ab") as f:
            f.write(b'{"type":')
        self.assertEqual(self.h.report(self.key)["status"], "uncertain")

    def test_recovery_blocks_active_child_and_archived_log(self):
        self.failing()
        _, path = self.make_child()
        self.lifecycle(path, "task_started")
        self.assertEqual(self.h.report(self.key)["status"], "children_running")
        self.lifecycle(path, "task_complete")
        archived = self.home / "archived_sessions"
        archived.mkdir()
        self.log.rename(archived / self.log.name)
        self.assertEqual(self.h.report(self.key)["status"], "unavailable")
        self.assertNotEqual(self.tool("preview", self.key, check=False).returncode, 0)

    def test_checkpoint_crossing_patch_merges_reminders(self):
        for n in range(40):
            self.record(self.log, self.key, str(n))
        event = dict(self.evt, tool_name="apply_patch")
        self.assertIn("checkpoint 40", self.h.hook(event)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.h.hook(event), {})

    def test_forecast_does_not_mix_approximate_and_exact_samples(self):
        state = dict(stats=dict(calls=32, tokens=120000))
        self.h.sample(state, 0)
        state["stats"].update(calls=55, tokens=150000)
        self.h.sample(state, 5)
        state.update(meter=dict(ids={str(i): True for i in range(70)}))
        self.h.sample(state, 10)
        self.assertEqual(len(state["samples"]), 1)
        self.assertFalse(self.h.forecast(state, 10)["urgent"])
        state["meter"]["incomplete"] = True
        self.h.sample(state, 12)
        self.assertEqual(state["samples"], [])

    def test_late_messages_invalidate_failure_before_next_hook(self):
        self.failing()
        self.add("response_item", type="message", role="user", content="private")
        self.assertEqual(self.h.report(self.key)["status"], "uncertain")
        self.add("event_msg", type="task_complete", turn_id="turn-one", error="failure")
        self.add("event_msg", type="user_message")
        self.assertEqual(self.h.report(self.key)["status"], "uncertain")

    def test_first_hook_in_existing_thread_is_not_fresh(self):
        self.failing()
        target, event = self.other_thread()
        path = Path(event["transcript_path"])
        records = path.read_text().splitlines()
        records.insert(1, json.dumps(dict(type="event_msg", payload=dict(type="task_complete", turn_id="older"))))
        replacement = path.with_suffix(".new")
        replacement.write_text("\n".join(records) + "\n")
        replacement.replace(path)
        self.assertNotEqual(self.tool("recover", self.key, key=target, check=False).returncode, 0)
        self.assertNotIn("recovered_by", self.h.load(self.key))

    def test_recovery_write_failure_is_bound_to_original_recipient(self):
        self.failing(ready=True)
        target, _ = self.other_thread()
        other, _ = self.other_thread()
        original = self.h.store
        def fail_second(k, state):
            if k == target:
                raise OSError("interrupted")
            original(k, state)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": target}), patch.object(self.h, "store", fail_second):
            with self.assertRaises(OSError):
                self.h.recover(self.key)
        self.assertEqual(self.h.load(self.key)["phase"], "recovering")
        self.assertNotEqual(self.tool("recover", self.key, key=other, check=False).returncode, 0)
        self.assertIn(self.body + b"latest", self.tool("recover", self.key, key=target).stdout)
        self.assertEqual(self.h.load(self.key)["phase"], "recovered")


if __name__ == "__main__":
    unittest.main(verbosity=2)
