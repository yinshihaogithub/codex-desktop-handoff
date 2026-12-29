"""分组策略覆盖旧配置迁移、原生接口、交接验证和失败回执。"""
import contextlib
import json
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
GROUP = runpy.run_path(str(ROOT/"src/group.py"))
FIXTURES = runpy.run_path(str(ROOT/"tests/test_handoff.py"))
parse = runpy.run_path(str(ROOT/"src/settings.py"))["parse"]


class Config(unittest.TestCase):
    raw = (ROOT/"examples/group.zh-CN.toml").read_bytes()

    def test_legacy(self):
        for value, expected in [(b"true","archive"), (b"false","keep")]:
            cfg = parse(self.raw.replace(b'history_mode = "group"', b"auto_archive = "+value))
            self.assertEqual(cfg["handoff"]["history_mode"], expected)
            self.assertNotIn("auto_archive", cfg["handoff"])

    def test_bad_values(self):
        for change in (b"auto_archive = 1", b'history_mode = "other"', b"history_mode = true",
                       b'history_mode = "keep"\nauto_archive = true', b''):
            with self.assertRaises(ValueError):
                parse(self.raw.replace(b'history_mode = "group"', change))
        with self.assertRaises(ValueError):
            parse(self.raw.replace(b"auto_create = true", b"auto_create = false"))


class Desktop:
    """模拟按编号过滤的未归档列表，不接受多余的写操作。"""
    def __init__(self, old, child):
        self.group = {"id":str(uuid4()), "name":"原有分组"}
        self.rows = {k:dict(id=k, section=None, source="vscode", name="原始标题") for k in (old,child)}
        self.moves, self.creates, self.renamed = [], [], []
        self.ignore_move = False

    def call(self, method, params):
        if method == "thread/list":
            assert params["archived"] is False and len(params["includedThreadIds"]) == 2
            return {"data":[dict(t) for t in self.rows.values() if t["id"] in params["includedThreadIds"]]}
        if method == "threadSection/list":
            return {"data":[dict(self.group)]}
        if method == "threadSection/create":
            self.creates.append(params["name"])
            self.group["name"] = params["name"]
            return {"section":dict(self.group)}
        if method == "thread/section/move":
            self.moves.append(params["threadId"])
            assert params["sectionId"] == self.group["id"]
            if not self.ignore_move:
                self.rows[params["threadId"]]["section"] = dict(self.group)
            return {}
        if method == "thread/name/set":
            self.renamed.append(params["threadId"])
            self.rows[params["threadId"]]["name"] = params["name"]
            return {}
        raise AssertionError(method)


class Sections(unittest.TestCase):
    def setUp(self):
        self.a, self.b = str(uuid4()), str(uuid4())
        self.desktop = Desktop(self.a, self.b)

    def arrange(self, **kwargs):
        return GROUP["arrange"](self.desktop.call, self.a, self.b, "本段工作", **kwargs)

    def test_create_and_order(self):
        self.assertEqual(self.arrange(), self.desktop.group["id"])
        self.assertEqual(self.desktop.creates, ["本段工作"])
        self.assertEqual(self.desktop.moves, [self.a,self.b])
        self.arrange()
        self.assertEqual(self.desktop.moves, [self.a,self.b])

    def test_inherit_existing(self):
        self.desktop.rows[self.a]["section"] = self.desktop.group
        self.arrange(expected=self.desktop.group["id"])
        self.assertEqual(self.desktop.moves, [self.b])
        self.assertFalse(self.desktop.creates)

    def test_other_section(self):
        self.desktop.rows[self.b]["section"] = self.desktop.group
        with self.assertRaises(GROUP["GroupError"]):
            self.arrange()
        self.assertFalse(self.desktop.creates or self.desktop.moves)

    def test_changed_or_removed(self):
        with self.assertRaises(GROUP["GroupError"]):
            self.arrange(expected=str(uuid4()))
        self.assertFalse(self.desktop.moves or self.desktop.creates)

    def test_missing_or_archived(self):
        self.desktop.rows.pop(self.a)
        with self.assertRaises(GROUP["GroupError"]):
            self.arrange()
        self.assertFalse(self.desktop.creates or self.desktop.moves)

    def test_move_unconfirmed(self):
        self.desktop.ignore_move = True
        with self.assertRaises(GROUP["GroupError"]):
            self.arrange()
        self.assertEqual(self.desktop.moves, [self.a])

    def test_preserve_custom_title(self):
        self.arrange(rename=("自动生成", "新标题"))
        self.assertFalse(self.desktop.renamed)
        self.arrange(rename=("原始标题", "新标题"))
        self.assertEqual(self.desktop.renamed, [self.a])
        self.assertEqual(self.desktop.rows[self.a]["name"], "新标题")


    def test_interruption_before_second_move(self):
        log = {}
        def save(value):
            if value.get("source_moved") and not value.get("child_moved"):
                raise OSError("fixture")
        with self.assertRaises(OSError):
            self.arrange(journal=log, save=save)
        self.assertTrue(log["section_created"] and log["source_moved"])
        self.assertEqual(self.arrange(journal=dict(log), repair=True, preview=True), ["child"])
        self.assertEqual(self.desktop.moves, [self.a])
        self.arrange(journal=log, repair=True)
        self.assertEqual(self.desktop.moves, [self.a, self.b])
        self.assertEqual(len(self.desktop.creates), 1)

    def test_interruption_after_create(self):
        log = {}
        def save(value):
            if value.get("section_created"):
                raise OSError("fixture")
        with self.assertRaises(OSError):
            self.arrange(journal=log, save=save)
        self.arrange(journal=log, repair=True)
        self.assertEqual(self.desktop.moves, [self.a, self.b])
        self.assertEqual(len(self.desktop.creates), 1)

    def test_unknown_create_does_not_recreate(self):
        with self.assertRaisesRegex(GROUP["GroupError"], "creation_unverified"):
            self.arrange(journal={"inflight":"create"}, repair=True)
        self.assertFalse(self.desktop.creates or self.desktop.moves)

    def test_no_repeat_after_manual_move_or_timeout(self):
        self.desktop.rows[self.a]["section"] = self.desktop.group
        for log in ({"inflight":"child"}, {"child_moved":True}):
            with self.assertRaises(GROUP["GroupError"]):
                self.arrange(journal=log, repair=True)
        self.assertFalse(self.desktop.creates or self.desktop.moves)

    def test_unknown_title_does_not_overwrite_user(self):
        for item in self.desktop.rows.values():
            item["section"] = self.desktop.group
        self.arrange(journal={"inflight":"title"}, repair=True, rename=("自动生成", "新标题"))
        self.assertFalse(self.desktop.renamed)

    def test_backfill_from_verified_later_section(self):
        self.desktop.rows[self.b]["section"] = self.desktop.group
        with self.assertRaises(GROUP["GroupError"]):
            self.arrange(repair=True, anchor=str(uuid4()))
        self.assertEqual(self.arrange(repair=True, preview=True, anchor=self.desktop.group["id"]), ["source"])
        self.assertFalse(self.desktop.moves)
        self.arrange(repair=True, anchor=self.desktop.group["id"])
        self.assertEqual(self.desktop.moves, [self.a])
        self.assertFalse(self.desktop.creates)

    def test_missing_created_section(self):
        log = {"section_created":True, "section_id":str(uuid4())}
        with self.assertRaisesRegex(GROUP["GroupError"], "section_missing"):
            self.arrange(journal=log, repair=True)
        self.assertFalse(self.desktop.creates or self.desktop.moves)


class Receive(unittest.TestCase):
    def setUp(self):
        self.f = FIXTURES["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h, self.old = self.f.h, self.f.key
        self.h.OPTIONS["history_mode"] = "group"
        event = self.f.trigger()
        self.assertIn("'TOPIC'", event["hookSpecificOutput"]["additionalContext"])
        self.req = self.h.load(self.old)["request_id"]

    def test_topic_validation(self):
        for topic in [None, "", "TOPIC", "x"*41, "正文\n换行", "a/b", "12345678901 "]:
            with self.assertRaises(self.h.Refuse):
                self.h.stage(self.f.body, self.req, topic)
        self.assertEqual(self.h.load(self.old)["phase"], "requested")

    def test_changed_policy(self):
        self.h.stage(self.f.body, self.req, "任务分组")
        self.h.OPTIONS["history_mode"] = "archive"
        with self.assertRaises(self.h.Refuse):
            self.f.claim()

    def do_receive(self, fail):
        self.h.stage(self.f.body, self.req, "任务分组")
        job = self.f.claim()
        self.assertEqual(job["title"], "【第2段】任务分组")
        self.assertNotIn("archive-check", job["prompt"])
        ticket = self.h.load(self.old)["ticket"]
        child = self.f.bind()
        os.environ["CODEX_THREAD_ID"] = child
        desk = Desktop(self.old,child)
        desk.ignore_move = fail
        (self.f.base/"installation.json").write_text(json.dumps({"codex_bin":"test"}))
        fake = {**GROUP, "server":lambda *_:contextlib.nullcontext(desk.call)}
        with patch.object(self.h.runpy,"run_path",return_value=fake):
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.old,"wrong")
            self.assertFalse(desk.creates)
            received = self.h.receive(self.old,ticket)
            with self.assertRaises(self.h.Refuse):
                self.h.receive(self.old,ticket)
            with self.assertRaises(self.h.Refuse):
                self.h.archive_previous(self.old)
        self.assertEqual(len(desk.creates), 1)
        self.assertEqual("未确认" in received,fail)
        self.assertIn(self.f.body.decode(),received)
        parent, new = self.h.load(self.old), self.h.load(child)
        self.assertEqual(parent["archive"],"disabled")
        self.assertEqual(parent["group_result"],new["group_receipt"])
        self.assertEqual(new["group_receipt"]["status"],"unconfirmed" if fail else "confirmed")
        if not fail:
            self.assertIn("已核实侧栏分组", received)
            self.assertIn(desk.group["name"], received)
            self.assertEqual(new["section_id"],desk.group["id"])
            self.assertEqual(new["generated_title"],job["title"])

    def test_group_repair_and_scan_are_pair_scoped(self):
        self.h.stage(self.f.body, self.req, "分组恢复")
        self.f.claim()
        child = self.f.bind()
        os.environ["CODEX_THREAD_ID"] = child
        desk = Desktop(self.old, child)
        (self.f.base / "installation.json").write_text(json.dumps({"codex_bin":"test"}))
        def interrupted(method, params):
            if method == "thread/list" and desk.moves == [self.old]:
                raise GROUP["GroupError"]("disconnected")
            return desk.call(method, params)
        fake = dict(GROUP, server=lambda *_: contextlib.nullcontext(interrupted))
        with patch.object(self.h.runpy, "run_path", return_value=fake):
            warning = self.h.receive(self.old, self.h.load(self.old)["ticket"])
            self.assertIn("source/disconnected", warning)
            prior = self.h.load(self.old)
            self.assertEqual(prior["group_result"]["inflight"], "source")
            fake["server"] = lambda *_: contextlib.nullcontext(desk.call)
            self.assertEqual(self.h.group_scan(child)[0]["result"]["missing"], ["child"])
            self.assertEqual(self.h.load(self.old), prior)
            with self.assertRaises(self.h.Refuse):
                self.h.grouping(self.old, str(uuid4()), repair=True)
            receipt = self.h.grouping(self.old, child, repair=True)
            self.assertTrue(receipt["source_moved"] and receipt["child_moved"])
            self.assertEqual(receipt["status"], "confirmed")
            self.assertEqual(self.h.group_scan(child)[0]["result"]["missing"], [])
            self.assertEqual(desk.moves, [self.old, child])
            self.assertEqual(len(desk.creates), 1)
            self.assertEqual(self.h.load(child)["group_receipt"], receipt)

    def test_success(self):
        self.do_receive(False)

    def test_failure_preserves_receipt(self):
        self.do_receive(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
