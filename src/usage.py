"""按已核实的日志归属合并主会话与子代理用量。"""
import contextlib
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from state import ROLLOUT, Refuse, check, sid


class Segments(list):
    """日志和缺失的索引证据一同传递，防止下一步把缺失当作结束。"""

    def __init__(self, files, index):
        super().__init__(files)
        found = {(thread, parent): set() for thread, parent, _ in self}
        for thread, parent, path in self:
            found[thread, parent].add(path)
        self.missing = {thread for (thread, parent), path in index.items()
                        if (thread, parent) not in found or path and path not in found[thread, parent]}


class Usage:
    def count_record(self, rec, s, key):
        typ = rec.get("type")
        p = rec.get("payload") or {}
        if not isinstance(p, dict):
            return
        kind = p.get("type")
        usage = {}
        if typ == "response_item":
            if kind == "message" and p.get("role") == "assistant":
                s["messages"] += 1
            elif kind in ("function_call", "custom_tool_call", "local_shell_call",
                          "web_search_call", "image_generation_call", "computer_call"):
                # 不计算对应的输出、推理片段及 event_msg 的重复镜像。
                call = p.get("call_id") or p.get("id")
                if call:
                    call = hashlib.sha256(str(call).encode()).hexdigest()
                if not call or call not in s["recent"]:
                    s["calls"] += 1
                    if call:
                        s["recent"][call] = True
        elif typ == "token_usage_record" and p.get("thread_id", key) == key:
            usage = p.get("usage") or {}
        elif typ == "event_msg" and kind == "token_count":
            usage = (p.get("info") or {}).get("last_token_usage") or {}
        if usage:
            n = usage.get("total_tokens") or (usage.get("input_tokens", 0) + usage.get("output_tokens", 0))
            if isinstance(n, int) and n > 0:
                s["tokens"] = n

    @contextlib.contextmanager
    def open_rollout(self, path, *, archived=False):
        folders = ("sessions", "archived_sessions") if archived else ("sessions",)
        match = ROLLOUT.fullmatch(path.name)
        check(match and any(path.is_relative_to(self.HOME / folder) for folder in folders)
              and path.resolve(strict=True) == path and path.is_file(), "不属于本地会话")
        with path.open("rb") as f:
            first = json.loads(f.readline())
            m = first["payload"]
            thread = match["thread"]
            check(first["type"] == "session_meta" and m.get("id") == thread
                  and m.get("originator") == "Codex Desktop", "会话日志头不匹配")
            if m.get("thread_source") == "subagent":
                check(sid(m.get("session_id")) != thread and sid(m.get("parent_thread_id")) != thread,
                      "子会话归属异常")
            else:
                # 兼容没有显式 session_id 的旧单编号日志。双编号必须有完整的归属证据。
                check(m.get("thread_source") in ("user", "agent_created_thread")
                      and m.get("source") == "vscode" and not m.get("parent_thread_id")
                      and m.get("session_id", None if match["suffix"] else thread) == thread,
                      "非目标会话")
            yield f, m

    def indexed_family(self, key):
        """索引限定候选线程和直接父边，rollout_path 仅指向每个线程的一份日志。"""
        db = self.HOME / "state_5.sqlite"
        if db.is_file():
            try:
                with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.15)) as conn:
                    rows = conn.execute("""
                        WITH RECURSIVE family(id, parent) AS (
                          VALUES(?, NULL) UNION SELECT child_thread_id, parent_thread_id
                          FROM thread_spawn_edges e JOIN family f ON e.parent_thread_id = f.id
                        ) SELECT f.id, f.parent, t.rollout_path
                          FROM family f LEFT JOIN threads t ON t.id = f.id
                    """, (key,)).fetchall()
                if any(t == key and path for t, _, path in rows):
                    return {(t, parent): Path(path) if path else None for t, parent, path in rows}
            except sqlite3.Error:
                pass
        return {}

    def session_segments(self, key, cwd=None):
        """返回已验证的 (线程、直接父线程、路径)，同一线程可以有多份日志。"""
        index = self.indexed_family(key)
        threads = {t for t, _ in index}
        by_parent = {}
        for folder in ("sessions", "archived_sessions"):
            for path in (self.HOME / folder).rglob("rollout-*.jsonl"):
                match = ROLLOUT.fullmatch(path.name)
                if not match or (index and match["thread"] not in threads):
                    continue
                try:
                    with self.open_rollout(path, archived=True) as (_, m):
                        thread, parent = m["id"], m.get("parent_thread_id")
                        if (m.get("session_id", thread) != key or (thread == key) != (parent is None)
                                or (index and (thread, parent) not in index)):
                            continue
                        if thread == key and cwd and Path(m["cwd"]).resolve() != Path(cwd):
                            continue
                        by_parent.setdefault(parent, []).append((thread, parent, path))
                except (OSError, KeyError, TypeError, ValueError, AttributeError, Refuse):
                    continue
        # 没有索引时也必须能沿着日志头的父边回到指定主线程，排除孤立或循环的子树。
        files = by_parent.get(None, [])
        pending = [key]
        while pending:
            for item in by_parent.pop(pending.pop(), ()):
                files.append(item)
                pending.append(item[0])

        def priority(item):
            t, parent, path = item
            return index.get((t, parent)) == path, ROLLOUT.fullmatch(path.name)["stamp"] or "", path.name

        return Segments(sorted(files, key=priority, reverse=True), index)

    def session_files(self, key):
        """保留原有查询接口，每个线程只返回首选路径。统计时使用全部分段。"""
        current = {}
        for thread, _, path in self.session_segments(key):
            current.setdefault(thread, path)
        return current

    def track_usage(self, rec, meter, root, thread, cursor):
        if rec.get("type") != "token_usage_record":
            return
        p = rec.get("payload") or {}
        response = p.get("response_id")
        if p.get("thread_id") != thread or p.get("session_id") != root:
            return
        if not isinstance(response, str) or not response:
            cursor["unidentified"] = True
            return
        # 仅保存不可逆的响应标识摘要。主子记录重复时主记录优先。
        digest_id = hashlib.sha256(response.encode()).hexdigest()
        if thread == root or digest_id not in meter["ids"]:
            meter["ids"][digest_id] = thread == root
        cursor["coverage"][digest_id] = True

    def update_estimate(self, meter, path, cursor, thread):
        """只为已观察到的缺号历史估算，完整编号的一个响应可包含任意多个工具调用。"""
        slot = hashlib.sha256(path.name.encode()).hexdigest()
        counter = meter.setdefault("counter_files", {}).setdefault(
            slot, dict(thread=thread, calls={}, ids={}, messages=0, call_floor=0, legacy=False, unidentified=False))
        counter["calls"].update(dict.fromkeys(cursor.get("recent", ()), True))
        counter["ids"].update(cursor.get("coverage", {}))
        counter["messages"] = max(counter["messages"], cursor.get("messages", 0))
        counter["call_floor"] = max(counter["call_floor"], cursor.get("calls", 0), len(counter["calls"]))
        actions = counter["messages"] + counter["call_floor"]
        counter["unidentified"] |= cursor.get("unidentified", False)
        # 旧版仅缓存最近百次工具编号。已有估算不能因文件替换而降低，重读只补去重证据。
        if (not cursor.get("coverage") and cursor.get("messages", 0) + cursor.get("calls", 0)
                or counter["unidentified"]):
            counter["legacy"] = True
        known = len(counter["ids"])
        if not counter["unidentified"] and known >= max(counter["messages"], counter["call_floor"]):
            counter["legacy"] = False
        estimates = meter.setdefault("estimates", {})
        if counter["legacy"]:
            estimates[slot] = max(actions, known, 1)
        else:
            estimates.pop(slot, None)

    def estimated_total(self, meter):
        """同一线程的日志分段可能复制前缀，重复工具编号只计算一次。"""
        calls = set()
        other = 0
        estimates = meter.get("estimates", {})
        for slot, estimate in estimates.items():
            counter = meter.get("counter_files", {}).get(slot)
            if counter is None:
                # 尚未找到的旧分段只保留已有估算，不假定其编号与别段重叠。
                other += estimate
                continue
            calls.update((counter["thread"], call) for call in counter["calls"])
            other += counter["messages"] + counter["call_floor"] - len(counter["calls"])
        return max(len(calls) + other, max(estimates.values(), default=0))

    def scan_related(self, key, meter, files, active, main):
        """其他分段只补充响应编号，不能覆盖当前主日志的上下文、工作目录或思考强度。"""
        cursors = meter.setdefault("segments", {})
        # 父边 open 也可能代表已结束的子代理。按首选分段中最后的任务事件判断。
        # 旧游标没有生命周期信息，首次回读一次，不丢弃已去重的响应。
        activity, latest = {}, {}
        seen_slots = set()
        uncertain = set(getattr(files, "missing", ()))
        previous = set(meter.get("running_threads", ()))
        prior_slots = meter.get("running_segments", {})
        unresolved = set(meter.get("unresolved_segments", ()))
        pending = set()
        if meter.get("active_children") and "running_threads" not in meter:
            # 升级时旧版只保存了活跃总数。仍在运行的旧分段若消失，不能当作已结束。
            unresolved.update(slot for slot, cursor in cursors.items() if cursor.get("running"))
        for thread, parent, path in files:
            if path == active:
                continue
            slot = hashlib.sha256(path.name.encode()).hexdigest()
            try:
                with self.open_rollout(path, archived=True) as (f, m):
                    if (m["id"] != thread or m.get("session_id", thread) != key
                            or m.get("parent_thread_id") != parent):
                        meter["incomplete"] = True
                        continue
                    if thread == key and (m["thread_source"] != main["thread_source"]
                                          or m.get("cwd") != main["cwd"]):
                        continue
                    st = os.fstat(f.fileno())
                    identity = [st.st_dev, st.st_ino]
                    cursor = cursors.get(slot, {})
                    if "coverage" in cursor:
                        self.update_estimate(meter, path, cursor, thread)
                    if (cursor.get("file") == identity and "running" in cursor and "coverage" in cursor
                            and isinstance(cursor.get("recent"), dict) and f.tell() <= cursor["offset"] <= st.st_size):
                        f.seek(cursor["offset"])
                    else:
                        cursor = cursors[slot] = dict(file=identity, offset=f.tell(), running=None,
                                                     coverage={}, messages=0, calls=0, recent={})
                    while line := f.readline():
                        if not line.endswith(b"\n"):
                            meter["incomplete"] = True
                            break
                        if (b'"token_usage_record"' in line or b'"response_item"' in line
                                or (thread != key and b'"event_msg"' in line)):
                            rec = json.loads(line)
                            if rec.get("type") == "event_msg" and thread != key:
                                kind = (rec.get("payload") or {}).get("type")
                                if kind in ("task_started", "task_complete", "turn_aborted"):
                                    cursor["running"] = kind == "task_started"
                            elif rec.get("type") == "response_item":
                                self.count_record(rec, cursor, thread)
                            else:
                                self.track_usage(rec, meter, key, thread, cursor)
                        cursor["offset"] = f.tell()
                    self.update_estimate(meter, path, cursor, thread)
                    if os.fstat(f.fileno()).st_size != cursor["offset"]:
                        meter["incomplete"] = True
                        if thread != key:
                            pending.add(slot)
                    if thread != key:
                        seen_slots.add(slot)
                        if path.is_relative_to(self.HOME / "sessions") and activity.get(thread) is None:
                            if (thread not in activity and cursor["running"] is None and not cursor["coverage"]
                                    and not cursor["messages"] and not cursor["calls"]):
                                # 刚建好文件还未写入首个生命周期事件，不能视为空闲。
                                pending.add(slot)
                            activity[thread] = cursor["running"]
                            latest[thread] = slot
            except (Refuse, KeyError, ValueError, TypeError, OSError, AttributeError):
                meter["incomplete"] = True
                if thread != key:
                    pending.add(slot)
        # 旧分段的终态或归档不能证明消失的活跃分段也已结束。
        running = {thread for thread, value in activity.items() if value}
        lost = {thread for thread in previous
                if (thread in prior_slots and prior_slots[thread] not in seen_slots)
                or (thread not in prior_slots and thread not in activity)
                or (thread in activity and activity[thread] is None)}
        unresolved.difference_update(seen_slots)
        unresolved.update(pending)
        if lost or uncertain or unresolved:
            meter["incomplete"] = True
        meter["unresolved_segments"] = sorted(unresolved)
        meter["running_segments"] = {t: prior_slots[t] for t in lost if t in prior_slots}
        meter["running_segments"].update({t: latest[t] for t in running})
        meter["running_threads"] = sorted(running | lost)
        meter["active_children"] = len(meter["running_threads"])

    def totals(self, state):
        meter = state.get("meter", {})
        ids = meter.get("ids", {})
        stats = state.get("stats", {})
        estimate = meter.get("estimate", stats.get("messages", 0) + stats.get("calls", 0) if not ids else 0)
        # 编号可能与工具记录重叠，严禁简单相加。覆盖不全时保留估算标识并停止速率预测。
        if estimate or not ids:
            return max(estimate, len(ids)), None, None
        main = sum(ids.values())
        return len(ids), main, len(ids) - main

    def refresh_status(self, key, state, files=None):
        # 查询旧会话时在内存中重建，不改写用户的计数、交接或归档记录。
        if not state or state.get("phase") == "received":
            return
        files = self.session_segments(key, state.get("cwd")) if files is None else files
        active = next((path for thread, _, path in files
                       if thread == key and path.is_relative_to(self.HOME / "sessions")), None)
        if active:
            try:
                self.scan({"transcript_path": str(active)}, key, state, files)
                return
            except (Refuse, KeyError, TypeError, ValueError, OSError, AttributeError):
                pass
        state["snapshot_stale"] = True

    def child_notice(self, event):
        """子代理只会收到收尾提示，不能申请交接或写入任何主会话状态。"""
        if event.get("hook_event_name") != "PostToolUse":
            return {}
        path = Path(event["transcript_path"])
        with self.open_rollout(path) as (_, meta):
            if meta["thread_source"] != "subagent":
                return {}
            key = meta["session_id"]
            if event["session_id"] not in (meta["id"], key):
                return {}
        with self.locked():
            state = self.load(key)
        if not state or state.get("phase") in ("claimed", "received", "recovering", "recovered"):
            return {}
        files = self.session_segments(key, state.get("cwd"))
        if (meta["id"], meta["parent_thread_id"], path) not in files:
            return {}
        self.select_limits(state)
        self.refresh_status(key, state, files)
        if not state.get("snapshot_stale") and self.totals(state)[0] >= self.CHILD_WRAP:
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                    ("Wrap up now and return results to the parent. Do not start new work." if self.EN else "所属主会话接近交接阈值。请立即收尾并报告现有结果及未完成项，不再启动新工作，由主会话统一交接。")}}
        return {}

    def scan(self, event, key, state, files=None):
        """增量读取完整 JSONL 行。文件替换时重读，并保留已核实的计数证据。"""
        path = Path(event["transcript_path"])
        with self.open_rollout(path) as (f, m):
            # 桌面 create_thread 的接手方为 agent_created_thread，须已有 receive 登记。
            check(m["id"] == key and (m["thread_source"] == "user"
                  or (m["thread_source"] == "agent_created_thread" and state.get("parent"))), "非目标会话")
            root = Path(m["cwd"]).resolve(strict=True)
            check(root.is_dir() and root not in (Path("/"), Path.home()), "缺少项目目录")
            # 接手线程的侧栏目录可能与原任务 root 不同，只对照此线程自己的 cwd。
            check(state.get("cwd", str(root)) == str(root), "本线程的工作目录已变化")
            state.setdefault("root", str(root))
            state["cwd"] = str(root)
            if event.get("model"):
                state["model"] = event["model"]
            st = os.fstat(f.fileno())
            identity = [st.st_dev, st.st_ino]
            # 旧版摘要没有逐文件归属证据。首次升级从可核实的日志重建，保留段号和交接状态。
            if "segments" not in state.get("meter", {}):
                state["meter"] = {"ids": {}, "segments": {}}
                state.pop("stats", None)
            s = state.get("stats", {})
            meter = state["meter"]
            meter.pop("incomplete", None)
            slot = hashlib.sha256(path.name.encode()).hexdigest()
            if "coverage" in s and (s.get("file") == identity or s.get("slot") == slot):
                self.update_estimate(meter, path, s, key)
            if ("coverage" not in s or not isinstance(s.get("recent"), dict) or "life" not in s
                    or s.get("file") != identity or not f.tell() <= s.get("offset", 0) <= st.st_size):
                state.pop("effort", None)
                s = dict(file=identity, slot=slot, offset=f.tell(), messages=0, calls=0, tokens=0, recent={}, life=[None, None], coverage={})
            f.seek(s["offset"])
            while line := f.readline():
                if not line.endswith(b"\n"):
                    break
                rec = json.loads(line)
                if (rec.get("type") == "response_item" and state.get("phase") in ("requested", "ready")
                        and rec["payload"].get("type") in ("custom_tool_call_output", "function_call_output")
                        and rec["payload"].get("output") == "aborted before dispatch"):
                    state["dispatch_aborted"] = True
                if rec.get("type") == "turn_context":
                    state["effort"] = rec["payload"].get("effort")
                if rec.get("type") == "token_usage_record":
                    p = rec["payload"]
                    # 仅无 session_id 的旧日志允许用文件头补全缺失的上下文用量归属。
                    default = key if "session_id" not in m else None
                    if p.get("thread_id", default) != key or p.get("session_id", default) != key:
                        s["offset"] = f.tell()
                        continue
                    self.track_usage(rec, meter, key, key, s)
                self.lifecycle(rec, s)
                self.count_record(rec, s, key)
                s["offset"] = f.tell()
            if files is None:
                files = self.session_segments(key, state["cwd"])
            self.scan_related(key, meter, files, path, m)
            if f.tell() != s["offset"] or os.fstat(f.fileno()).st_size != s["offset"]:
                meter["incomplete"] = True
            self.update_estimate(meter, path, s, key)
            meter["estimate"] = self.estimated_total(meter)
            state.pop("snapshot_stale", None)
            state["stats"] = s
            return s

    def active_children(self, state):
        return state.get("meter", {}).get("active_children", 0)

    def rounds_limit(self, state):
        # 同一轮已发出的交接请求不能因最后一个子代理结束而撤销。
        if state.get("phase") in ("requested", "ready", "claimed", "received"):
            return state.get("trigger_limit", self.ROUNDS)
        return self.PARALLEL_ROUNDS if self.active_children(state) else self.ROUNDS

    def progress(self, state):
        stats = state.get("stats", {})
        rounds, main, child = self.totals(state)
        tokens = stats.get("tokens", 0)
        limit = self.rounds_limit(state)
        parallel = bool(self.active_children(state))
        if rounds >= limit or tokens >= self.TOKENS or state.get("phase") in ("requested", "ready"):
            icon = "🔄"
        elif rounds >= (self.PARALLEL_COLLECT if parallel else self.SOLO_WRAP):
            icon = "🔴"
        elif parallel and rounds >= self.CHILD_WRAP:
            icon = "🟠"
        elif rounds >= (self.PARALLEL_WARN if parallel else self.SOLO_WARN):
            icon = "🟡"
        else:
            icon = "🟢"
        # 向下取整，避免将 179999 显示成已到 180K。首轮尚无用量时不要虚报 0。
        used = "待统计" if not tokens else str(tokens) if tokens < 1000 else f"{tokens // 1000}K"
        if main is None:
            count = f"{rounds}/{limit} 轮（估算）"
        else:
            count = f"{rounds}/{limit} 次 ｜ 主 {main} · 子 {child}"
        if state.get("meter", {}).get("incomplete") or state.get("snapshot_stale"):
            count += "（部分记录未更新）"
        if self.EN:
            detail = f"main {main} + agents {child}" if main is not None else "estimated"
            used = used if tokens else "pending"
            incomplete = " (partial)" if state.get("meter", {}).get("incomplete") or state.get("snapshot_stale") else ""
            return f"{icon} Segment {state['segment']} | {rounds}/{limit} ({detail}) | {used}/{self.TOKENS:,}{incomplete}"
        return f"{icon} 第 {state['segment']} 段会话 ｜ {count} ｜ 上下文 {used}/{self.TOKENS // 1000}K"

    def lifecycle(self, rec, stats):
        """只提取轮次与终态，不留错误详情、消息或命令内容。"""
        data = rec.get("payload")
        if not isinstance(data, dict):
            return
        typ = rec.get("type")
        kind = data.get("type")
        if (typ == "event_msg" and kind == "user_message"
                or typ == "response_item" and kind == "message" and data.get("role") == "user"):
            if stats["life"][1] in ("failed", "completed", "interrupted"):
                stats["life"] = [None, "uncertain"]
            return
        if not data.get("turn_id"):
            if typ == "event_msg" and kind in ("task_started", "task_complete", "turn_aborted"):
                stats["life"] = [None, "uncertain"]
            return
        if typ == "event_msg" and kind == "task_complete":
            outcome = "failed" if data.get("error") else "completed"
        elif typ == "event_msg" and kind == "turn_aborted":
            outcome = "interrupted"
        elif typ == "turn_context" or (typ == "event_msg" and kind == "task_started"):
            outcome = "running"
        else:
            return
        stats.setdefault("initial_turn", data["turn_id"])
        if stats["initial_turn"] != data["turn_id"]:
            stats["multiple_turns"] = True
        stats["life"] = [data["turn_id"], outcome]
