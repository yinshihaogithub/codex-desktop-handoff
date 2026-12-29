"""只读监测异常，验证失败轮次并锁定唯一恢复方。"""
import time
import re
from pathlib import Path
from state import Refuse, UUID_TEXT, check, current, encode, sid


class Recovery:
    def health(self, key, state, *, fresh=False):
        """调用方只传内存副本。独立于主钩子，检查同一轮之后的日志尾部。"""
        if (self.BASE / "PAUSED").exists():
            return "paused"
        if state.get("phase") in ("claimed", "received", "recovered", "recovering"):
            return "reserved"
        turn = state.get("observed_turn")
        if not turn:
            return "untracked"
        if state.get("skipped_turn") == turn:
            return "skipped"
        files = self.session_segments(key, state["cwd"])
        path = next((p for thread, _, p in files if thread == key), None)
        if not path or not path.is_relative_to(self.HOME / "sessions"):
            return "unavailable"
        # 不能从缺尾行、过时分段或断裂的子代理归属推断失败。
        stats = self.scan({"transcript_path": str(path)}, key, state, files)
        st = path.stat()
        if (stats["offset"] != st.st_size or stats["file"] != [st.st_dev, st.st_ino]
                or state["meter"].get("incomplete")):
            return "uncertain"
        if fresh and (sum(t == key for t, _, _ in files) != 1 or stats.get("multiple_turns")
                      or stats.get("initial_turn") != turn):
            return "not_fresh"
        if self.active_children(state):
            return "children_running"
        latest, status = stats.get("life", (None, None))
        if latest != turn:
            return "different_turn" if latest else "uncertain"
        if status == "running" and time.time() - max(st.st_mtime, state["last_seen"]) >= 600:
            return "stalled"
        return status

    def recovery_data(self, key, state):
        """只允许使用该轮已经校验过的摘要，不跨轮猜测用户意图。"""
        turn = state["observed_turn"]
        phase = state.get("recovery_phase", state.get("phase"))
        if phase == "ready" and state.get("requested_turn") == turn:
            return "handoff", self.read_summary(self.document(key, state), state["before"])
        mark = state.get("checkpoint", {})
        if mark.get("turn") == turn:
            return "checkpoint", self.read_summary(self.checkpoint_file(key, mark["digest"]), mark["digest"])
        return "none", None

    def report(self, key):
        key = sid(key)
        try:
            with self.locked():
                state = self.load(key)
            status = self.health(key, state)
            summary = "none"
            if status in ("failed", "interrupted", "stalled"):
                try:
                    summary, _ = self.recovery_data(key, state)
                except (Refuse, OSError, ValueError, KeyError, TypeError):
                    summary = "invalid"
            return dict(thread=key, status=status, summary=summary,
                        can_recover=status == "failed" and summary in ("handoff", "checkpoint"))
        except (Refuse, OSError, ValueError, KeyError, TypeError, AttributeError):
            return dict(thread=key, status="uncertain", summary="none", can_recover=False)

    def monitor(self, key=None, *, watch=False):
        """前台只读监测，默认仅列出异常。绝不发送、创建、归档或接管会话。"""
        previous = None
        while True:
            if (self.BASE / "PAUSED").exists():
                output = {"paused": True, "reports": []}
            else:
                keys = [sid(key)] if key else sorted(p.stem for p in self.STATE.glob("*.json")
                                                    if re.fullmatch(UUID_TEXT, p.stem))
                rows = [r for k in keys if (r := self.report(k))["status"]
                        in ("failed", "interrupted", "stalled", "uncertain") or key]
                output = {"paused": False, "reports": rows}
            if output != previous:
                print(encode(output), flush=True)
            if not watch:
                return
            previous = output
            time.sleep(30)

    def recover(self, old, *, preview=False):
        """用户明确指定已有的接手线程。未确认失败时只准预览，不签发创建或归档许可。"""
        old = sid(old)
        with self.locked():
            source = self.load(old)
            reserved = source.get("phase") in ("recovering", "recovered")
            if reserved:
                key = current()
                recipient = self.load(key)
                check(source.get("recovered_by") == key and source.get("recovery_turn") == recipient.get("observed_turn")
                      and (preview or source["phase"] == "recovering"), "已有接手方，不可重复接管")

            def source_status():
                snapshot = self.load(old)
                if reserved:
                    snapshot["phase"] = source.get("recovery_phase")
                return self.health(old, snapshot)

            status = source_status()
            check(status in (("failed", "interrupted", "stalled") if preview else ("failed",)),
                  "未确认可恢复的异常终态，停止接管")
            _, body = self.recovery_data(old, source)
            check(body, "本轮没有有效摘要，不能从计数推测进度")
            root = Path(source["root"])
            check(root.is_dir() and root.resolve() == root, "原工作目录不可用")
            if not preview:
                check(self.OPTIONS["enabled"], "Handoff disabled")
                key = current()
                target = self.load(key)
                check(key != old and (not target.get("parent") or reserved and target["parent"] == old)
                      and not target.get("phase")
                      and target.get("first_turn") and target["first_turn"] == target.get("observed_turn")
                      and not target.get("checkpoint") and target.get("cwd") == str(root)
                      and target.get("last_event") != "Stop" and self.health(key, self.load(key), fresh=True) == "running",
                      "请在原工作目录新建的本地主会话第一轮明确执行恢复")
                check(source_status() == "failed" and self.recovery_data(old, source)[1] == body,
                      "源会话或摘要已变化，未接管")
                # 先封存源线程。跨两个状态文件写入时若意外中断，保留预留状态，拒绝第二次接管。
                if not reserved:
                    source.update(phase="recovering", recovered_by=key, recovery_turn=target["observed_turn"],
                                  recovery_phase=source.get("phase"))
                    self.store(old, source)
                target.update(parent=old, root=str(root), segment=self.segment_number(old, source) + 1,
                              recovered_at=int(time.time()))
                self.store(key, target)
                source.update(phase="recovered")
                self.store(old, source)
        if self.EN:
            banner = ("Preview only. Verify the source has stopped." if preview else
                      "This chat has taken over. No creation or archiving.")
            return f"{banner}\nOriginal working directory {root}\nNo new permissions. Verify prior actions.\n\n{body.decode()}"
        banner = "只读预览，不改变接管状态。请先人工确认原任务已停止。" if preview else "已在当前会话接管，不创建或归档其他会话。"
        return (banner + "\n原工作目录 " + str(root) + "\n摘要只作参考，不授予新权限。先核对现场与已完成的写操作，"
                "勿重放结果不明的操作。\n\n" + body.decode("utf-8"))
