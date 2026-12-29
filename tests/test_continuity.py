"""使用独立临时目录演练计数证据缺失、提交中断、只读重取和项目确认。"""
import fcntl
import json
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = runpy.run_path(str(ROOT / "tests/test_projects.py"))
INSTALL = runpy.run_path(str(ROOT / "install.py"))


class Continuity(unittest.TestCase):
    def setUp(self):
        self.f = FIXTURES["FIXTURES"]["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h, self.key = self.f.h, self.f.key

    def launch(self):
        child, path = self.f.make_child()
        self.f.lifecycle(path, "task_started")
        return child, path

    def test_missing_child_blocks_recovery_and_reappears(self):
        child, path = self.launch()
        self.f.make_index({self.key:self.f.log, child:path}, [(self.key,child)])
        self.f.failing()
        self.assertEqual(self.h.report(self.key)["status"], "children_running")
        offline = path.rename(self.f.home / "offline")
        self.assertEqual(self.h.report(self.key)["status"], "uncertain")
        recipient, _ = self.f.other_thread()
        self.assertNotEqual(self.f.tool("recover", self.key, key=recipient, check=False).returncode, 0)
        offline.rename(path)
        self.f.lifecycle(path, "task_complete")
        self.assertTrue(self.h.report(self.key)["can_recover"])

    def test_no_index_preserves_running_child_across_missing_snapshots(self):
        _, path = self.launch()
        self.f.trigger()
        offline = path.rename(self.f.home / "offline")
        for _ in range(2):
            self.h.hook(self.f.evt)
            self.assertTrue(self.h.load(self.key)["meter"]["incomplete"])
        self.f.stage(self.f.body)
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        offline.rename(path)
        self.f.lifecycle(path, "turn_aborted")
        self.f.claim()

    def test_older_terminal_does_not_clear_missing_active_segment(self):
        child, old = self.f.make_child()
        self.f.lifecycle(old, "task_complete")
        latest = self.f.split_log(child)
        self.f.lifecycle(latest, "task_started")
        self.f.trigger()
        self.f.stage(self.f.body)
        hidden = latest.rename(self.f.home / "offline")
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        archive = self.f.home / "archived_sessions"
        archive.mkdir()
        old.rename(archive / old.name)
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        hidden.rename(archive / latest.name)
        self.f.claim()

    def test_upgrade_with_unavailable_active_log(self):
        _, path = self.launch()
        self.f.trigger()
        self.f.stage(self.f.body)
        state = self.h.load(self.key)
        for field in ("running_threads", "running_segments", "unresolved_segments"):
            state["meter"].pop(field)
        self.h.store(self.key, state)
        hidden = path.rename(self.f.home / "offline")
        for _ in range(2):
            self.h.hook(self.f.evt)
            with self.assertRaises(self.h.Refuse):
                self.f.claim()
        hidden.rename(path)
        self.f.lifecycle(path, "task_complete")
        self.f.claim()

    def test_new_child_with_header_only_stops_dispatch(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        _, path = self.f.make_child()
        with self.assertRaises(self.h.Refuse):
            self.f.dispatch()
        self.f.lifecycle(path, "task_complete")
        self.f.dispatch()

    def test_just_started_child_blocks_claim(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        _, path = self.launch()
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        self.assertEqual(self.h.load(self.key)["phase"], "ready")
        self.f.lifecycle(path, "task_complete")
        self.f.claim()

    def test_dispatch_remembers_new_activity_even_after_refusal(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        _, path = self.launch()
        with self.assertRaises(self.h.Refuse):
            self.f.dispatch()
        hidden = path.rename(self.f.home / "offline")
        with self.assertRaises(self.h.Refuse):
            self.f.dispatch()
        hidden.rename(path)
        self.f.lifecycle(path, "task_complete")
        self.f.dispatch()

    def test_incomplete_segment_cannot_disappear_to_clear_guard(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        _, path = self.f.make_child()
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        hidden = path.rename(self.f.home / "offline")
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        hidden.rename(path)
        self.f.lifecycle(path, "turn_aborted")
        self.f.claim()

    def test_just_started_child_blocks_dispatch(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        _, path = self.launch()
        with self.assertRaises(self.h.Refuse):
            self.f.dispatch()
        self.assertEqual(self.h.load(self.key)["delivery"], "prepared")
        self.f.lifecycle(path, "task_complete")
        self.f.dispatch()

    def test_partial_child_record_blocks_dispatch(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        _, path = self.f.make_child()
        with path.open("ab") as stream:
            stream.write(b'{"type":"event_msg"')
        with self.assertRaises(self.h.Refuse):
            self.f.dispatch()

    def test_parallel_batches_with_complete_ids_stay_exact(self):
        for response in range(10):
            for tool in range(8):
                self.f.add("response_item", type="function_call", call_id=f"{response}-{tool}")
            self.f.record(self.f.log, self.key, f"response-{response}")
            self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (10, 10, 0))
        self.assertIsNone(state.get("phase"))
        self.assertTrue(state["samples"])

    def test_parallel_child_batch_and_repeated_ids_stay_exact(self):
        child, path = self.f.make_child()
        for response in range(4):
            for tool in range(20):
                with path.open("a") as writer:
                    writer.write(json.dumps(dict(type="response_item", payload=dict(
                        type="function_call", call_id=f"{response}-{tool}"))) + "\n")
            self.f.record(path, child, str(response))
            self.f.record(path, child, str(response))
        self.f.record(self.f.log, self.key, "main")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (5, 1, 4))

    def test_copied_segment_prefix_deduplicates_tool_calls(self):
        for i in range(77):
            self.f.add("response_item", type="function_call", call_id=str(i))
        self.h.hook(self.f.evt)
        newer = self.f.split_log(self.key)
        rows = self.f.log.read_bytes().splitlines(keepends=True)
        with newer.open("ab") as writer:
            writer.write(b"".join(rows[1:]))
            writer.write((json.dumps(dict(type="response_item", payload=dict(
                type="function_call", call_id="new"))) + "\n").encode())
        self.h.hook(dict(self.f.evt, transcript_path=str(newer)))
        self.assertEqual(self.h.totals(self.h.load(self.key)), (78, None, None))

    def test_reused_call_id_in_distinct_threads_stays_separate(self):
        self.f.add("response_item", type="function_call", call_id="same")
        child, path = self.f.make_child()
        with path.open("a") as writer:
            writer.write(json.dumps(dict(type="response_item", payload=dict(
                type="function_call", call_id="same"))) + "\n")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (2, None, None))

    def test_log_replacement_preserves_unique_call_estimates(self):
        for i in range(77):
            self.f.add("response_item", type="function_call", call_id=str(i))
        self.h.hook(self.f.evt)
        header = self.f.log.read_bytes().splitlines(keepends=True)[0]
        replacement = self.f.log.with_suffix(".new")
        replacement.write_bytes(header)
        replacement.replace(self.f.log)
        self.f.add("response_item", type="function_call", call_id="after")
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (78, None, None))
        self.assertEqual(state["phase"], "requested")
        self.assertEqual(self.h.hook(self.f.evt), {})

    def test_log_truncation_and_replay_do_not_inflate_estimates(self):
        for i in range(135):
            self.f.add("response_item", type="function_call", call_id=str(i))
        self.h.hook(self.f.evt)
        header = self.f.log.read_bytes().splitlines(keepends=True)[0]
        self.f.log.write_bytes(header)
        for i in range(5):
            self.f.add("response_item", type="function_call", call_id=str(i))
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (135, None, None))
        self.f.add("response_item", type="function_call", call_id="new")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (136, None, None))

    def test_replacement_child_log_preserves_estimate_and_privacy(self):
        child, path = self.f.make_child()
        for i in range(4):
            with path.open("a") as writer:
                writer.write(json.dumps(dict(type="response_item", payload=dict(
                    type="function_call", call_id=f"synthetic-call-{i}"))) + "\n")
        self.h.hook(self.f.evt)
        header = path.read_bytes().splitlines(keepends=True)[0]
        replacement = path.with_suffix(".new")
        replacement.write_bytes(header)
        replacement.replace(path)
        self.f.record(path, child, "identified")
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (4, None, None))
        self.assertNotIn("synthetic-call", json.dumps(state))

    def test_explicit_missing_response_id_marks_estimate(self):
        self.f.record(self.f.log, self.key, "first")
        self.h.hook(self.f.evt)
        self.f.add("token_usage_record", session_id=self.key, thread_id=self.key,
                   usage={"total_tokens":13000})
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertIsNone(self.h.totals(state)[1])
        self.assertFalse(state["samples"])
        self.f.record(self.f.log, self.key, "new-response")
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (2, None, None))
        self.assertFalse(state["samples"])

    def test_version_five_parallel_estimate_is_rebuilt(self):
        for response in range(10):
            for tool in range(8):
                self.f.add("response_item", type="function_call", call_id=f"{response}-{tool}")
            self.f.record(self.f.log, self.key, str(response))
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        state["meter"].pop("counter_files")
        slot = state["stats"].pop("slot")
        state["stats"]["recent"] = list(state["stats"]["recent"])[-100:]
        state["meter"]["estimates"][slot] = 80
        state["meter"]["estimate"] = 80
        self.h.store(self.key, state)
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (10, 10, 0))

    def test_call_deduplication_covers_more_than_recent_hundred(self):
        for i in range(135):
            self.f.add("response_item", type="function_call", call_id=str(i))
        self.h.hook(self.f.evt)
        self.f.add("response_item", type="function_call", call_id="0")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (135, None, None))

    def test_mixed_child_id_does_not_reset_estimate(self):
        for i in range(77):
            self.f.add("response_item", type="custom_tool_call", call_id=str(i))
        self.h.hook(self.f.evt)
        child, path = self.f.make_child()
        self.f.record(path, child, "first")
        self.f.add("response_item", type="custom_tool_call", call_id="last")
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (78, None, None))
        self.assertEqual(state["phase"], "requested")
        self.assertFalse(state["samples"])

    def test_estimate_survives_new_main_segment(self):
        for i in range(77):
            self.f.add("response_item", type="custom_tool_call", call_id=str(i))
        self.h.hook(self.f.evt)
        new = self.f.split_log(self.key)
        self.f.record(new, self.key, "single")
        self.h.hook(dict(self.f.evt,transcript_path=str(new)))
        self.assertEqual(self.h.totals(self.h.load(self.key)), (77, None, None))

    def test_delayed_id_restores_prediction(self):
        self.f.add("response_item", type="function_call", call_id="one")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (1, None, None))
        with patch.object(self.h.time, "time", return_value=500) as clock:
            for i in range(3):
                clock.return_value = 500 + i * 5
                self.f.record(self.f.log, self.key, str(i))
                self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (3, 3, 0))
        self.assertEqual(state["prediction"]["responses_per_minute"], 12)

    def test_gap_grows_and_recovers_only_after_unique_ids_arrive(self):
        for i in range(77):
            self.f.add("response_item", type="function_call", call_id=str(i))
        self.h.hook(self.f.evt)
        self.f.record(self.f.log, self.key, "first")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (77, None, None))
        self.f.add("response_item", type="function_call", call_id="last")
        self.f.record(self.f.log, self.key, "first")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (78, None, None))
        for i in range(77):
            self.f.record(self.f.log, self.key, str(i))
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (78, 78, 0))

    def test_previous_segment_coverage_restored_independently(self):
        child, path = self.f.make_child()
        with path.open("a") as writer:
            writer.write(json.dumps(dict(type="response_item", payload=dict(type="function_call", call_id="call"))) + "\n")
        for i in range(4):
            self.f.record(self.f.log, self.key, str(i))
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (4, None, None))
        self.f.record(path, child, "agent")
        self.h.hook(self.f.evt)
        self.assertEqual(self.h.totals(self.h.load(self.key)), (5, 4, 1))

    def test_long_call_ids_are_distinct_and_private(self):
        for suffix in ("x", "x", "y"):
            self.f.add("response_item", type="function_call", call_id="synthetic-private-" * 20 + suffix)
        self.h.hook(self.f.evt)
        state = self.h.load(self.key)
        self.assertEqual(self.h.totals(state), (2, None, None))
        self.assertNotIn("synthetic-private", json.dumps(state))

    def test_claim_after_failure_is_refused(self):
        self.f.failing(ready=True)
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        self.assertTrue(self.h.report(self.key)["can_recover"])

    def test_aborted_or_uncertain_turn_cannot_dispatch(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        for fields in ({"turn_id":self.f.evt["turn_id"]}, {}):
            self.f.add("event_msg", type="turn_aborted", **fields)
            with self.assertRaises(self.h.Refuse):
                self.f.dispatch()
            self.assertEqual(self.h.load(self.key)["delivery"], "prepared")

    def test_source_change_or_pause_during_refresh(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        refresh = self.h.refresh_status
        for change in ("events", "pause"):
            def alter(*args):
                refresh(*args)
                if change == "events":
                    state = self.h.load(self.key)
                    state["events"] += 1
                    self.h.store(self.key, state)
                else:
                    (self.f.base / "PAUSED").touch()
            with patch.object(self.h, "refresh_status", side_effect=alter), self.assertRaises(self.h.Refuse):
                self.f.claim()
            self.assertEqual(self.h.load(self.key)["phase"], "ready")

    def test_interrupted_receipt_can_only_finish_in_bound_recipient(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        child = self.f.bind()
        original = self.h.store
        def interrupt(key, state):
            if key == self.key and state.get("phase") == "received":
                raise OSError("interrupted")
            original(key, state)
        with patch.dict(os.environ, CODEX_THREAD_ID=child), patch.object(self.h, "store", side_effect=interrupt):
            with self.assertRaises(OSError):
                self.h.receive(self.key, self.h.load(self.key)["ticket"])
        self.assertEqual(self.h.load(self.key)["waiting_child"], child)
        self.assertNotEqual(self.f.tool("read-previous", key=child, check=False).returncode, 0)
        self.assertNotEqual(self.f.tool("recheck", self.key, key=str(uuid4()), check=False).returncode, 0)
        self.assertIn(self.f.body, self.f.tool("recheck", self.key, key=child).stdout)
        self.assertNotEqual(self.f.tool("recheck", self.key, key=child, check=False).returncode, 0)
        self.assertIn(self.f.body, self.f.tool("read-previous", key=child).stdout)

    def test_resume_stage_command_is_local_and_checks_request(self):
        self.f.trigger()
        real = self.h.store
        def interrupt(key, state):
            if state.get("phase") == "ready":
                raise OSError("interrupted")
            real(key, state)
        with patch.object(self.h, "store", side_effect=interrupt), self.assertRaises(OSError):
            self.f.stage(self.f.body)
        request = self.h.load(self.key)["request_id"]
        stop = self.h.hook(dict(self.f.evt, hook_event_name="Stop"))
        self.assertIn("resume-stage " + request, stop["reason"])
        self.assertTrue(json.loads(self.f.tool("status").stdout)["stage_pending"])
        self.assertNotEqual(self.f.tool("resume-stage", "wrong", check=False).returncode, 0)
        self.f.tool("pause")
        self.assertNotEqual(self.f.tool("resume-stage", request, check=False).returncode, 0)
        self.f.tool("resume")
        self.assertIn(b"claim-v3", self.f.tool("resume-stage", request).stdout)
        self.assertEqual(self.h.load(self.key)["phase"], "ready")
        self.assertNotEqual(self.f.tool("resume-stage", request, check=False).returncode, 0)

    def test_history_and_readback_select_original_branch(self):
        self.f.trigger()
        recipients = []
        for suffix in ("first", "second"):
            body = self.f.body + suffix.encode()
            self.h.stage(self.f.recap.replace("模拟开发".encode(), suffix.encode()) + body,
                         self.h.load(self.key)["request_id"], recap=True)
            self.f.claim()
            child = self.f.bind()
            with patch.dict(os.environ, CODEX_THREAD_ID=child):
                self.h.receive(self.key, self.h.load(self.key)["ticket"])
            recipients.append((child, body))
            if suffix == "first":
                self.h.hook(dict(self.f.evt, hook_event_name="UserPromptSubmit", turn_id="new"))
        for child, body in recipients:
            self.assertIn(body, self.f.tool("read-previous", key=child).stdout)
            self.assertNotEqual(self.f.tool("recheck", self.key, key=child, check=False).returncode, 0)
        page = self.f.tool("history", key=child).stdout.decode()
        self.assertIn("first", page)
        self.assertIn("second", page)
        self.assertEqual(page.count("上一段 ↗"), 2)
        self.assertNotIn("真实摘要", page)
        self.assertNotIn(b"first", self.f.tool("dashboard", self.key).stdout)
        self.assertNotIn(b"second", self.f.tool("chain", self.key, "--json").stdout)

    def test_history_never_extracts_document_or_renders_injected_markup(self):
        self.f.trigger()
        self.f.stage(self.f.body)
        self.f.claim()
        child = self.f.bind()
        with patch.dict(os.environ, CODEX_THREAD_ID=child):
            self.h.receive(self.key, self.h.load(self.key)["ticket"])
        state = self.h.load(self.key)
        state.pop("sent_recap")
        self.h.store(self.key, state)
        page = self.f.tool("history", self.key).stdout.decode()
        self.assertIn("未保存展示总结", page)
        self.assertNotIn("真实摘要", page)
        state["sent_recap"] = ["<script>alert(1)</script>", "checked", "next"]
        self.h.store(self.key, state)
        attempt = self.f.tool("history", self.key, check=False)
        self.assertNotEqual(attempt.returncode, 0)
        self.assertNotIn(b"<script>", attempt.stdout + attempt.stderr)

    def test_stage_interrupt_after_document(self):
        self.f.trigger()
        real = self.h.store
        def interrupt(key, state):
            if state.get("phase") == "ready":
                raise OSError("interrupted")
            real(key, state)
        with patch.object(self.h,"store",side_effect=interrupt), self.assertRaises(OSError):
            self.f.stage(self.f.body)
        self.assertEqual(self.f.doc.read_bytes(), self.f.body)
        with self.assertRaises(self.h.Refuse):
            self.f.stage(self.f.body + b"different")
        self.assertIn("create_thread", self.f.stage(self.f.body))
        self.assertEqual(self.h.load(self.key)["phase"], "ready")
        self.f.claim()

    def test_interrupt_and_external_edit_do_not_overwrite(self):
        self.f.trigger()
        real = self.h.store
        def interrupt(key, state):
            if state.get("phase") == "ready":
                raise OSError("interrupted")
            real(key, state)
        with patch.object(self.h,"store",side_effect=interrupt), self.assertRaises(OSError):
            self.f.stage(self.f.body)
        self.f.doc.write_bytes(b"external")
        for action in (self.h.show_open, lambda:self.f.stage(self.f.body)):
            with self.assertRaises(self.h.Refuse):
                action()
        self.assertEqual(self.f.doc.read_bytes(), b"external")

    def test_recap_reports_field_and_accepts_task_runner(self):
        header = b"DONE | Added task-runner tests\nCHECKED | Passed\nNEXT | Add docs\n\n"
        self.f.trigger()
        request = self.h.load(self.key)["request_id"]
        with self.assertRaisesRegex(self.h.Refuse, "CHECKED") as result:
            self.h.stage(header.replace(b"Passed",b"bad/path")+self.f.body, request, recap=True)
        self.assertNotIn("bad/path", str(result.exception))
        self.h.stage(header+self.f.body, request, recap=True)
        self.assertIn("task-runner", self.f.claim()["prompt"])


class Assignment(unittest.TestCase):
    def setUp(self):
        self.p = FIXTURES["Projects"]()
        self.addCleanup(self.p.doCleanups)
        self.p.setUp()
        self.h, self.f = self.p.h, self.p.f

    def align(self):
        self.p.fail = "project/create"
        self.p.receive()
        self.p.fail = None
        target = str(uuid4())
        self.p.projects[target] = dict(id=target, name="示例", roots=[dict(path=str(self.f.root))])
        for k in (self.p.a, self.p.b):
            self.p.rows[k]["projectId"] = target
        return target

    def test_manual_confirmation_never_moves_or_creates(self):
        target = self.align()
        plan = self.h.project_chain(self.p.a, "示例")
        self.assertTrue(plan["confirmation_required"])
        self.assertEqual(plan["target_project_id"], target)
        with self.assertRaises(self.h.Refuse):
            self.h.project_chain(self.p.a, "示例", apply=True)
        with self.assertRaises(self.h.Refuse):
            self.h.confirm_project(self.p.a, str(uuid4()))
        self.h.confirm_project(self.p.a, target)
        self.assertEqual(self.p.mutations, ["project/create"])
        self.assertTrue(self.h.load(self.p.a)["project_history"])
        self.assertFalse(self.h.load(self.p.b).get("project_source_pending"))
        self.assertEqual(self.h.load(self.p.b)["project_result"]["project_id"], target)

    def test_confirm_refuses_paused_or_unassigned(self):
        target = self.align()
        pause = self.f.base/"PAUSED"
        pause.touch()
        with self.assertRaises(self.h.Refuse):
            self.h.confirm_project(self.p.a, target)
        pause.unlink()
        self.p.rows[self.p.b]["projectId"] = None
        with self.assertRaises(self.h.Refuse):
            self.h.confirm_project(self.p.a, target)
        self.assertEqual(self.p.mutations, ["project/create"])

    def test_block_uninstall_during_uncertain_project_write(self):
        target = self.align()
        preflight = INSTALL["preflight"]
        with patch.dict(preflight.__globals__, TARGET=self.f.base):
            pending = preflight(None, remove=True)
            self.assertTrue(pending["blocked"])
            self.assertEqual(pending["states"]["project_inflight"], 1)
            self.h.confirm_project(self.p.a, target)
            self.assertFalse(preflight(None, remove=True)["blocked"])

    def test_readback_only_for_recipient_without_side_effects(self):
        with patch.object(self.h,"project_received",side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.p.receive()
        state = self.h.load(self.p.a)
        self.assertEqual(state["phase"], "received")
        with self.assertRaises(self.h.Refuse):
            self.h.read_previous()
        with patch.dict(os.environ,CODEX_THREAD_ID=self.p.b):
            self.assertIn(self.f.body.decode(), self.h.read_previous())
            self.assertIn(self.f.body.decode(), self.h.read_previous())
            self.assertNotIn("list_projects", self.h.read_previous())
            (self.f.base/"PAUSED").touch()
            with self.assertRaises(self.h.Refuse):
                self.h.read_previous()
            (self.f.base/"PAUSED").unlink()
            self.f.doc.write_text("changed")
            with self.assertRaises(self.h.Refuse):
                self.h.read_previous()
        self.assertFalse(self.p.mutations)
        self.assertEqual(self.h.load(self.p.a), state)

    def test_preview_of_unknown_create_with_unassigned_members(self):
        target = self.align()
        for key in (self.p.a, self.p.b):
            self.p.rows[key]["projectId"] = None
        view = self.h.confirm_project(self.p.a)
        self.assertIsNone(view["target_project_id"])
        self.assertFalse(view["create_project"])
        self.assertEqual(len(view["unassigned"]), 2)
        with self.assertRaises(self.h.Refuse):
            self.h.confirm_project(self.p.a, target)
        self.assertEqual(self.p.mutations, ["project/create"])

    def test_confirm_after_source_reopens(self):
        target = self.align()
        self.h.hook(dict(self.f.evt, hook_event_name="UserPromptSubmit", turn_id="new"))
        self.assertEqual(self.h.confirm_project(self.p.b)["target_project_id"], target)
        with self.assertRaises(self.h.Refuse):
            self.h.project_chain(self.p.a, "示例", apply=True)
        self.h.confirm_project(self.p.a, target)
        state = self.h.load(self.p.a)
        self.assertTrue(state["project_history"])
        self.assertNotIn("project_pending_child", state)
        self.assertEqual(self.p.mutations, ["project/create"])

    def test_confirm_after_reopen_before_first_write(self):
        with patch.object(self.h, "project_received", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.p.receive()
        self.h.hook(dict(self.f.evt, hook_event_name="UserPromptSubmit", turn_id="new"))
        plan = self.h.confirm_project(self.p.b)
        self.assertFalse(plan["create_project"])
        self.assertEqual(set(plan["unassigned"]), {self.p.a, self.p.b})
        self.assertFalse(self.p.mutations)

    def test_confirmation_can_finish_partial_local_receipts(self):
        target = self.align()
        real = self.h.store
        def interrupt(key, state):
            if key == self.p.a:
                raise OSError("interrupted")
            real(key, state)
        with patch.object(self.h, "store", side_effect=interrupt), self.assertRaises(OSError):
            self.h.confirm_project(self.p.a, target)
        self.assertIn("project_operation", self.h.load(self.p.a))
        self.assertIn("project_result", self.h.load(self.p.b))
        self.h.confirm_project(self.p.a, target)
        self.assertEqual(len(self.h.load(self.p.a)["project_history"]), 1)
        self.assertEqual(self.p.mutations, ["project/create"])

    def test_settings_change_while_checking_membership_blocks_write(self):
        import contextlib
        self.p.chain()
        def rpc(method, params):
            if method == "project/list":
                (self.f.base / "config.toml").write_bytes((ROOT / "examples/config.toml").read_bytes())
            return self.p.rpc(method, params)
        with patch.object(self.h, "project_server", return_value=contextlib.nullcontext(rpc)), self.assertRaises(self.h.Refuse):
            self.p.apply()
        self.assertFalse(self.p.mutations)

    def test_project_rpc_does_not_hold_global_lock(self):
        self.f.trigger()
        self.f.stage(self.f.body, self.h.load(self.p.a)["request_id"], "示例项目")
        state = self.h.load(self.p.a)
        target = str(uuid4())
        state["project_result"] = dict(status="assigned",project_id=target)
        self.h.store(self.p.a, state)
        self.p.projects[target] = dict(id=target,roots=[dict(path=str(self.f.root))])
        self.p.rows[self.p.a]["projectId"] = target
        import contextlib
        def rpc(method, params):
            with (self.h.STATE/".lock").open("a+b") as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self.p.rpc(method,params)
        with patch.object(self.h,"project_server",return_value=contextlib.nullcontext(rpc)):
            self.f.claim()


if __name__ == "__main__":
    unittest.main(verbosity=2)
