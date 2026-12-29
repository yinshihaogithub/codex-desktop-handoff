"""管理私有文件、线程身份、原子写入和状态锁。"""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from uuid import UUID
from migration import SCHEMA_VERSION, migrate

MAX_DOC = 32_768
SECTIONS = (
    "当前总目标与验收标准",
    "已完成改动清单",
    "已运行验证与真实结果",
    "未完成事项与下一步第一条指令",
    "关键约束与已排雷结论",
)
# 仅拦截高置信度的风险格式，不能代替撰写时脱敏。
RISK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{12,}"
    r"|\bAKIA[0-9A-Z]{16}|\bBearer\s+[\w.~/+=-]{10,}|://[^\s/:]+:[^\s/]+@"
    r"|\b(?:api[_-]?key|token|password|secret|authorization|cookie)\s*[\"']?\s*[:=]\s*[\"']?[^\s`<*\[][^\s`]{7,}"
    r"|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|(?<!\d)1[3-9]\d{9}(?!\d)", re.I
)


class Refuse(Exception):
    pass


def check(ok, msg):
    if not ok:
        raise Refuse(msg)


def sid(value):
    try:
        check(str(UUID(value)) == value, "会话编号格式错误")
    except (ValueError, TypeError, AttributeError):
        raise Refuse("缺少有效的会话编号") from None
    return value


def current():
    return sid(os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID"))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".handoff-tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)

UUID_TEXT = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
ROLLOUT = re.compile(
    r"rollout-(?:(?P<stamp>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2})-)?"
    rf"(?P<thread>{UUID_TEXT})(?:_(?P<suffix>{UUID_TEXT}))?\.jsonl"
)


class State:
    @contextlib.contextmanager
    def locked(self):
        self.STATE.mkdir(mode=0o700, exist_ok=True)
        check(not self.STATE.is_symlink() and self.STATE.stat().st_uid == os.getuid()
              and self.STATE.stat().st_mode & 0o077 == 0, "状态目录不安全")
        check(not (self.STATE / ".lock").is_symlink(), "状态锁不安全")
        with (self.STATE / ".lock").open("a+b") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def load(self, key):
        p = self.STATE / (sid(key) + ".json")
        if not p.exists() and not p.is_symlink():
            return {}
        return migrate(json.loads(self.read_owned(p)), self.OPTIONS["history_mode"])

    def store(self, key, obj):
        atomic(self.STATE / (sid(key) + ".json"), encode(dict(obj, schema_version=SCHEMA_VERSION)).encode())

    def segment_number(self, key, state):
        """兼容已有交接记录。新接手方会直接存储自己的段号。"""
        seen = set()
        depth = 0
        while True:
            check(key not in seen, "交接链存在循环")
            seen.add(key)
            if "segment" in state:
                number = state["segment"]
                check(type(number) is int and number >= 1, "交接段号异常")
                return depth + number
            if not state.get("parent"):
                return depth + 1
            depth += 1
            key = sid(state["parent"])
            state = self.load(key)

    def private_folder(self, parent, name, *, create=False):
        path = parent / name
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        check(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
              and info.st_mode & 0o077 == 0, "摘要目录不安全")
        return path

    def document(self, key, state, *, create=False):
        """旧版 ready、claimed、received 只读原文件。新写入没有项目目录分支。"""
        if "storage" not in state:
            check(not create and state.get("phase") in ("ready", "claimed", "received"),
                  "未确认交接存储位置")
            return Path(state["root"]) / "HANDOFF.md"
        check(state["storage"] == "private-v1", "交接存储版本未知")
        return self.private_folder(self.STATE, sid(key), create=create) / "HANDOFF.md"

    def owned_file(self, path):
        """仅接受当前用户持有的独立普通文件，不跟随替换的目录或链接。"""
        st = path.lstat()
        check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid()
              and path.resolve(strict=True) == path, "清理对象不安全")
        return st

    def unchanged_file(self, path, before):
        """同一秒内的文件替换也要检查，避免按旧快照删除新内容。"""
        after = self.owned_file(path)
        # 校验读取本身可能更新 atime，不把访问时间当成内容变化。
        fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        return all(getattr(after, field) == getattr(before, field) for field in fields)

    def read_owned(self, path):
        """读取清理依据，拒绝检查期间变化的文件。"""
        before = self.owned_file(path)
        data = path.read_bytes()
        check(self.unchanged_file(path, before), "清理依据已变化")
        return data

    def digest(self, path):
        check(not path.is_symlink(), "交接文件为符号链接，已拒绝覆盖")
        if not path.exists():
            return None
        st = path.lstat()
        check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= MAX_DOC,
              "交接文件不是独立小文件，请人工检查")
        return hashlib.sha256(path.read_bytes()).hexdigest()
