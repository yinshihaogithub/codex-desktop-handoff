"""用隔离的会话和项目验证桌面项目归组、暂停和写入中断。"""
import contextlib
import json
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = runpy.run_path(str(ROOT / "tests/test_handoff.py"))
GROUP = runpy.run_path(str(ROOT / "src/group.py"))


class Projects(unittest.TestCase):
    def setUp(self):
        self.f = FIXTURES["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h, self.a = self.f.h, self.f.key
        self.h.OPTIONS["history_mode"] = "project"
        self.b, self.c = str(uuid4()), str(uuid4())
        self.mutations = []
        self.projects = {}
        self.rows = {k:dict(id=k, source="vscode", projectId=None, cwd=str(self.f.root)) for k in (self.a, self.b, self.c)}
        (self.f.base / "installation.json").write_text(json.dumps({"codex_bin":"test"}))
        fake = dict(GROUP, server=lambda *_:contextlib.nullcontext(self.rpc))
        mocked = patch.object(self.h.runpy, "run_path", return_value=fake)
        mocked.start()
        self.addCleanup(mocked.stop)
        self.fail = None

    def rpc(self, method, params):
        if method == "thread/list":
            self.assertFalse(params["archived"])
            return {"data":[dict(self.rows[k]) for k in params["includedThreadIds"] if k in self.rows]}
        if method == "project/list":
            return {"data":list(self.projects.values())}
        if method == "project/read":
            return {"project":self.projects[params["projectId"]]}
        self.mutations.append(method)
        if self.fail == method:
            raise TimeoutError("private detail")
        if method == "project/create":
            identifier = str(uuid4())
            item = self.projects[identifier] = dict(id=identifier, roots=params["roots"], name=params["name"])
            return {"project":item}
        if method == "thread/metadata/update":
            self.assertEqual(set(params), {"threadId", "projectId"})
            self.rows[params["threadId"]]["projectId"] = params["projectId"]
            return {}
        raise AssertionError(method)

    def chain(self):
        with self.h.locked():
            for i, key in enumerate([self.a, self.b, self.c]):
                state = dict(root=str(self.f.root), cwd=self.rows[key]["cwd"], segment=i+1)
                if i:
                    state["parent"] = [self.a, self.b][i-1]
                if i < 2:
                    state.update(phase="received", expected_child=[self.b, self.c][i], child=[self.b, self.c][i],
                                 history_mode="keep", archive="disabled")
                self.h.store(key, state)

    def apply(self):
        return self.h.project_chain(self.c, "测试任务", apply=True)

    def receive(self):
        prompt = self.f.trigger()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("TOPIC", prompt)
        self.f.stage(self.f.body, self.h.load(self.a)["request_id"], "测试任务")
        job = self.f.claim()
        self.assertNotIn("archive-check", job["prompt"])
        self.assertIn("只读", job["prompt"])
        self.b = self.f.bind()
        self.rows[self.b] = dict(self.rows[self.a], id=self.b, cwd=str(self.f.home))
        with patch.dict(os.environ, CODEX_THREAD_ID=self.b):
            return self.h.receive(self.a, self.h.load(self.a)["ticket"])

    def test_project_receipt_requires_verified_transfer(self):
        reply = self.receive()
        self.assertIn(self.f.body.decode(), reply)
        self.assertIn("本机项目编号已一致", reply)
        self.assertIn("list_projects", reply)
        self.assertNotIn("move_thread_to_project", reply)
        self.assertNotIn("__THREAD_IDS__", reply)
        self.assertEqual(self.mutations, ["project/create"] + ["thread/metadata/update"]*2)
        self.assertEqual(self.h.load(self.b)["project_result"]["status"], "assigned")
        self.assertFalse(self.h.load(self.a).get("project_pending"))
        self.assertEqual(self.h.load(self.a)["archive"], "disabled")

    def test_project_error_preserves_received_summary(self):
        self.fail = "project/create"
        reply = self.receive()
        self.assertIn("未确认", reply)
        self.assertIn(self.f.body.decode(), reply)
        self.assertNotIn("private detail", reply)
        self.assertTrue(self.h.load(self.a)["project_pending"])
        self.assertEqual(self.h.load(self.a)["phase"], "received")
        self.assertIn("project-chain", self.h.diagnose(self.a)[0]["action"])

    def test_preview_and_paused_writes(self):
        self.chain()
        (self.f.base / "PAUSED").touch()
        self.assertEqual(self.h.project_chain(self.b, "测试任务")["unassigned"], [self.a, self.b, self.c])
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)

    def test_old_group_setting_grants_no_project_authority(self):
        self.chain()
        self.h.OPTIONS["history_mode"] = "group"
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)

    def test_distinct_directories_and_repeat(self):
        self.rows[self.b]["cwd"] = str(self.f.home)
        self.chain()
        result = self.apply()
        self.assertEqual(result["members"], 3)
        self.assertEqual(self.rows[self.b]["cwd"], str(self.f.home))
        self.assertEqual(self.apply(), result)
        self.assertEqual(self.mutations, ["project/create"]+["thread/metadata/update"]*3)

    def test_conflicting_assignments_block_before_writes(self):
        self.chain()
        self.rows[self.a]["projectId"] = str(uuid4())
        self.rows[self.c]["projectId"] = str(uuid4())
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)

    def test_dont_reassign_manually_removed_member(self):
        self.chain()
        self.apply()
        self.mutations.clear()
        self.rows[self.c]["projectId"] = None
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)

    def test_unknown_creation_preserved(self):
        self.chain()
        self.fail = "project/create"
        with self.assertRaises(TimeoutError):
            self.apply()
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertEqual(self.mutations, ["project/create"])

    def test_unknown_assignment_preserved(self):
        self.chain()
        self.fail = "thread/metadata/update"
        with self.assertRaises(TimeoutError):
            self.apply()
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertEqual(self.mutations, ["project/create", "thread/metadata/update"])

    def test_duplicate_root_or_archived_thread_stops(self):
        self.chain()
        self.projects["existing"] = dict(name="测试任务", roots=[dict(path=str(self.f.root))])
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.projects.clear()
        self.rows.pop(self.b)
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)

    def test_reuse_source_project(self):
        self.chain()
        identifier = str(uuid4())
        self.projects[identifier] = dict(id=identifier,name="已有项目",roots=[dict(path=str(self.f.root))])
        self.rows[self.a]["projectId"] = identifier
        self.assertEqual(self.apply()["project_id"], identifier)
        self.assertEqual(self.mutations, ["thread/metadata/update"]*2)

    def test_middle_segment_uncertain_write_blocks_whole_chain(self):
        self.chain()
        source = self.h.load(self.b)
        source["history_mode"] = "project"
        self.h.store(self.b, source)
        self.fail = "project/create"
        with self.assertRaises(TimeoutError):
            self.h.project_chain(self.b, "测试任务", apply=True, pair=self.c)
        self.fail = None
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertEqual(self.mutations, ["project/create"])

    def test_lost_response_read_back_without_replay(self):
        self.chain()
        self.fail = "thread/metadata/update"
        with self.assertRaises(TimeoutError):
            self.apply()
        self.fail = None
        target = next(iter(self.projects))
        self.rows[self.a]["projectId"] = target
        self.assertEqual(self.apply()["project_id"], target)
        self.assertEqual(self.mutations.count("thread/metadata/update"), 3)
        self.assertNotIn("project_operation", self.h.load(self.a))

    def test_partial_write_respects_manual_removal(self):
        self.chain()
        target = str(uuid4())
        self.projects[target] = dict(id=target, name="已有项目", roots=[dict(path=str(self.f.root))])
        self.rows[self.a]["projectId"] = target
        self.fail = "thread/metadata/update"
        with self.assertRaises(TimeoutError):
            self.apply()
        self.fail = None
        self.rows[self.b]["projectId"] = target
        self.rows[self.a]["projectId"] = None
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertEqual(self.mutations, ["thread/metadata/update"])

    def test_managed_source_needs_actual_membership(self):
        self.chain()
        self.apply()
        self.h.check_source_project(self.b, self.h.load(self.b))
        self.rows[self.b]["projectId"] = None
        with self.assertRaises(self.h.Refuse):
            self.h.check_source_project(self.b, self.h.load(self.b))

    def test_pending_receipt_blocks_next_creation(self):
        self.fail = "project/create"
        self.receive()
        self.assertIn("project-chain", self.h.diagnose(self.b)[0]["action"])
        with self.assertRaises(self.h.Refuse):
            self.h.check_source_project(self.b, self.h.load(self.b))

    def test_archive_permission_is_not_project_permission(self):
        self.chain()
        state = self.h.load(self.a)
        state["archive"] = "pending"
        self.h.store(self.a, state)
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)

    def test_old_archive_receipt_requires_current_unarchived_evidence(self):
        self.chain()
        state = self.h.load(self.a)
        state["archive"] = "confirmed"
        self.h.store(self.a, state)
        active = self.rows.pop(self.a)
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)
        self.rows[self.a] = active
        self.assertEqual(self.apply()["members"], 3)
        self.assertEqual(self.h.load(self.a)["archive"], "confirmed")

    def test_missing_parent_proof(self):
        self.chain()
        state = self.h.load(self.a)
        state.pop("expected_child")
        self.h.store(self.a, state)
        with self.assertRaises(self.h.Refuse):
            self.apply()
        self.assertFalse(self.mutations)


if __name__ == "__main__":
    unittest.main(verbosity=2)
