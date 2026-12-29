"""只用临时日志演示检查点和交接信号，绝不访问桌面工具。"""
from pathlib import Path
import runpy

fixtures = runpy.run_path(str(Path(__file__).resolve().parents[1]/"tests/test_handoff.py"))
case = fixtures["Handoff"]()
try:
    case.setUp()
    for n in range(1, 79):
        case.record(case.log, case.key, str(n))
        if n not in (1, 40, 55, 78):
            continue
        case.h.hook(case.evt)
        if n in (40, 55):
            case.h.checkpoint(case.body + str(n).encode(), str(n))
        state = case.h.load(case.key)
        print(case.h.progress(state), state.get("phase", "watching"),
              "checkpoint", state.get("checkpoint", {}).get("rounds", "-"))
    assert state["phase"] == "requested" and not case.doc.exists()
    case.stage(case.body, state["request_id"])
    job = case.claim()
    assert "真实摘要" not in job["prompt"]
    print("三行总结预览")
    print("\n".join(job["prompt"].splitlines()[1:4]))
    print("Demo complete. No desktop calls.")
finally:
    case.doCleanups()
