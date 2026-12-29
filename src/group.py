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
                        require("result" in message and "error" not in message, method)
                        return message["result"]
                    require("id" not in message, "unexpected_request")
                raise GroupError("disconnected")
            try:
                rpc("initialize", {"clientInfo":{"name":"desktop_handoff_group", "version":"0.2.0"},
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


def arrange(rpc, old, child, topic, expected=None, rename=None):
    """沿用来源的分组，首次为无分组的接力新建。用户后来移动过会话时停止。"""
    require(old != child and all(str(UUID(k)) == k for k in (old, child)), "identity")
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
    target = section(rows[old])
    require(not expected or target == expected, "source_moved")
    require(section(rows[child]) in (None, target), "child_moved")
    if target is None:
        created = rpc("threadSection/create", {"name":topic})["section"]
        require(created["name"] == topic, "section_name")
        target = section({"section":created})
        require(target, "section_id")
    for key in (old, child):
        if section(rows[key]) == target:
            continue
        current = pair()
        require(section(current[key]) is None and
                section(current[child if key == old else old]) in
                ((None, target) if key == old else (target,)), "membership_changed")
        rpc("thread/section/move", {"threadId":key, "sectionId":target})
    after = pair()
    require(all(section(row) == target for row in after.values()), "unconfirmed")
    # 只更新工具自己生成且用户未改过的标题。
    if rename and after[old].get("name") == rename[0] and rename[0] != rename[1]:
        rpc("thread/name/set", {"threadId":old, "name":rename[1]})
        require(pair()[old].get("name") == rename[1], "title_unconfirmed")
    return target
