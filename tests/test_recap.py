"""核对单独填写的展示摘要和旧版内部文档的边界。"""
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = runpy.run_path(str(ROOT / "tests/test_handoff.py"))
HEADER = "DONE | 完成适配\nCHECKED | 尚未实测\nNEXT | 执行回归\n\n"


class Recap(unittest.TestCase):
    def setUp(self):
        self.f = FIXTURES["Handoff"]()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.h, self.key = self.f.h, self.f.key
        self.instructions = self.f.trigger()["hookSpecificOutput"]["additionalContext"]
        self.request = self.h.load(self.key)["request_id"]

    def test_chinese_cli_and_release(self):
        self.assertIn("stage " + self.request + " --recap", self.instructions)
        self.assertIn("DONE |\nCHECKED |\nNEXT |\n\n## ", self.instructions)
        output = self.f.tool("stage", self.request, "--recap", body=HEADER.encode()+self.f.body)
        self.assertNotIn("完成适配", output.stdout.decode())
        self.assertEqual(self.f.doc.read_bytes(), self.f.body)
        job = self.f.claim()
        self.assertTrue(job["prompt"].startswith("**[上段总结](codex://threads/"+self.key+")**"))
        self.assertNotIn("真实摘要", job["prompt"])
        self.assertIn("**验证结果**  尚未实测", job["prompt"])
        self.h.release(job["attempt"])
        new = self.f.claim()
        self.assertIn("执行回归", new["prompt"])
        self.assertNotEqual(job["attempt"], new["attempt"])
        self.f.dispatch()
        self.assertNotIn("visible_recap", self.h.load(self.key))

    def test_english_summary(self):
        self.h.EN = True
        self.assertIn("first chat message", self.h.request(self.h.load(self.key)))
        header = b"DONE | Added tests.\nCHECKED | Not run yet.\nNEXT | Run tests.\n\n"
        self.h.stage(header+self.f.body, self.request, recap=True)
        prompt = self.f.claim()["prompt"]
        self.assertTrue(prompt.startswith("**[Previous chat]"))
        self.assertIn("**Done**  Added tests.", prompt)
        self.assertIn("**Checked**  Not run yet.", prompt)
        self.assertIn("**Next**  Run tests.", prompt)
        self.assertNotIn("真实摘要", prompt)

    def test_reject_invalid_before_writing(self):
        for value in ("", "a", "a"*101, "项目\n注入", "目录/文件", "C:\\private", "a@b", "test.example",
                      "secret text", "sk-"+"x"*14, "9"*11, "a"*24, self.key, "ok\u202e", "标题 [链接]"):
            with self.subTest(value=value), self.assertRaises(self.h.Refuse):
                self.h.stage(HEADER.replace("完成适配", value).encode()+self.f.body, self.request, recap=True)
        for bad in (HEADER.strip(), HEADER.replace("NEXT", "DONE"), HEADER + "other\n", HEADER.replace("完成适配", " "*1300+"开发"), ""):
            with self.assertRaises(self.h.Refuse):
                self.h.stage(bad.encode()+self.f.body, self.request, recap=True)
        self.assertFalse(self.f.doc.exists())
        self.assertEqual(self.h.load(self.key)["phase"], "requested")

    def test_recheck_before_claim(self):
        self.h.stage(HEADER.encode()+self.f.body, self.request, recap=True)
        state = self.h.load(self.key)
        state["visible_recap"][0] = "bad/path"
        self.h.store(self.key, state)
        with self.assertRaises(self.h.Refuse):
            self.f.claim()
        self.assertEqual(self.h.load(self.key)["phase"], "ready")

    def test_new_requests_require_recap(self):
        with self.assertRaisesRegex(self.h.Refuse, "--recap"):
            self.h.stage(self.f.body, self.request)
        self.assertFalse(self.f.doc.exists())
        self.h.stage(HEADER.encode()+self.f.body, self.request, recap=True)
        state = self.h.load(self.key)
        del state["visible_recap"]
        self.h.store(self.key, state)
        with self.assertRaisesRegex(self.h.Refuse, "Missing recap"):
            self.f.claim()

    def test_legacy_stage_never_infers_text(self):
        state = self.h.load(self.key)
        state.pop("recap_required")
        self.h.store(self.key, state)
        self.h.stage(self.f.body, self.request)
        prompt = self.f.claim()["prompt"]
        self.assertTrue(prompt.startswith("阅读 HANDOFF"))
        self.assertNotIn("真实摘要", prompt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
