"""所有有副作用的功能都需要安装配置明确开启。遇到错误拒绝加载整份配置。"""
from pathlib import Path
import tomllib

VERSION = "0.5.0"
CONFIG_VERSION = 1
V3_MODULES = ("state.py", "usage.py", "forecast.py", "checkpoint.py", "cleanup.py", "recovery.py",
           "migration.py", "diagnostics.py", "transfer.py", "hooks.py", "messages.py", "verify.js")
V4_MODULES = V3_MODULES + ("projects.py", "sidebar.js")
MODULES = V4_MODULES + ("process.js",)
PROGRAMS = ("group.py", "settings.py", "handoff.py", "open.js", "archive.js", "install.py", "README.md") + MODULES
LIMITS = {"max_rounds", "parallel_max_rounds", "max_context_tokens"}
SCHEMA = {
    "handoff": dict(enabled=bool, auto_create=bool, history_mode=("keep", "group", "project", "archive"),
                    persistent_effort=("stop", "ultra"), max_rounds=(2, 1000000),
                    parallel_max_rounds=(1, 1000000), max_context_tokens=(1000, 100000000),
                    bind_timeout_seconds=(1, 300), reminder_interval=(1, 100), pre_tool_guard=bool),
    "agents": dict(wait_seconds=(10, 120), wrap_wait_seconds=(10, 120)),
    "checkpoint": dict(enabled=bool, thresholds=list),
    "forecast": dict(enabled=bool, window_seconds=(5, 3600), reserve_seconds=(1, 600),
                     per_agent_seconds=(0, 120)),
    "cleanup": dict(enabled=bool, handoff_retention_days=(1, 3650), state_retention_days=(1, 3650),
                    checkpoint_versions=(1, 1000), backup_versions=(1, 1000), temporary_hours=(1, 8760)),
    "display": dict(language=("zh-CN", "en"), show_progress=bool),
}


def parse(data):
    """拒绝拼错的键、布尔值冒充数字和缺失的授权选项。"""
    cfg = tomllib.loads(data.decode("utf-8"))
    version = cfg.pop("config_version", 0)
    if type(version) is not int or version not in (0, CONFIG_VERSION):
        raise ValueError("Unsupported config_version / 配置版本不受支持")
    projects = cfg.pop("projects", {})
    if cfg.keys() != SCHEMA.keys():
        raise ValueError("Expected sections / 配置节应为 " + ", ".join(SCHEMA))
    # v0.1 只支持归档开关，严格按原配置迁移，禁止同时给出两套指令。
    handoff = cfg["handoff"]
    if not version and isinstance(handoff, dict):
        handoff.setdefault("bind_timeout_seconds", 30)
    if isinstance(handoff, dict) and "auto_archive" in handoff:
        if "history_mode" in handoff or type(handoff["auto_archive"]) is not bool:
            raise ValueError("Use either history_mode or a legacy boolean auto_archive / 历史模式只接受一种写法")
        handoff["history_mode"] = "archive" if handoff.pop("auto_archive") else "keep"
    for section, rules in SCHEMA.items():
        item = cfg[section]
        if not isinstance(item, dict) or item.keys() != rules.keys():
            raise ValueError(f"Expected [{section}] keys / 需要的配置项 " + ", ".join(rules))
        for name, rule in rules.items():
            value = item[name]
            if rule is list:
                valid = (type(value) is list and all(type(n) is int and 0 < n <= 1000000 for n in value)
                         and sorted(set(value)) == value)
            elif rule is bool:
                valid = type(value) is bool
            elif type(rule[0]) is str:
                valid = value in rule
            else:
                valid = type(value) is int and rule[0] <= value <= rule[1]
            if not valid:
                raise ValueError(f"Invalid setting / 无效配置 {section}.{name}")
    handoff, clean = cfg["handoff"], cfg["cleanup"]
    if handoff["parallel_max_rounds"] > handoff["max_rounds"]:
        raise ValueError("parallel_max_rounds must not exceed max_rounds / 并行阈值不能超过单独阈值")
    if not handoff["auto_create"] and (handoff["history_mode"] != "keep" or handoff["pre_tool_guard"]):
        raise ValueError("archive, group, project and pre_tool_guard require auto_create / 需要开启自动创建")
    if clean["state_retention_days"] < clean["handoff_retention_days"]:
        raise ValueError("state_retention_days must cover handoff_retention_days / 状态保留期不能短于摘要")
    if cfg["agents"]["wrap_wait_seconds"] > cfg["agents"]["wait_seconds"]:
        raise ValueError("wrap_wait_seconds exceeds wait_seconds / 收尾等待时间过长")
    if not isinstance(projects, dict):
        raise ValueError("Invalid projects / 项目配置无效")
    for root, limits in projects.items():
        # 仅匹配显式原目录，接手方临时目录不能改变原任务的策略或扩大授权。
        if (not root.startswith("/") or root.startswith("//") or str(Path(root)) != root
                or ".." in Path(root).parts or root == "/" or not isinstance(limits, dict)
                or not limits or not limits.keys() <= LIMITS):
            raise ValueError("Invalid project root or limits / 项目目录或阈值无效")
        for name, value in limits.items():
            low, high = SCHEMA["handoff"][name]
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Invalid project limit / 项目阈值无效 " + name)
        effective = handoff | limits
        if effective["parallel_max_rounds"] > effective["max_rounds"]:
            raise ValueError("Invalid parallel limit / 项目并行阈值超过单独阈值")
    return dict(cfg, config_version=CONFIG_VERSION, projects=projects)


def load_config(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("A regular handoff config.toml is required / 请提供常规交接配置文件")
    return parse(path.read_bytes())
