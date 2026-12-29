"""所有有副作用的功能都需要安装配置明确开启。遇到错误拒绝加载整份配置。"""
from pathlib import Path
import tomllib

VERSION = "0.2.0"
SCHEMA = {
    "handoff": dict(enabled=bool, auto_create=bool, history_mode=("keep", "group", "archive"),
                    persistent_effort=("stop", "ultra"), max_rounds=(2, 1000000),
                    parallel_max_rounds=(1, 1000000), max_context_tokens=(1000, 100000000),
                    reminder_interval=(1, 100), pre_tool_guard=bool),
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
    if cfg.keys() != SCHEMA.keys():
        raise ValueError("Expected sections: " + ", ".join(SCHEMA))
    # v0.1 只支持归档开关，严格按原配置迁移，禁止同时给出两套指令。
    handoff = cfg["handoff"]
    if isinstance(handoff, dict) and "auto_archive" in handoff:
        if "history_mode" in handoff or type(handoff["auto_archive"]) is not bool:
            raise ValueError("Use either history_mode or a legacy boolean auto_archive")
        handoff["history_mode"] = "archive" if handoff.pop("auto_archive") else "keep"
    for section, rules in SCHEMA.items():
        item = cfg[section]
        if not isinstance(item, dict) or item.keys() != rules.keys():
            raise ValueError(f"Expected [{section}] keys: " + ", ".join(rules))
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
                raise ValueError(f"Invalid setting: {section}.{name}")
    handoff, clean = cfg["handoff"], cfg["cleanup"]
    if handoff["parallel_max_rounds"] > handoff["max_rounds"]:
        raise ValueError("parallel_max_rounds must not exceed max_rounds")
    if not handoff["auto_create"] and (handoff["history_mode"] != "keep" or handoff["pre_tool_guard"]):
        raise ValueError("archive, group and pre_tool_guard require auto_create")
    if clean["state_retention_days"] < clean["handoff_retention_days"]:
        raise ValueError("state_retention_days must cover handoff_retention_days")
    if cfg["agents"]["wrap_wait_seconds"] > cfg["agents"]["wait_seconds"]:
        raise ValueError("wrap_wait_seconds exceeds wait_seconds")
    return cfg


def load_config(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("A regular handoff config.toml is required")
    return parse(path.read_bytes())
