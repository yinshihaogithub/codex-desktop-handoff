"""校验摘要并按内容保存检查点。"""
import hashlib
import re
import time
from state import MAX_DOC, RISK, SECTIONS as ZH_SECTIONS, atomic, check, current, sid

EN_SECTIONS = ("Goal and acceptance criteria", "Completed changes", "Verification and actual results",
               "Remaining work and first next step", "Constraints and known pitfalls")


class Checkpoint:
    def checkpoint_file(self, key, fingerprint, *, create=False):
        check(isinstance(fingerprint, str) and re.fullmatch("[0-9a-f]{64}", fingerprint),
              "检查点标识异常")
        folder = self.private_folder(self.STATE, sid(key), create=create)
        return self.private_folder(folder, "checkpoints", create=create) / (fingerprint + ".md")

    def read_summary(self, path, expected):
        check(expected and self.digest(path) == expected, "摘要缺失或已变化，保留现场")
        data = path.read_bytes()
        check(hashlib.sha256(data).hexdigest() == expected, "读取时文件有变化")
        self.validate(data)
        return data

    def checkpoint(self, body, reason="milestone"):
        """先写不可变文件，再原子更新指针。中断或校验失败不会损坏上一版。"""
        key = current()
        check(self.OPTIONS["enabled"] and self.CFG["checkpoint"]["enabled"], "Checkpoints disabled")
        check(reason in (*self.MARKS, "milestone", "forecast"), "未知检查点阶段")
        check(len(body) <= 8192, "检查点应简短，最多 8 KiB")
        self.validate(body)
        with self.locked():
            check(not (self.BASE / "PAUSED").exists(), "自动交接已暂停")
            state = self.load(key)
            turn = state.get("observed_turn")
            check(turn and state.get("skipped_turn") != turn and not state.get("phase")
                  and state.get("last_event") != "Stop", "当前会话不可保存检查点")
            rounds = self.totals(state)[0]
            if reason != "milestone":
                check(reason in state.get("notices", []), "尚未到达该检查点")
            fingerprint = hashlib.sha256(body).hexdigest()
            path = self.checkpoint_file(key, fingerprint, create=True)
            if self.digest(path) is None:
                atomic(path, body)
            self.read_summary(path, fingerprint)
            last = state.get("checkpoint", {})
            if last.get("digest") == fingerprint and last.get("turn") == turn:
                return "检查点内容未变化"
            recent = [fingerprint, last.get("digest"), *state.get("recent_checkpoints", [])]
            state["recent_checkpoints"] = list(dict.fromkeys(k for k in recent if k))[:self.KEEP_VERSIONS]
            state["checkpoint"] = {"digest": fingerprint, "rounds": rounds, "turn": turn,
                                   "reason": reason, "saved_at": int(time.time())}
            self.store(key, state)
        return "已保存本会话检查点"

    def checkpoint_hint(self, reason):
        sections = "\n\n".join("## " + h for h in self.SECTIONS)
        if self.EN:
            return (f"\nIf still working, save a redacted standalone checkpoint of up to 8 KiB. Fill each section. "
                    f"No secrets, personal data, code or transcripts.\n{self.command()} checkpoint {reason} <<'CHECKPOINT_END'\n"
                    f"{sections}\nCHECKPOINT_END")
        return (f"\n本段到达 {reason} 检查点。任务仍需继续且有新进展时，先保存可独立恢复的简短摘要。"
                "若已完成、暂停、取消、待用户决定、无权执行或正在等待子代理，勿打断原约束。"
                "每节一两句，写明真实验证和下一步，只写脱敏的相对路径及结论，禁止复制对话、源码、"
                "工具输入输出、凭据或私有资料。最多 8 KiB。这一步不创建会话。用 tools.exec_command 执行\n"
                f"{self.command()} checkpoint {reason} <<'CHECKPOINT_END'\n{sections}\nCHECKPOINT_END")

    def notice(self, state, event, prediction):
        """跳过多档时合并为一次，保存成功与发出提醒分别记录。"""
        n = self.totals(state)[0]
        if not self.CFG["checkpoint"]["enabled"]:
            return ""
        sent = state.setdefault("notices", [])
        reason = None
        for mark in self.MARKS:
            if n >= int(mark) and mark not in sent:
                sent.append(mark)
                reason = mark
        if prediction.get("warning") and "forecast" not in sent:
            sent.append("forecast")
            reason = reason or "forecast"
        # 常见工具有时只报告 exec。里程碑由模型判断，绝不解析命令或输出猜测是否成功。
        if (event.get("tool_name") == "apply_patch" and "patch" not in sent
                and event["hook_event_name"] == "PostToolUse"):
            sent.append("patch")
            reason = reason or "milestone"
        if reason:
            state["milestone_briefed"] = True
            return self.checkpoint_hint(reason)
        if not state.get("milestone_briefed"):
            state["milestone_briefed"] = True
            if self.EN:
                return self.checkpoint_hint("milestone")
            return ("\n长任务在完成重要改动、关键验证或部署等里程碑后，如仍有工作，主动用 tools.exec_command 执行 "
                    f"{self.command()} checkpoint milestone，通过标准输入保存不超过 8 KiB 的简短脱敏摘要。"
                    "依次使用五个 ## 标题，每节一两句，完整覆盖最新进度。标题为「" +
                    "」「".join(self.SECTIONS) + "」。不复制聊天、源码、凭据或工具输出。短问答、已完成或暂停时跳过。")
        return ""

    def validate(self, body):
        check(0 < len(body) <= MAX_DOC, "交接内容为空或超过 32 KiB")
        text = body.decode("utf-8")
        matches = list(re.finditer(r"(?m)^##[ \t]+([^\r\n]+)", text))
        check([m[1].strip() for m in matches] in (list(ZH_SECTIONS), list(EN_SECTIONS)), "需要五个规定的二级标题，顺序保持一致")
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            check(text[m.end():end].strip(), "交接中存在空章节")
        check(not RISK.search(text) and "\x00" not in text, "含疑似敏感内容，请脱敏后重写")
