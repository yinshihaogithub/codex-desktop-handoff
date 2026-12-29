"""清理经核实过期的私有文件并保留恢复依赖。"""
import contextlib
import hashlib
import json
import os
import re
import shlex
import sqlite3
import sys
import time
from pathlib import Path
from state import UUID_TEXT, Refuse, atomic, check, encode, sid
from settings import PROGRAMS as PROGRAM_NAMES

# 清理只在主会话持有状态锁时运行。文件过期按实际秒数，调度按本地自然日。
DAY = 86400
CLEANUP_ERRORS = (Refuse, OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error)
UPGRADE = re.compile(r"desktop-handoff-[a-z][a-z0-9-]*?-(\d{8}-\d{6})(?:-[a-z0-9_]{8})?")
PROGRAMS = set(PROGRAM_NAMES)


class Cleanup:
    def cleanup_dates(self, confirmed):
        """登记归档成功后的两个清理时间，旧版回执也能按同一规则计算。"""
        return {"documents": confirmed + self.CLEAN["handoff_retention_days"] * DAY, "state": confirmed + self.CLEAN["state_retention_days"] * DAY}

    def archived_since(self, key, state):
        """只认可交接双方、归档回执和本机桌面索引仍一致的记录。"""
        if (state.get("phase") != "received" or state.get("archive") != "confirmed"
                or state.get("compacted_at") or state.get("ticket") or self.active_children(state)):
            return None
        confirmed = state.get("archive_checked_at")
        child = state.get("child")
        if (type(confirmed) is not int or confirmed <= 0 or not child or child == key
                or child != state.get("expected_child") or state.get("last_seen", 0) > confirmed):
            return None
        recipient = json.loads(self.read_owned(self.STATE / (sid(child) + ".json")))
        if recipient.get("parent") != key:
            return None
        db = self.HOME / "state_5.sqlite"
        if not db.is_file() or db.is_symlink():
            return None
        with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as conn:
            row = conn.execute("SELECT archived, archived_at, updated_at FROM threads WHERE id=?", (key,)).fetchone()
        if not row or row[0] != 1 or any(type(t) is not int or t <= 0 for t in row[1:]):
            return None
        # 取消归档后继续工作再手工归档时，旧回执不能为新一轮清理授权。
        if max(row[1], row[2]) > confirmed:
            return None
        return confirmed

    def stale_temps(self, folder, now, remove):
        """只清理本程序原子写入遗留的临时文件。目录由调用者逐层核验。"""
        for path in folder.glob(".handoff-*"):
            match = re.fullmatch(r"\.handoff-(tmp-)?[a-z0-9_]{8}", path.name)
            if not match:
                continue
            info = self.owned_file(path)
            if info.st_mtime > now - self.CLEAN["temporary_hours"] * 3600 or info.st_mode & 0o077:
                continue
            if not match[1]:
                # 旧版短前缀可能与用户文件重名，只接受可识别的旧状态或五节摘要。
                try:
                    data = self.read_owned(path)
                    if folder == self.STATE:
                        legacy = json.loads(data)
                        if not isinstance(legacy, dict) or not {"observed_turn", "stats", "cwd"} <= legacy.keys():
                            continue
                    else:
                        self.validate(data)
                except (ValueError, Refuse):
                    continue
            remove(path, info, "temporary")

    def clean_thread(self, key, now, dry, result, remove):
        """归档后清理私有文件并压缩状态。普通任务仅在可核实正常完成时裁剪历史版本。"""
        record = self.STATE / (key + ".json")
        original = self.read_owned(record)
        state = json.loads(original)
        if (state.get("compacted_at") or state.get("branches") or state.get("project_operation")
                or state.get("project_result") or state.get("project_pending") or state.get("project_source_pending")):
            return
        folder = self.STATE / key
        confirmed = self.archived_since(key, state)
        if confirmed is None:
            if (state.get("phase") or not folder.is_dir() or not state.get("observed_turn")
                    or state.get("skipped_turn") == state["observed_turn"] or self.active_children(state)):
                return
            self.private_folder(self.STATE, key)
            cp = folder / "checkpoints"
            if cp.exists() or cp.is_symlink():
                self.private_folder(folder, "checkpoints")
            if (not any(folder.glob(".handoff-*")) and not any(cp.glob(".handoff-*"))
                    and sum(1 for _ in cp.glob("*.md")) <= self.KEEP_VERSIONS):
                return
            # 工具刚返回时日志可能还没写入终态。仅对已有候选文件的线程读取最新生命周期。
            if self.health(key, json.loads(original)) != "completed":
                return
        dates = self.cleanup_dates(confirmed) if confirmed else None
        expired = dates is not None and now >= dates["documents"]
        compact = dates is not None and now >= dates["state"]
        mark = state.get("checkpoint", {}).get("digest")
        planned = []
        dirs = []
        if folder.exists() or folder.is_symlink():
            folder = self.private_folder(self.STATE, key)
            dirs.append(folder)
            doc = folder / "HANDOFF.md"
            if expired and state.get("storage") == "private-v1" and (doc.exists() or doc.is_symlink()):
                info = self.owned_file(doc)
                check(self.digest(doc) == state.get("before"), "正式摘要有变化")
                planned.append((doc, info, "handoffs"))
            cp = folder / "checkpoints"
            if cp.exists() or cp.is_symlink():
                cp = self.private_folder(folder, "checkpoints")
                dirs.append(cp)
                versions = {}
                for path in cp.glob("*.md"):
                    if re.fullmatch("[0-9a-f]{64}", path.stem):
                        info = self.owned_file(path)
                        check(self.digest(path) == path.stem, "检查点有变化")
                        versions[path.stem] = (path, info, "checkpoints")
                # 内容去重后旧文件可能被重新引用，当前指针和最近写入顺序优先于 mtime。
                if confirmed and not expired:
                    keep = versions.keys()
                elif not expired:
                    check(not mark or mark in versions, "当前检查点缺失")
                    newest = sorted(versions, key=lambda k: versions[k][1].st_mtime_ns, reverse=True)
                    order = [mark, *state.get("recent_checkpoints", []), *newest]
                    keep = list(dict.fromkeys(k for k in order if k in versions))[:self.KEEP_VERSIONS]
                else:
                    keep = []
                planned.extend(item for k, item in versions.items() if k not in keep)
        if not dirs and not compact and not (expired and mark):
            return
        check(self.read_owned(record) == original, "线程状态有变化")
        if confirmed is not None:
            check(self.archived_since(key, state) == confirmed, "归档状态有变化")
        for path, info, kind in planned:
            remove(path, info, kind)
        for directory in reversed(dirs):
            self.stale_temps(directory, now, remove)
            if not dry and expired and not any(directory.iterdir()):
                directory.rmdir()
        if compact:
            # 仅保留前后段关系和终态。复用时不继承旧归档权。
            keep = ("parent", "child", "expected_child", "phase", "archive", "archive_checked_at")
            reduced = {k: state[k] for k in keep if k in state}
            reduced.update(segment=self.segment_number(key, state), compacted_at=now)
            if not dry:
                self.store(key, reduced)
            result["compacted"] += 1
        elif expired and (mark or state.get("recent_checkpoints")):
            state.pop("checkpoint", None)
            state.pop("recent_checkpoints", None)
            if not dry:
                self.store(key, state)

    def backup_candidates(self):
        """仅选择已核验的本工具升级快照。原始安装、卸载留档、含额外文件的目录均保留。"""
        root = self.HOME / "backups"
        manifest = self.BASE / "installation.json"
        if not manifest.exists() or not root.is_dir():
            return {}
        check(root.resolve() == root and root.stat().st_uid == os.getuid(), "备份根目录异常")
        current = json.loads(self.read_owned(manifest))
        expected_hook = shlex.join([sys.executable, "-IS", str(self.BASE / "handoff.py"), "hook"])
        check(set(current["programs"]) == PROGRAMS and current["command"] == expected_hook, "安装清单不匹配")
        for name, expected in current["programs"].items():
            check(hashlib.sha256(self.read_owned(self.BASE / name)).hexdigest() == expected, "当前程序有变化")
        protected = set()
        candidates = {}
        versions = {}
        stamps = {}

        def protect_restore(meta):
            # 回滚依赖可能位于另一份升级快照的 uninstall 子目录中。
            ref = Path(meta["backup"])
            check(ref.is_relative_to(root) and ref != root and ref.resolve(strict=True) == ref,
                  "回滚路径不可核实")
            protected.add(root / ref.relative_to(root).parts[0])

        protect_restore(current)
        original = current["original"]
        check(set(original) == {"config.toml", "hooks.json"}, "原始备份清单不完整")
        for name, expected in original.items():
            path = Path(current["backup"]) / name
            if expected is None:
                check(not path.exists() and not path.is_symlink(), "原始备份不匹配")
            else:
                check(hashlib.sha256(self.read_owned(path)).hexdigest() == expected, "原始备份不匹配")
        for folder in root.glob("desktop-handoff-*"):
            match = UPGRADE.fullmatch(folder.name)
            if not match or folder.is_symlink() or not folder.is_dir():
                continue
            self.private_folder(root, folder.name)
            meta_path = folder / "installation.json"
            if not meta_path.exists():
                continue
            meta = json.loads(self.read_owned(meta_path))
            check(meta["command"] == current["command"], "快照归属不符")
            protect_restore(meta)
            versions[folder] = meta["programs"]
            stamps[folder] = (match[1], folder.stat().st_mtime_ns, folder.name)
            entries = {p.name: p for p in folder.iterdir()}
            if (not {"handoff.py", "README.md", "installation.json"} <= entries.keys()
                    or not entries.keys() <= PROGRAMS | {"installation.json", "config.toml", "hooks.json", "handoff-config.toml"}
                    or not versions[folder].keys() <= PROGRAMS):
                continue
            check(meta["installed"].keys() <= {"hooks.json", "config.toml"}, "快照配置清单异常")
            hashes = {**meta["programs"], **meta["installed"]}
            if "handoff-config.toml" in entries and meta.get("settings_sha256"):
                hashes["handoff-config.toml"] = meta["settings_sha256"]
            files = {}
            for name, path in entries.items():
                info = self.owned_file(path)
                if name != "installation.json" and hashlib.sha256(self.read_owned(path)).hexdigest() != hashes.get(name):
                    break
                files[path] = info
            else:
                candidates[folder] = files
        # 残缺、改写或含额外文件的目录也保留，但不占用三份正常快照的名额。
        protected.update(sorted(candidates, key=stamps.get, reverse=True)[:self.CLEAN["backup_versions"]])
        # 增量快照缺少的程序若已经换版，保留能补齐原指纹的快照。
        remaining = (versions.keys() - candidates.keys()) | (protected & versions.keys())
        visited = set()
        while remaining:
            folder = remaining.pop()
            visited.add(folder)
            for name, expected in versions[folder].items():
                check(name in PROGRAMS, "快照清单含未知程序")
                if current["programs"].get(name) == expected:
                    continue
                part = folder / name
                if part.exists() and hashlib.sha256(self.read_owned(part)).hexdigest() == expected:
                    continue
                sources = {p for p in candidates if p / name in candidates[p] and versions[p].get(name) == expected}
                check(sources, "增量备份缺少可核验的依赖")
                source = max(sources, key=stamps.get)
                protected.add(source)
                if source not in visited:
                    remaining.add(source)
        return {p: files for p, files in candidates.items() if p not in protected}

    def cleanup(self, now, *, dry, active=None, start=""):
        """复用同一套预览和清理条件。按线程隔离异常，仅报告计数和错误类别。调用者持有锁。"""
        result = dict(day=time.strftime("%Y-%m-%d", time.localtime(now)), at=now, preview=dry,
                      handoffs=0, checkpoints=0, compacted=0, temporary=0, backups=0, bytes=0,
                      errors={}, paused=(self.BASE / "PAUSED").exists())
        result["enabled"] = self.OPTIONS["enabled"] and self.CLEAN["enabled"]
        if result["paused"] or not result["enabled"]:
            return result
        deadline = time.monotonic() + 2

        def guard():
            check(not (self.BASE / "PAUSED").exists(), "清理已暂停")
            check(dry or time.monotonic() < deadline, "清理达到时间上限")

        def remove(path, info, kind):
            guard()
            check(self.unchanged_file(path, info), "清理文件有变化")
            if not dry:
                path.unlink()
            result["bytes"] += info.st_size
            if kind:
                result[kind] += 1

        def problem(area, error):
            key = area + "/" + type(error).__name__
            result["errors"][key] = result["errors"].get(key, 0) + 1

        try:
            self.stale_temps(self.STATE, now, remove)
        except CLEANUP_ERRORS as exc:
            problem("temporary", exc)
        try:
            manifest = self.BASE / "installation.json"
            installed = self.owned_file(manifest) if manifest.exists() else None
            for directory, files in self.backup_candidates().items():
                guard()
                check(installed and self.unchanged_file(manifest, installed), "当前回滚依赖已变化")
                check(set(directory.iterdir()) == set(files), "快照文件有变化")
                check(all(self.unchanged_file(path, info) for path, info in files.items()), "快照内容有变化")
                # 清单最后删除。出现竞争或异常立即停止，不递归删除目录。
                for path in sorted(files, key=lambda p: p.name == "installation.json"):
                    remove(path, files[path], None)
                if not dry:
                    directory.rmdir()
                result["backups"] += 1
        except CLEANUP_ERRORS as exc:
            problem("backup", exc)
        # 分批处理大量历史线程。达到预算时，下一天优先扫描尚未处理的部分。
        keys = [p.stem for p in self.STATE.glob("*.json") if p.stem != active and re.fullmatch(UUID_TEXT, p.stem)]
        for key in sorted(keys, key=lambda k: (k < start, k)):
            if not dry and time.monotonic() >= deadline:
                result["next_thread"] = key
                problem("budget", TimeoutError())
                break
            try:
                self.clean_thread(key, now, dry, result, remove)
            except CLEANUP_ERRORS as exc:
                problem("thread", exc)
        return result

    def daily_cleanup(self, key, now, value):
        """每天首个有效主会话事件执行。异常会提示并记录，不能吞掉本次交接指令。"""
        try:
            today = time.strftime("%Y-%m-%d", time.localtime(now))
            start = ""
            if self.CLEANUP_LOG.exists():
                previous = json.loads(self.read_owned(self.CLEANUP_LOG))
                if previous["day"] >= today:
                    return
                start = previous.get("next_thread", "")
            result = self.cleanup(int(now), dry=False, active=key, start=start)
            atomic(self.CLEANUP_LOG, encode(result).encode())
            if result["errors"]:
                value["systemMessage"] = "自动清理未全部完成，请用 cleanup-status 查看。"
        except CLEANUP_ERRORS:
            value["systemMessage"] = "自动清理记录异常，请核对本机私有状态目录。"
