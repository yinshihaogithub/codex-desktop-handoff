"""通过本机 app-server 管理原生会话分组，只处理完成接手的两个编号。"""
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
from uuid import UUID


class GroupError(Exception):
    """分组请求被拒绝或结果未能核实，调用方必须报告并保留会话。"""


def require(ok, reason):
    if not ok:
        raise GroupError(reason)


@contextlib.contextmanager
def server(home, binary):
    """复用安装时验证的桌面程序，通过标准输入输出串行调用，限制整次耗时。"""
    require(Path(binary).is_absolute() and Path(binary).is_file(), "binary")
    def expired(*_):
        raise GroupError("timeout")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(8)
    try:
        with subprocess.Popen([binary, "app-server", "--listen", "stdio://"], cwd=home,
                              env=dict(os.environ, CODEX_HOME=str(home)), text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            seq = 0
            def rpc(method, params):
                nonlocal seq
                seq += 1
                print(json.dumps(dict(id=seq, method=method, params=params)), file=proc.stdin, flush=True)
                for line in proc.stdout:
                    message = json.loads(line)
                    if message.get("id") == seq:
                        if "error" in message:
                            code = message["error"].get("code")
                            raise GroupError(method + (f"/{code}" if type(code) is int else ""))
                        require("result" in message, method)
                        return message["result"]
                    require("id" not in message, "unexpected_request")
                raise GroupError("disconnected")
            try:
                rpc("initialize", {"clientInfo":{"name":"desktop_handoff_group", "version":"0.4.0"},
                                   "capabilities":{"experimentalApi":True}})
                print('{"method":"initialized"}', file=proc.stdin, flush=True)
                yield rpc
            finally:
                signal.alarm(0)
                try:
                    proc.stdin.close()
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def arrange(rpc, old, child, topic, expected=None, rename=None, *, journal=None, save=None,
            repair=False, preview=False, anchor=None):
    """每次修改前记录意图，修改后读取桌面实际结果。修复不创建分组。"""
    require(old != child and all(str(UUID(k)) == k for k in (old, child)), "identity")
    log = journal if journal is not None else {}

    def record(**changes):
        log.update(changes)
        if save and not preview:
            save(dict(log))

    def pair():
        result = rpc("thread/list", {"includedThreadIds":[old, child], "archived":False,
                                     "modelProviders":[], "limit":2})
        rows = result["data"]
        require(len(rows) == 2 and {t["id"] for t in rows} == {old, child}
                and all(t["source"] == "vscode" for t in rows), "pair")
        return {t["id"]:t for t in rows}

    def section(t):
        value = t["section"]
        if value is None:
            return None
        require(str(UUID(value["id"])) == value["id"], "section")
        return value["id"]

    rows = pair()
    source, recipient = section(rows[old]), section(rows[child])
    target = log.get("section_id") or expected or source or anchor
    # 仅明确补齐旧 keep 段时，允许以后继段已核实的同组记录向前补齐。
    backward = repair and anchor and anchor == recipient == target and not expected
    # 来源未入组且没有已落盘的建组回执时，不按组名猜测创建结果。
    if target:
        require(str(UUID(target)) == target and expected in (None, target), "section_conflict")
        require(source in (None, target) and recipient in (None, target), "membership_changed")
        require(source == target or backward or (log.get("section_created") and not log.get("source_moved")
                                     and not expected), "source_moved")
        require(recipient == target or not log.get("child_moved"), "child_moved")
        require(source or not recipient or backward, "source_moved")
    else:
        require(not recipient, "child_moved")
        require(not repair and not log.get("inflight"), "creation_unverified")
        record(step="create", inflight="create")
        created = rpc("threadSection/create", {"name":topic})["section"]
        require(created["name"] == topic, "section_name")
        target = section({"section":created})
        require(target, "section_id")
        record(section_created=True, section_id=target, inflight=None)
    if repair and not source and not recipient:
        # 唯一可修复的空组是本次创建并记录了编号且仍存在的组。
        cursor, seen = None, set()
        while True:
            page = rpc("threadSection/list", {"cursor":cursor, "limit":100})
            if any(item["id"] == target for item in page["data"]):
                break
            cursor = page.get("nextCursor")
            require(cursor and cursor not in seen, "section_missing")
            seen.add(cursor)
    record(section_id=target)
    missing = []
    for key, step in ((old, "source"), (child, "child")):
        field = step + "_moved"
        if section(rows[key]) == target:
            record(**{field:True})
            continue
        if log.get("inflight") == step:
            raise GroupError("move_unverified")
        missing.append(step)
        if preview:
            continue
        current = pair()
        require(section(current[key]) is None and
                section(current[child if key == old else old]) in
                ((None, target) if key == old else (target,)), "membership_changed")
        record(step=step, inflight=step)
        rpc("thread/section/move", {"threadId":key, "sectionId":target})
        require(section(pair()[key]) == target, "unconfirmed")
        record(**{field:True}, inflight=None)
    if preview:
        if rename and rows[old].get("name") == rename[0] and rename[0] != rename[1]:
            require(log.get("inflight") != "title", "title_unconfirmed")
            missing.append("title")
        return missing
    record(step="verify")
    after = pair()
    require(all(section(row) == target for row in after.values()), "unconfirmed")
    name = after[old]["section"].get("name")
    if isinstance(name, str) and name == after[child]["section"].get("name"):
        # 分组名称仅用于本机展示，不参与匹配或执行。
        record(section_name=name[:100])
    record(membership_verified=True)
    if rename and after[old].get("name") == rename[0] and rename[0] != rename[1]:
        require(log.get("inflight") != "title", "title_unconfirmed")
        record(step="title", inflight="title")
        rpc("thread/name/set", {"threadId":old, "name":rename[1]})
        after = pair()
        require(after[old].get("name") == rename[1] and
                all(section(row) == target for row in after.values()), "title_unconfirmed")
    record(step="done", inflight=None, title_updated=bool(rename and after[old].get("name") == rename[1]))
    return target
