"""macOS 本地安装器。只管理本工具拥有的命令、信任项和程序文件。"""
import argparse
import contextlib
import fcntl
import runpy
import signal
import stat
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib

SOURCE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve()
TARGET = HOME / "desktop-handoff"
SRC = SOURCE / "src" if (SOURCE / "src").is_dir() else SOURCE
SETTINGS = runpy.run_path(str(SRC / "settings.py"))
VERSION = SETTINGS["VERSION"]
MIGRATION = runpy.run_path(str(SRC / "migration.py"))
BIN = None


def find_bin(explicit):
    """仅使用显式路径、已知应用包或系统路径中的 Codex。"""
    if explicit:
        candidate = Path(explicit).expanduser().resolve(strict=True)
        require(candidate.is_file() and os.access(candidate, os.X_OK), "Invalid --codex-bin / 指定的桌面程序无效")
        return str(candidate)
    for folder in (Path("/Applications"), Path.home() / "Applications"):
        for app in ("Codex.app", "ChatGPT.app"):
            for suffix in ("codex-cli/CodexCLI.app/Contents/MacOS/codex", "codex"):
                candidate = folder / app / "Contents/Resources" / suffix
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
    path = shutil.which("codex")
    require(path, "Use --codex-bin to select the desktop Codex executable / 请用 --codex-bin 选择桌面程序")
    return path


HOOKS = HOME / "hooks.json"
CONFIG = HOME / "config.toml"
MANIFEST = TARGET / "installation.json"
NAMES = {"UserPromptSubmit": "userPromptSubmit", "PostToolUse": "postToolUse", "Stop": "stop"}
FILES = SETTINGS["PROGRAMS"]
COMMAND = shlex.join([sys.executable, "-IS", str(TARGET / "handoff.py"), "hook"])


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def write(path, content):
    if content is None:
        path.unlink(missing_ok=True)
        return
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".handoff-install-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def blob(path):
    if not path.exists() and not path.is_symlink():
        return None
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid()
            and path.resolve(strict=True) == path, "Unsafe file / 文件不安全 " + path.name)
    return path.read_bytes()


def fingerprint(content):
    return hashlib.sha256(content).hexdigest() if content is not None else None


def app_hooks():
    """给本地 app-server 的握手设定上限，超时由写入事务恢复本次变更。"""
    def expired(*_):
        raise TimeoutError("Codex hooks/list timed out / 桌面钩子查询超时")
    old = signal.signal(signal.SIGALRM, expired)
    signal.alarm(12)
    try:
        return query_hooks()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def query_hooks():
    """只查询桌面程序随附的 app-server，无模型请求。"""
    messages = [
        {"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "desktop_handoff_config", "title": "Handoff", "version": "1.0.0"},
            "capabilities": {"experimentalApi": True}}},
        {"method": "initialized"},
        {"id": 2, "method": "hooks/list", "params": {"cwds": [str(HOME)]}},
    ]
    with subprocess.Popen([BIN, "app-server", "--listen", "stdio://"], cwd=HOME,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, env=dict(os.environ, CODEX_HOME=str(HOME))) as proc:
        try:
            proc.stdin.write("".join(json.dumps(m) + "\n" for m in messages))
            proc.stdin.flush()
            for line in proc.stdout:
                r = json.loads(line)
                if r.get("id") == 2:
                    require("result" in r, "hooks/list failed / 桌面端 hooks/list 查询失败")
                    entry = r["result"]["data"][0]
                    require(not entry.get("errors"), "Invalid hook configuration / 桌面端发现钩子配置错误")
                    return entry["hooks"]
            raise RuntimeError("Missing hooks/list result / 桌面端未返回 hooks/list 结果")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()


def matching(command, trusted, names):
    rows = [row for row in app_hooks() if row.get("command") == command
            and Path(row["sourcePath"]).resolve() == HOOKS and row["source"] == "user"]
    require(len(rows) == len(names) and {r["eventName"] for r in rows} == set(names.values()),
            "Unexpected user hooks / 用户钩子与预期不符")
    for row in rows:
        require(row["enabled"], "Hook disabled. No changes made. / 钩子已被禁用，安装器不会自行解除禁用")
        if trusted:
            require(row["trustStatus"] == "trusted", "Untrusted hook / 钩子未受信任")
    return rows


def trust_only(raw, rows):
    # 限定修改范围，写盘前检查新旧 TOML 的完整语义差异。
    original = raw.decode()
    expected = copy.deepcopy(tomllib.loads(original))
    states = expected.setdefault("hooks", {}).setdefault("state", {})
    out = original
    for row in rows:
        key, value = row["key"], row["currentHash"]
        require(key.startswith(str(HOOKS) + ":") and re.fullmatch(r"sha256:[0-9a-f]{64}", value),
                "Invalid hook ID or hash / 桌面端的钩子标识或校验值异常")
        header = "[hooks.state." + json.dumps(key, ensure_ascii=False) + "]"
        setting = "trusted_hash = " + json.dumps(value)
        if key in states:
            start = re.search(r"(?m)^" + re.escape(header) + r"[ \t]*$", out)
            require(start, "Unexpected config layout. Stopped to preserve settings. / 已有钩子配置布局不同，已停止以保护原配置")
            rest = out[start.end():]
            next_header = re.search(r"(?m)^[ \t]*\[", rest)
            end = next_header.start() if next_header else len(rest)
            body, n = re.subn(r'(?m)^([ \t]*trusted_hash[ \t]*=[ \t]*)"[^"]*"',
                              lambda m: m[1] + json.dumps(value), rest[:end])
            require(n <= 1, "Duplicate trust entry / 信任条目重复")
            if n == 0:
                body = "\n" + setting + body
            out = out[:start.end()] + body + rest[end:]
        else:
            out += "\n" + header + "\n" + setting + "\n"
        states.setdefault(key, {})["trusted_hash"] = value
    require(tomllib.loads(out) == expected, "Configuration verification failed / 配置语义检查失败")
    return out.encode()


def events(settings):
    result = dict(NAMES)
    if settings["handoff"]["pre_tool_guard"]:
        result["PreToolUse"] = "preToolUse"
    return result


def program(name):
    return (SOURCE if name in ("README.md", "install.py") else SRC) / name


def read_meta():
    raw = blob(MANIFEST)
    require(raw is not None, "No installation. Run install first. / 请先安装")
    meta = json.loads(raw)
    require(meta["command"] == COMMAND, "Use the same Python executable as the original installation / 请使用安装时的 Python")
    names = set(meta["programs"])
    previous_files = set(FILES) - set(SETTINGS["MODULES"])
    version_three = previous_files | set(SETTINGS["V3_MODULES"])
    version_four = previous_files | set(SETTINGS["V4_MODULES"])
    old = previous_files - {"group.py"}
    require(names in (set(FILES), version_four, version_three, previous_files, old,
                      old - {"settings.py"}, old - {"settings.py", "archive.js"}),
            "Unknown installation format / 安装清单格式未知")
    for name, digest in meta["programs"].items():
        require(fingerprint(blob(TARGET / name)) == digest, "Installed file changed / 已安装文件有变化 " + name)
    backup = Path(meta["backup"])
    require(backup.is_relative_to(HOME / "backups") and backup.resolve(strict=True) == backup,
            "Invalid original backup / 原始备份无效")
    for name in ("config.toml", "hooks.json"):
        require(fingerprint(blob(backup / name)) == meta["original"][name], "Original backup mismatch / 原始备份不匹配")
    return meta


def verify():
    meta = read_meta()
    require(meta.get("version") == VERSION, "Different version. Run upgrade. / 版本不同，请执行 upgrade")
    cfg = SETTINGS["load_config"](TARGET / "config.toml")
    require(set(meta["programs"]) == set(FILES), "Incomplete installation / 安装不完整")
    rows = matching(COMMAND, True, events(cfg))
    require({r["key"]: r["currentHash"] for r in rows} == meta["trust"], "Trust records changed / 信任记录有变化")
    return dict(version=VERSION, verified={r["eventName"]: r["trustStatus"] for r in rows},
                paused=(TARGET / "PAUSED").exists(), settings={**cfg, "projects":len(cfg["projects"])})


def doctor():
    """诊断只显示版本、能力和计数。不给公开问题报告附带路径或会话详情。"""
    info = {"version": VERSION, "platform": sys.platform, "python": sys.version.split()[0],
            "installed": MANIFEST.is_file(), "config_present": CONFIG.is_file(),
            "index_available": (HOME / "state_5.sqlite").is_file()}
    try:
        cli = subprocess.run([BIN, "--version"], capture_output=True, text=True, timeout=6, check=True)
        version = re.search(r"\b\d+\.\d+\.\d+[.a-zA-Z0-9-]*", cli.stdout)
        info["codex"] = version[0] if version else "unknown"
        info["hooks_enabled"] = tomllib.loads(blob(CONFIG).decode()).get("features", {}).get("hooks", True)
        require(info["hooks_enabled"], "Disabled hooks / 钩子未启用")
        if info["installed"]:
            data = verify()
            info.update(verified=data["verified"], paused=data["paused"], options=data["settings"]["handoff"])
            states = [json.loads(blob(p)) for p in (TARGET / "state").glob("*.json")
                      if re.fullmatch(r"[0-9a-f-]{36}", p.stem)]
            info["preflight"] = preflight(blob(TARGET / "config.toml"))
            info["observed"] = {key: sum(bool(s.get(key)) for s in states)
                                for key in ("post_seen", "pre_seen", "pre_recognized", "pre_denied")}
            info["pending"] = {phase: sum(s.get("phase") == phase for s in states)
                               for phase in ("requested", "ready", "claimed", "recovering")}
        else:
            app_hooks()
        info["ok"] = True
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError, AttributeError) as exc:
        info.update(ok=False, error=type(exc).__name__, action="Check Python, config, Codex binary and hooks. Run verify if installed. / 检查 Python、配置、桌面程序和钩子，已安装时请运行 verify")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    if not info["ok"]:
        raise SystemExit(1)


def trust_value(doc, key):
    return tomllib.loads(doc.decode()).get("hooks", {}).get("state", {}).get(key, {}).get("trusted_hash")


def remove_trust(raw, owned, previous):
    """只撤销受管理的哈希。保留其他表、注释、用户新选项和安装前已有的值。"""
    expected = tomllib.loads(raw.decode())
    out = raw.decode()
    for key, digest in owned.items():
        require(trust_value(raw, key) == digest, "Trust value changed. Review before removing. / 信任值已变化，请核对后再移除")
        entry = expected["hooks"]["state"][key]
        header = "[hooks.state." + json.dumps(key, ensure_ascii=False) + "]"
        match = re.search(r"(?m)^" + re.escape(header) + r"[ \t]*$", out)
        require(match, "Unsupported TOML layout. No changes applied. / 不支持此配置格式，未修改")
        end = re.search(r"(?m)^\s*\[", out[match.end():])
        stop = match.end() + end.start() if end else len(out)
        body = out[match.end():stop]
        prior = previous[key]
        if prior is not None:
            entry["trusted_hash"] = prior
            replacement = lambda m: m[1] + json.dumps(prior) + m[2]
        else:
            del entry["trusted_hash"]
            replacement = lambda m: m[2]
        body, n = re.subn(r'(?m)^([ \t]*trusted_hash[ \t]*=[ \t]*)"[^"]*"([ \t]*(?:#.*)?)$',
                          replacement, body)
        require(n == 1, "Ambiguous trust table / 信任表不明确")
        if entry:
            out = out[:match.end()] + body + out[stop:]
        else:
            del expected["hooks"]["state"][key]
            out = out[:match.start()] + body + out[stop:]
    # 隐式父表为空时，解析器会省略它们。仅在比较时归一化。
    def normalized(doc):
        if doc.get("hooks", {}).get("state") == {}:
            doc["hooks"].pop("state")
        if doc.get("hooks") == {}:
            doc.pop("hooks")
        return doc
    require(normalized(tomllib.loads(out)) == normalized(expected), "Unexpected TOML changes / 配置存在非预期变化")
    return out.encode()


def hook_bytes(original, remove, add):
    """按事件和完整命令识别独立钩子组。拒绝删除用户改写或与其他命令混合的组。"""
    obj = json.loads(original) if original is not None else {"hooks": {}}
    mapping = obj.setdefault("hooks", {})
    group = {"hooks": [{"type": "command", "command": COMMAND, "timeout": 8}]}
    for name in remove:
        groups = mapping[name]
        require(groups.count(group) == 1, "Managed hook was modified / 受管钩子已修改 " + name)
        groups.remove(group)
        if not groups:
            del mapping[name]
    for name in add:
        groups = mapping.setdefault(name, [])
        require(not any(h.get("command") == COMMAND for g in groups for h in g.get("hooks", [])),
                "Duplicate or unmanaged handoff command / 存在重复或非受管交接命令")
        groups.append(group)
    return json.dumps(obj, indent=2, ensure_ascii=False).encode()


@contextlib.contextmanager
def writes():
    """校验后逐项替换。失败时仅恢复仍与此次写入内容一致的文件。"""
    changes = []
    def put(path, old, new):
        require(blob(path) == old, "Concurrent change / 检测到并发修改 " + path.name)
        if old != new:
            write(path, new)
            changes.append((path, old, new))
    try:
        yield put
    except BaseException:
        for path, old, new in reversed(changes):
            if blob(path) == new:
                write(path, old)
        raise


def snapshot(label, data):
    root = HOME / "backups"
    root.mkdir(mode=0o700, exist_ok=True)
    require(root.resolve() == root and root.stat().st_uid == os.getuid(), "Invalid backup root / 备份目录无效")
    path = Path(tempfile.mkdtemp(prefix="desktop-handoff-" + label + time.strftime("%Y%m%d-%H%M%S") + "-", dir=root))
    for name, content in data.items():
        if content is not None:
            write(path / name, content)
            require(blob(path / name) == content, "Backup failed / 备份失败")
    return path


def install(settings_raw):
    cfg = SETTINGS["parse"](settings_raw)
    if MANIFEST.exists():
        require(blob(TARGET / "config.toml") == settings_raw, "Settings differ. Run upgrade --config FILE. / 配置有变化，请用 upgrade --config FILE")
        require(all(blob(program(n)) == blob(TARGET / n) for n in FILES), "Source differs. Run upgrade. / 程序有变化，请执行 upgrade")
        return verify()
    require(not TARGET.exists(), "Unmanaged installation directory / 目录不属于本工具管理")
    original = {p.name: blob(p) for p in (CONFIG, HOOKS)}
    config = original["config.toml"]
    require(config and tomllib.loads(config.decode()).get("features", {}).get("hooks", True),
            "A Codex config with hooks enabled is required / 需要已启用钩子的 Codex 配置")
    names = events(cfg)
    hooks = hook_bytes(original["hooks.json"], (), names)
    backup = snapshot("original-", original)
    TARGET.mkdir(mode=0o700)
    try:
        with writes() as put:
            contents = {n: blob(program(n)) for n in FILES}
            for n, raw in contents.items():
                require(raw is not None, "Missing source file / 源文件缺失 " + n)
                put(TARGET / n, None, raw)
            put(TARGET / "config.toml", None, settings_raw)
            put(HOOKS, original["hooks.json"], hooks)
            rows = matching(COMMAND, False, names)
            updated = trust_only(config, rows)
            put(CONFIG, config, updated)
            meta = dict(version=VERSION, codex_bin=BIN, command=COMMAND, backup=str(backup), settings_sha256=fingerprint(settings_raw),
                        original={n:fingerprint(d) for n,d in original.items()},
                        installed={p.name:fingerprint(blob(p)) for p in (CONFIG, HOOKS)},
                        programs={n:fingerprint(d) for n,d in contents.items()},
                        previous={r["key"]:trust_value(config,r["key"]) for r in rows},
                        trust={r["key"]:r["currentHash"] for r in rows}, events=names)
            put(MANIFEST, None, json.dumps(meta, indent=2).encode())
            return verify()
    except BaseException:
        if TARGET.exists() and not any(TARGET.iterdir()):
            TARGET.rmdir()
        raise


def preflight(selected, *, remove=False):
    """预检只读，升级时持锁重新检查。历史记录在下次真实写入时迁移。"""
    folder = TARGET / "state"
    if folder.exists() or folder.is_symlink():
        require(folder.is_dir() and folder.resolve() == folder and folder.stat().st_uid == os.getuid()
                and not folder.stat().st_mode & 0o077, "Unsafe state directory / 状态目录不安全")
    mode = None
    if not remove:
        require(selected is not None, "First migration requires --config FILE / 首次迁移请提供配置文件")
        mode = SETTINGS["parse"](selected)["handoff"]["history_mode"]
    counts = MIGRATION["inspect_records"](folder, mode, blob)
    blocked = counts["recovering"] or (remove and sum(counts[k] for k in ("unknown", "created", "bound", "project_inflight")))
    return dict(schema_version=MIGRATION["SCHEMA_VERSION"], states=counts, blocked=bool(blocked),
                action="Inspect project-confirm before removal / 卸载前请用 project-confirm 核对项目写入"
                if counts["project_inflight"] else "Review pending tasks in their source chats / 在原会话重新确认待办"
                if counts["review_required"] or counts["stage_pending"] or counts["project_pending"] else None)


def update(remove, settings_raw):
    """升级和卸载共用原始清单、并发检查和最小配置合并。保留全部用户状态。"""
    meta_raw = blob(MANIFEST)
    meta = read_meta()
    original = Path(meta["backup"])
    state = TARGET / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    require(state.resolve() == state and state.stat().st_uid == os.getuid() and not state.stat().st_mode & 0o077,
            "Invalid state directory / 状态目录无效")
    gate = state / ".group-lock"
    require(not gate.is_symlink() and not (state / ".lock").is_symlink(), "Unsafe lock / 状态锁不安全")
    with gate.open("a+b") as guard, (state / ".lock").open("a+b") as lock:
        # 与项目和分区写入保持相同锁顺序，禁止一半使用旧版本、一半使用新版本。
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Project or section busy / 正在核对项目或分区，请稍后再试") from None
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        require(blob(MANIFEST) == meta_raw, "Installation changed / 安装记录有变化")
        old = {n:blob(TARGET / n) for n in meta["programs"]}
        require(all(fingerprint(d) == meta["programs"][n] for n,d in old.items()), "Program changed / 程序文件有变化")
        old_settings = blob(TARGET / "config.toml")
        selected = settings_raw if settings_raw is not None else old_settings
        plan = preflight(selected, remove=remove)
        require(not plan["blocked"], "Pending recovery, delivery or project write / 请先核实接管、创建或项目写入结果")
        conf, hooks = blob(CONFIG), blob(HOOKS)
        prior_names = meta.get("events", NAMES)
        rows = matching(COMMAND, True, prior_names)
        owned = {r["key"]:r["currentHash"] for r in rows}
        require(meta.get("trust", owned) == owned, "Hook positions or hashes changed / 钩子位置或校验值有变化")
        previous = meta.get("previous")
        if previous is None:
            previous = {k:trust_value(blob(original / "config.toml"), k) for k in owned}
        if remove:
            # 仅在原始配置未被用户改过且仍为初次安装的内容时允许逐字节还原。
            new_conf = remove_trust(conf, owned, previous)
            new_hooks = hook_bytes(hooks, prior_names, ())
            if not meta.get("upgraded") and meta.get("version") == VERSION:
                if fingerprint(conf) == meta["installed"]["config.toml"]:
                    new_conf = blob(original / "config.toml")
                if fingerprint(hooks) == meta["installed"]["hooks.json"]:
                    new_hooks = blob(original / "hooks.json")
            saved = snapshot("removed-", {"config.toml":conf, "hooks.json":hooks})
            with writes() as put:
                put(CONFIG, conf, new_conf)
                put(HOOKS, hooks, new_hooks)
                require(not any(row.get("command") == COMMAND for row in app_hooks()),
                        "Managed hooks still visible / 受管钩子仍然存在")
                require(blob(MANIFEST) == meta_raw, "Installation changed / 安装记录有变化")
                TARGET.rename(saved / "removed")
            return {"uninstalled": True, "retained": str(saved)}
        names = events(SETTINGS["parse"](selected))
        programs = {n: blob(program(n)) for n in FILES}
        require(all(programs.values()), "Incomplete release / 发布包不完整")
        if (programs == old and selected == old_settings and names == prior_names
                and meta.get("version") == VERSION and meta.get("codex_bin") == BIN):
            return {**verify(), "preflight": plan}
        archived_meta = dict(meta, settings_sha256=fingerprint(old_settings))
        saved = snapshot("upgrade-", {**old, "installation.json":json.dumps(archived_meta, indent=2).encode(),
                                      "handoff-config.toml":old_settings})
        added = names.keys() - prior_names.keys()
        deleted = prior_names.keys() - names.keys()
        extra = {k:v for k,v in owned.items() if any(r["key"] == k and r["eventName"] not in names.values()
                                                     for r in rows)}
        new_conf = remove_trust(conf, extra, previous) if extra else conf
        with writes() as put:
            for name, data in programs.items():
                put(TARGET / name, old.get(name), data)
            put(TARGET / "config.toml", old_settings, selected)
            if added or deleted:
                put(HOOKS, hooks, hook_bytes(hooks, deleted, added))
                rows = matching(COMMAND, False, names)
                for row in rows:
                    if row["key"] not in owned:
                        previous[row["key"]] = trust_value(new_conf, row["key"])
                put(CONFIG, conf, trust_only(new_conf, [r for r in rows if r["key"] not in owned]))
            else:
                require(blob(CONFIG) == conf and blob(HOOKS) == hooks, "Configuration changed / 配置已变化")
            meta.update(version=VERSION, codex_bin=BIN, upgraded=True, events=names, settings_sha256=fingerprint(selected),
                        programs={n:fingerprint(d) for n,d in programs.items()},
                        previous={r["key"]: previous[r["key"]] for r in rows},
                        trust={r["key"]:r["currentHash"] for r in rows})
            put(MANIFEST, meta_raw, json.dumps(meta, indent=2).encode())
            return {**verify(), "snapshot":str(saved), "preflight":plan}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Codex Desktop Handoff " + VERSION)
    parser.add_argument("action", choices=["install", "upgrade", "uninstall", "verify", "doctor", "preflight", "check-config"])
    parser.add_argument("--config", type=Path, help="Reviewed handoff TOML, never the global Codex config")
    parser.add_argument("--accept-hooks", action="store_true", help="Trust the reviewed commands and selected options")
    parser.add_argument("--codex-bin", help="Absolute path to the Codex binary bundled with the desktop app")
    opts = parser.parse_args()
    require(sys.version_info >= (3,11), "Python 3.11+ required / 需要 Python 3.11 以上版本")
    settings = blob(opts.config.resolve(strict=True)) if opts.config else None
    if settings is not None:
        SETTINGS["parse"](settings)
    if opts.action == "check-config":
        require(settings is not None, "Provide --config FILE / 请指定 --config FILE")
        print("Valid settings")
        return
    if sys.platform != "darwin" and opts.action in ("install", "upgrade", "uninstall"):
        raise RuntimeError("This preview supports macOS desktop installations only / 此预览版仅支持 macOS 桌面安装")
    require(HOME.is_dir() and HOME.stat().st_uid == os.getuid() and HOME != Path("/"), "Invalid Codex home / Codex 目录无效")
    require(not TARGET.is_symlink(), "Invalid installation path / 安装路径无效")
    if opts.action == "preflight":
        read_meta()
        plan = preflight(settings if settings is not None else blob(TARGET / "config.toml"))
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        if plan["blocked"]:
            raise SystemExit(1)
        return
    global BIN
    BIN = find_bin(opts.codex_bin)
    if opts.action == "doctor":
        doctor()
        return
    if opts.action == "verify":
        print(json.dumps(verify(), indent=2))
        return
    if opts.action != "uninstall":
        require(opts.accept_hooks, "Review the code and settings first. Pass --accept-hooks to opt in. / 核对代码和配置后，通过 --accept-hooks 授权")
    if opts.action == "install":
        require(settings is not None, "Provide --config FILE / 请指定 --config FILE")
    require(not (HOME / ".desktop-handoff.lock").is_symlink(), "Invalid installation lock / 安装锁无效")
    with (HOME / ".desktop-handoff.lock").open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = install(settings) if opts.action == "install" else update(opts.action == "uninstall", settings)
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc) if isinstance(exc, (RuntimeError, ValueError)) else f"Operation aborted / 操作中止 {type(exc).__name__}")
