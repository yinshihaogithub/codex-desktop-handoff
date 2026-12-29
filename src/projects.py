"""将已接手的本地线程归入一个项目。项目归属、分区和侧栏展示分别核实。"""
import contextlib
import fcntl
import json
from pathlib import Path
import runpy
import secrets
from state import RISK, Refuse, check, sid


def valid_topic(topic):
    """仅允许可公开在侧栏显示的脱敏短标题。"""
    return (isinstance(topic, str) and 2 <= len(topic) <= 40 and topic.strip() == topic
            and topic != "TOPIC" and any(c.isalnum() for c in topic)
            and all(c.isalnum() or c in " -" for c in topic) and not RISK.search(topic))


def inspect_threads(rpc, keys):
    """必须逐个确认本机未归档会话，避免移动已归档、缺失或其他来源的线程。"""
    result = {}
    for offset in range(0, len(keys), 50):
        ids = keys[offset:offset + 50]
        rows = rpc("thread/list", dict(includedThreadIds=ids, archived=False, modelProviders=[], limit=len(ids)))["data"]
        check(len(rows) == len(ids) and {r["id"] for r in rows} == set(ids)
              and all(r["source"] == "vscode" and "projectId" in r and (r["projectId"] is None or sid(r["projectId"]))
                      and r.get("cwd") for r in rows),
              "Missing or archived thread / 会话缺失、已归档或客户端不支持项目")
        result.update({r["id"]:r for r in rows})
    return result


def project_plan(rpc, keys, root, known, *, inspect_only=False):
    """禁止按标题合并或搬离用户已有的项目。只复用归属有证据的项目。"""
    rows = inspect_threads(rpc, keys)
    assigned = {r["projectId"] for r in rows.values() if r["projectId"] is not None}
    check(len(assigned) <= 1, "Project conflict / 会话已分属不同项目")
    target = sid(known) if known else rows[keys[0]]["projectId"]
    check(not assigned or assigned == {target}, "Project changed / 来源项目已变化")
    if target:
        project = rpc("project/read", {"projectId":target})["project"]
        check(project["id"] == target and root in [r["path"] for r in project["roots"]],
              "Project root mismatch / 项目与工作目录不符")
    elif not inspect_only:
        # 未分配的会话可能与其他项目共用路径，不能据此直接改归属或再建一个重名入口。
        cursor, cursors = None, set()
        while True:
            page = rpc("project/list", {"limit":100, "cursor":cursor})
            check(not any(root == item["path"] for p in page["data"] for item in p["roots"]),
                  "Root already registered. Assign the source explicitly. / 该目录已有项目，请先明确来源的项目归属")
            cursor = page.get("nextCursor")
            if not cursor:
                break
            check(cursor not in cursors, "Invalid project cursor / 项目分页异常")
            cursors.add(cursor)
    return rows, target


class Projects:
    @contextlib.contextmanager
    def project_server(self):
        group = runpy.run_path(str(self.BASE / "group.py"))
        binary = json.loads(self.read_owned(self.BASE / "installation.json"))["codex_bin"]
        try:
            with group["server"](self.HOME, binary) as rpc:
                yield rpc
        except group["GroupError"] as exc:
            raise Refuse("Local project query or write unconfirmed / 项目操作未确认 " + str(exc)) from None

    def check_source_project(self, key, state):
        """项目由桌面与本地服务分别核验，只在各自的编号体系内比较。"""
        check(not state.get("project_source_pending") and not state.get("project_operation")
              and not state.get("project_pending"), "Unresolved assignment / 上次项目归属未确认，先核对项目")
        receipt = state.get("project_result")
        if receipt:
            expected = sid(receipt["project_id"])
            with self.project_server() as rpc:
                rows, target = project_plan(rpc, [key], state["root"], expected)
                check(rows[key]["projectId"] == target and rows[key]["cwd"] == state["cwd"],
                      "Source moved / 来源会话已移动，保留现状")

    def sidebar_code(self, keys):
        """仅向桌面读取公开的项目归属，不依赖另一套服务端项目编号。"""
        return (self.BASE / "sidebar.js").read_text().replace(
            "__THREAD_IDS__", json.dumps([sid(k) for k in keys]))

    def project_members(self, keys, *, history=False, confirming=False):
        """在持锁状态下重新核对原目录、父子关系和最初的绑定编号。"""
        records = [self.load(sid(key)) for key in keys]
        root = records[0].get("root")
        check(len(keys) >= 2 and len(set(keys)) == len(keys) and root and Path(root).is_dir()
              and str(Path(root).resolve()) == root and Path(root) not in (Path.home(), Path("/"))
              and all(s.get("root") == root for s in records), "Cannot verify original root / 无法确认原始工作目录")
        for old, child, parent, recipient in zip(keys, keys[1:], records, records[1:]):
            edges = [parent, *parent.get("branches", [])] if confirming else [parent]
            matches = [e for e in edges if e.get("phase") == "received"
                       and e.get("child") == e.get("expected_child") == child]
            check(len(matches) == 1 and recipient.get("parent") == old
                  and (matches[0].get("archive") == "disabled" or history and matches[0].get("archive") == "confirmed"),
                  "Unverified handoff link / 接力关系未经核实")
            if parent.get("project_pending"):
                check(parent.get("project_pending_child", parent.get("child")) == child
                      and matches[0].get("history_mode") == "project",
                      "Pending assignment changed / 待确认关系已变化")
        check(not records[-1].get("project_pending"), "Incomplete operation scope / 项目操作范围不完整")
        return records, root

    def confirm_project(self, key, project_id=None):
        """确认人工对齐的归属。未指定项目时只预览，不调用任何桌面写接口。"""
        with self.locked():
            source = self.load(sid(key))
            if source.get("project_source_pending"):
                key = sid(source["project_source_pending"])
                source = self.load(key)
            operation = source.get("project_operation")
            if operation:
                members = operation["members"]
            else:
                check(source.get("project_pending"), "No pending project assignment / 没有待确认的项目操作")
                members = [key, sid(source.get("project_pending_child", source.get("child")))]
            check(members and members[0] == key, "Incomplete operation scope / 项目操作范围不完整")
        return self.project_chain(key, None, apply=project_id is not None, scope=members,
                                  confirmation=sid(project_id) if project_id is not None else None)

    def project_chain(self, key, topic, *, apply=False, pair=None, scope=None, confirmation=None):
        """默认只预览。历史补齐仅处理无分支的完整链，自动接手仅处理本次交接对。"""
        if scope is not None:
            check(not pair and (not apply or confirmation), "Missing project confirmation / 缺少项目确认")
            keys = scope
        elif pair is None:
            rows = self.chain(key)
            check(all(row["depth"] == i for i, row in enumerate(rows)),
                  "Branched chain / 存在历史分支，不自动批量移动")
            keys = [r["thread"] for r in rows]
        else:
            keys = [key, pair]
        if scope is None:
            check(valid_topic(topic), "Provide a short redacted group topic / 请提供脱敏短标题")
        gate = self.STATE / ".group-lock"
        check(not gate.is_symlink(), "状态锁不安全")
        with gate.open("a+b") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.locked():
                records, root = self.project_members(keys, history=pair is None, confirming=scope is not None)
                if apply:
                    self.project_allowed()
                if scope is not None:
                    original = records[0]
                    operation = original.get("project_operation")
                    check((operation["members"] == keys if operation else original.get("project_pending") and
                           keys == [key, original.get("project_pending_child", original.get("child"))]),
                          "Pending operation changed / 待确认项目操作已变化")
                if pair:
                    check(records[0].get("history_mode") == "project" and records[0].get("archive") == "disabled",
                          "Project assignment not requested / 本次未授权项目归组")
                prior = [r.get("project_result", {}) for r in records]
                # 补齐整条链时亦必须检查中间段留下的操作，不能只看第一段。
                journals = [r["project_operation"] for r in records if r.get("project_operation")]
                check(all(set(j["members"]) <= set(keys) for j in journals)
                      and all(r.get("project_source_pending", key) in keys for r in records),
                      "Incomplete operation scope / 存在未核实的其他项目操作")
                known = {p["project_id"] for p in prior + journals if p.get("project_id")}
                check(len(known) <= 1, "Inconsistent project receipts / 项目回执冲突")
                journal = dict(records[0].get("project_operation", {}), members=keys)
            with self.project_server() as rpc:
                saved = next(iter(known), None)
                before, target = project_plan(rpc, keys, root, saved, inspect_only=scope is not None)
                for name, record, receipt in zip(keys, records, prior):
                    item = before[name]
                    check(record.get("cwd", item["cwd"]) == item["cwd"], "Thread directory changed / 会话目录变化")
                    check(not receipt.get("project_id") or item["projectId"] == receipt["project_id"],
                          "Manual reassignment / 已手动更改归属，保留现状")
                pending = [k for k in keys if before[k]["projectId"] is None]
                uncertain = False
                for previous in journals:
                    inflight = previous.get("inflight")
                    if inflight and not (inflight in keys and target and before[inflight]["projectId"] == target):
                        uncertain = True
                    check(all(k in keys and before[k]["projectId"] == target for k in previous["confirmed"]),
                          "Manual reassignment / 已手动更改归属，保留现状")
                confirmed = [k for k in keys if k not in pending]
                journal.update(confirmed=confirmed, inflight=None)
                if not apply:
                    create = not target and not uncertain and scope is None
                    return dict(status="preview", create_project=create, target_project_id=target,
                                confirmation_required=uncertain or scope is not None,
                                new_project_name=topic if create else None, members=len(keys), unassigned=pending)
                if scope is not None:
                    check(target == confirmation and not pending, "Check all project members / 请先人工核对全部成员和项目编号")
                else:
                    check(not uncertain, "Uncertain project write. Inspect manually. / 项目写入结果不明，禁止重放")

                def record(**fields):
                    # 每次发出写请求前保存目标。响应遗失时只允许通过读回确认，禁止盲重试。
                    check(scope is None, "Confirmation cannot move members / 人工确认不允许移动会话")
                    journal.update(fields)
                    with self.locked():
                        self.project_allowed()
                        current, _ = self.project_members(keys, history=pair is None, confirming=scope is not None)
                        current[0]["project_operation"] = dict(journal)
                        self.store(keys[0], current[0])

                if not target:
                    nonce = secrets.token_hex(16)
                    record(inflight="create", operation=nonce)
                    project = rpc("project/create", dict(name=topic, roots=[{"path":root}], idempotencyKey=nonce))["project"]
                    target = sid(project["id"])
                    check(project["name"] == topic and [r["path"] for r in project["roots"]] == [root],
                          "Unexpected project / 新项目不符合预期")
                    record(inflight=None, project_id=target)
                for name in pending:
                    item = inspect_threads(rpc, [name])[name]
                    check(item["projectId"] is None and item["cwd"] == before[name]["cwd"],
                          "Membership changed / 会话归属已变化")
                    record(inflight=name, project_id=target)
                    rpc("thread/metadata/update", dict(threadId=name, projectId=target))
                    after = inspect_threads(rpc, [name])[name]
                    check(after["projectId"] == target and after["cwd"] == item["cwd"],
                          "Unconfirmed project move / 项目归属或目录未确认")
                    confirmed.append(name)
                    record(inflight=None)
                final, verified = project_plan(rpc, keys, root, target)
                check(verified == target and all(final[k]["projectId"] == target and
                      final[k]["cwd"] == before[k]["cwd"] for k in keys),
                      "Assignment changed / 项目分配结果有变化")
                receipt = dict(status="assigned", project_id=target, members=len(keys))
                with self.locked():
                    self.project_allowed()
                    current, _ = self.project_members(keys, history=pair is None, confirming=scope is not None)
                    if scope is not None:
                        check(current[0].get("project_operation") == records[0].get("project_operation")
                              and current[0].get("project_pending") == records[0].get("project_pending"),
                              "Pending operation changed / 待确认项目操作已变化")
                    for name, state in reversed(list(zip(keys, current))):
                        prior_operation = state.pop("project_operation", None)
                        if confirmation and prior_operation:
                            state.setdefault("project_history", []).append(
                                dict(operation=prior_operation, confirmed_project=confirmation))
                        state.pop("project_pending", None)
                        state.pop("project_pending_child", None)
                        state.pop("project_source_pending", None)
                        state["project_result"] = receipt
                        self.store(name, state)
                return receipt

    def project_allowed(self):
        """仅明确选择项目模式且未暂停时，才允许新增项目或调整项目归属。"""
        self.check_authorization()
        check(self.OPTIONS["enabled"] and self.OPTIONS["auto_create"] and self.OPTIONS["history_mode"] == "project"
              and not (self.BASE / "PAUSED").exists(), "Project mode disabled or paused / 未启用项目模式或已暂停")

    def project_received(self, old, key, parent):
        """项目归组失败时，摘要仍可使用。仅回显固定原因，不泄露路径或接口正文。"""
        try:
            self.project_chain(old, parent["topic"], apply=True, pair=key)
        except Exception as exc:
            code = str(exc) if isinstance(exc, Refuse) else type(exc).__name__
            return (("Project assignment unconfirmed. Do not repeat receipt. " if self.EN else
                     "项目归属未确认，不要重复接手。") + code)
        return ("Local project IDs match. Check the desktop project view separately." if self.EN else
                "本机项目编号已一致，仍需核对桌面项目视图。")
