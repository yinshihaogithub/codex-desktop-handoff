"""共用的只读升级预检与状态迁移。下一次正常保存时才写入新格式。"""
from collections import Counter
import json
import re
from uuid import UUID

SCHEMA_VERSION = 1
PHASES = {None, "requested", "ready", "claimed", "received", "skipped", "unsafe_file",
          "recovering", "recovered", "review_required"}


def migrate(record, mode):
    """只在旧元数据能证明原意时沿用申请。绝不推断旧领取尚未发送。"""
    if not isinstance(record, dict):
        raise ValueError("Invalid handoff record / 交接记录格式错误")
    version = record.get("schema_version", 0)
    phase = record.get("phase")
    if type(version) is not int or version not in (0, SCHEMA_VERSION) or phase not in PHASES:
        raise ValueError("Unsupported state version or phase / 状态版本或阶段不受支持")
    state = dict(record, schema_version=SCHEMA_VERSION)
    if phase in ("requested", "ready"):
        valid = (state.get("observed_turn") and state["observed_turn"] == state.get("requested_turn")
                 and isinstance(state.get("request_id"), str)
                 and re.fullmatch("[0-9a-f]{24}", state["request_id"])
                 and {"prompted", "blocked", "before", "root", "cwd"} <= state.keys()
                 and state.get("history_mode") == mode)
        if not valid:
            state.update(phase="review_required", pending_intent=True, previous_phase=phase)
            state.pop("request_id", None)
    if phase == "claimed":
        if not version:
            state["delivery"] = "bound" if state.get("expected_child") else "unknown"
            state["legacy_claim"] = True
        delivery = state.get("delivery")
        if delivery not in ("prepared", "unknown", "created", "bound"):
            raise ValueError("Invalid delivery state / 创建阶段无效")
        if (delivery == "bound") != bool(state.get("expected_child")) or (
                delivery == "created") != bool(state.get("candidate_child")):
            raise ValueError("Conflicting recipient / 接手编号与阶段冲突")
    return state


def inspect_records(folder, mode, read):
    """仅报告数量，不向安装器输出会话编号、路径或摘要。"""
    counts = Counter(records=0, legacy=0, review_required=0, recovering=0,
                     prepared=0, unknown=0, created=0, bound=0, project_inflight=0, project_pending=0, stage_pending=0)
    for path in folder.glob("*.json"):
        if not re.fullmatch("[0-9a-f-]{36}", path.stem):
            continue
        if str(UUID(path.stem)) != path.stem:
            raise ValueError("Invalid state filename / 状态文件名无效")
        raw = json.loads(read(path))
        state = migrate(raw, mode)
        counts["records"] += 1
        counts["legacy"] += int(not raw.get("schema_version"))
        counts["project_inflight"] += int(bool(state.get("project_operation", {}).get("inflight")))
        counts["project_pending"] += int(bool(state.get("project_pending") or state.get("project_operation")))
        counts["stage_pending"] += int(bool(state.get("stage_operation")))
        phase = state.get("phase")
        if phase in ("review_required", "recovering"):
            counts[phase] += 1
        if phase == "claimed":
            counts[state["delivery"]] += 1
    return dict(counts)
