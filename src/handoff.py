"""Codex Desktop 本地交接命令入口。"""
import json
import os
from pathlib import Path
import runpy
import shlex
import sys
import time

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from state import MAX_DOC, Refuse, State, check, current, encode, SECTIONS as ZH_SECTIONS
from usage import Usage
from checkpoint import Checkpoint, EN_SECTIONS
from cleanup import Cleanup, DAY, PROGRAMS
from forecast import Forecast
from hooks import Hooks
from recovery import Recovery
from transfer import Transfer
from projects import Projects
from diagnostics import Diagnostics
from messages import localize
import settings
sys.path.pop(0)


class Handoff(State, Usage, Checkpoint, Forecast, Hooks, Transfer, Projects, Recovery, Cleanup, Diagnostics):
    """每个命令使用独立的安装目录和已验证配置。"""
    Refuse = Refuse
    current = staticmethod(current)
    DAY, PROGRAMS = DAY, PROGRAMS
    time, runpy = time, runpy
    SETTINGS = vars(settings)

    def __init__(self, base):
        self.BASE, self.HOME, self.STATE = base, base.parent, base / "state"
        self.CFG = settings.load_config(base / "config.toml")
        self.OPTIONS, self.CLEAN = self.CFG["handoff"], self.CFG["cleanup"]
        self.configured_options = dict(self.OPTIONS)
        self.FORECAST, self.DISPLAY = self.CFG["forecast"], self.CFG["display"]
        self.EN = self.DISPLAY["language"] == "en"
        self.SECTIONS = EN_SECTIONS if self.EN else ZH_SECTIONS
        self.MARKS = tuple(map(str, self.CFG["checkpoint"]["thresholds"]))
        self.KEEP_VERSIONS = self.CLEAN["checkpoint_versions"]
        self.CLEANUP_LOG = self.STATE / ".cleanup"
        self.select_limits({})

    def check_authorization(self):
        """长查询结束或发起外部写入前，重新核对本进程启动时的授权。"""
        check(settings.load_config(self.BASE / "config.toml")["handoff"] == self.configured_options,
              "Handoff settings changed / 交接配置已变化，请重新核对")

    def select_limits(self, state):
        """只对精确匹配的原项目应用三个用量阈值。"""
        limits = self.OPTIONS | self.CFG["projects"].get(state.get("root"), {})
        self.ROUNDS = limits["max_rounds"]
        self.PARALLEL_ROUNDS = limits["parallel_max_rounds"]
        self.TOKENS = limits["max_context_tokens"]
        self.PARALLEL_WARN, self.CHILD_WRAP, self.PARALLEL_COLLECT = (
            max(1, self.PARALLEL_ROUNDS - n) for n in (15, 10, 5))
        self.SOLO_WARN, self.SOLO_WRAP = max(1, self.ROUNDS - 18), max(1, self.ROUNDS - 8)

    def command(self):
        # 用绝对解释器和隔离模式，避免项目目录内的同名模块影响钩子。
        path = self.BASE / "handoff.py"
        if path.is_relative_to(Path.home()):
            return shlex.join([sys.executable, "-IS"]) + ' "$HOME"/' + shlex.quote(str(path.relative_to(Path.home())))
        return shlex.join([sys.executable, "-IS", str(path)])

    def main(self):
        os.umask(0o077)
        args = sys.argv[1:]
        if args == ["hook"]:
            try:
                result = self.hook(json.load(sys.stdin))
            except Refuse:
                # 不属于本机桌面会话的事件无需介入。
                result = {}
            except (KeyError, TypeError, ValueError, OSError, AttributeError):
                result = {"systemMessage": ("Handoff event or storage error. Run install.py doctor." if self.EN else
                                            "交接事件或状态存储异常，请运行 install.py doctor。")}
            if "systemMessage" in result:
                result["systemMessage"] = localize(result["systemMessage"], self.EN)
            print(encode(result))
        elif args in (["cleanup-preview"], ["cleanup-status"]):
            with self.locked():
                if args == ["cleanup-preview"]:
                    summary = self.cleanup(int(time.time()), dry=True, active=os.getenv("CODEX_THREAD_ID"))
                else:
                    summary = json.loads(self.read_owned(self.CLEANUP_LOG)) if self.CLEANUP_LOG.exists() else None
            print(encode(summary))
        elif args and args[0] == "skip":
            check(len(args) == 2 and args[1] in ("completed", "paused", "cancelled", "waiting", "denied"),
                  "Usage / 用法 skip completed|paused|cancelled|waiting|denied")
            with self.locked():
                key = current()
                state = self.load(key)
                turn = state.get("observed_turn") or state.get("requested_turn")
                check(turn and state.get("phase") in (None, "requested", "ready"), "当前没有待交接任务")
                state.pop("visible_recap", None)
                state.pop("stage_operation", None)
                state.update(phase="skipped", skipped_turn=turn, skip_reason=args[1], skip_ack=False,
                             pending_intent=args[1] in ("paused", "waiting", "denied") and bool(state.get("requested_turn")))
                self.store(key, state)
            print(localize("本轮不交接", self.EN))
        elif len(args) in (1, 2) and args[0] == "checkpoint":
            print(localize(self.checkpoint(sys.stdin.buffer.read(8193), *args[1:]), self.EN))
        elif len(args) in (1, 2) and args[0] in ("monitor", "watch"):
            try:
                self.monitor(*args[1:], watch=args[0] == "watch")
            except KeyboardInterrupt:
                pass
        elif len(args) == 2 and args[0] in ("preview", "recover"):
            print(self.recover(args[1], preview=args[0] == "preview"))
        elif len(args) in (1, 2) and args[0] == "diagnose":
            print(encode(self.diagnose(*args[1:])))
        elif len(args) in (1, 2) and args[0] == "history":
            key = args[1] if len(args) == 2 else current()
            print(self.dashboard(self.chain(key, history=True), history=True))
        elif len(args) in (1, 2, 3) and args[0] in ("chain", "dashboard", "group-scan"):
            as_json = args[-1] == "--json"
            params = args[1:-1] if as_json else args[1:]
            check(len(params) <= 1, "参数错误")
            key = params[0] if params else current()
            if args[0] == "group-scan":
                print(encode(self.group_scan(key)))
            else:
                rows = self.chain(key)
                print(encode(rows) if as_json else self.tree(rows) if args[0] == "chain" else self.dashboard(rows))
        elif len(args) in (3, 4) and args[0] == "project-chain":
            check(len(args) == 3 or args[3] == "--apply", "参数错误")
            print(encode(self.project_chain(args[1], args[2], apply=len(args) == 4)))
        elif len(args) in (2, 3) and args[0] == "project-confirm":
            print(encode(self.confirm_project(*args[1:])))
        elif len(args) == 2 and args[0] == "show-sidebar":
            print(self.sidebar_code([r["thread"] for r in self.chain(args[1])]))
        elif len(args) in (3, 4) and args[0] == "group-repair":
            check(len(args) == 3 or args[3] == "--apply", "参数错误")
            result = self.grouping(args[1], args[2], repair=True, preview=len(args) == 3)
            print(encode(result))
            if result.get("status") == "unconfirmed":
                raise SystemExit(1)
        elif args == ["read-previous"]:
            print(self.read_previous())
        elif len(args) == 2 and args[0] == "resume-stage":
            print(self.resume_stage(args[1]))
        elif args == ["show-open"]:
            print(self.show_open())
        elif args and args[0] == "stage":
            recap = args[-1] == "--recap"
            params = args[1:-1] if recap else args[1:]
            check(len(params) <= 2 and (not recap or params), "Invalid stage arguments / 摘要参数错误")
            print(self.stage(sys.stdin.buffer.read(MAX_DOC + (1280 if recap else 0) + 1), *params, recap=recap))
        elif len(args) == 4 and args[0] == "claim-v3":
            print(encode(self.claim(*args[1:])))
        elif len(args) == 3 and args[0] in ("dispatch", "created", "bind"):
            self.delivery_step(*args)
        elif len(args) in (1, 2) and args[0] == "release":
            self.release(*args[1:])
        elif len(args) == 2 and args[0] == "show-verify":
            print(self.verification(args[1]))
        elif len(args) == 3 and args[0] == "verified-bind":
            self.verified_bind(*args[1:])
        elif len(args) == 2 and args[0] == "recheck":
            print(self.receive(args[1]))
        elif len(args) == 3 and args[0] == "receive":
            print(self.receive(*args[1:]))
        elif len(args) == 2 and args[0] == "archive-check":
            print(encode(self.archive_previous(args[1])))
        elif len(args) == 2 and args[0] == "archive-recheck":
            print(encode(self.archive_previous(args[1], recheck=True)))
        elif len(args) == 3 and args[0] == "archive-result":
            self.archive_previous(args[1], args[2])
        elif args == ["status"] and not (os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")):
            print(encode(dict(paused=(self.BASE / "PAUSED").exists(), rounds_limit=self.ROUNDS, parallel_rounds_limit=self.PARALLEL_ROUNDS,
                              tokens_limit=self.TOKENS, sessions=len(list(self.STATE.glob("*.json"))))))
        elif len(args) in (1, 2) and args[0] == "status":
            with self.locked():
                key = args[1] if len(args) > 1 else current()
                state = self.load(key)
                if state:
                    state["segment"] = self.segment_number(key, state)
            self.select_limits(state)
            self.refresh_status(key, state)
            if state.get("stats") and not state.get("snapshot_stale"):
                self.sample(state, time.time())
            if state.get("compacted_at"):
                print(encode({**state, "paused": (self.BASE / "PAUSED").exists(), "progress": None, "rounds": None}))
                return
            rounds, main_count, child_count = self.totals(state)
            stats = state.get("stats", {})
            print(encode(dict(phase=state.get("phase", "watching" if stats else "unseen"),
                              schema_version=state.get("schema_version"), delivery=state.get("delivery"),
                              action=self.next_action(state), candidate=state.get("candidate_child"),
                              expected=state.get("expected_child"), tokens_limit=self.TOKENS,
                              segment=state.get("segment"), progress=self.progress(state) if state else None,
                              rounds=rounds, main_responses=main_count, child_responses=child_count,
                              active_children=self.active_children(state), rounds_limit=self.rounds_limit(state),
                              skip_reason=state.get("skip_reason") if state.get("phase") == "skipped" else None,
                              pending_intent=state.get("pending_intent", False),
                              pre_seen=state.get("pre_seen", False), pre_recognized=state.get("pre_recognized", False),
                              pre_denied=state.get("pre_denied", 0), reminders=state.get("reminders", 0), ready_notified=state.get("ready_notified", False),
                              count_source="response_id" if main_count is not None else "estimated",
                              snapshot_stale=state.get("snapshot_stale", False),
                              tokens=stats.get("tokens", 0), events=state.get("events", 0),
                              post_tool=state.get("post_seen", False), last_event=state.get("last_event"),
                              paused=(self.BASE / "PAUSED").exists(), child=state.get("child"),
                              archive=state.get("archive"), storage=state.get("storage"),
                              history_mode=self.OPTIONS["history_mode"], group_result=state.get("group_result"),
                              group_receipt=state.get("group_receipt"),
                              trigger_reason=state.get("trigger_reason") if state.get("phase") in
                                  ("requested", "ready", "claimed", "received") else None,
                              project_result=state.get("project_result"),
                              project_pending=bool(state.get("project_pending") or state.get("project_source_pending")
                                                   or state.get("project_operation")),
                              stage_pending=bool(state.get("stage_operation")),
                              project_inflight=state.get("project_operation", {}).get("inflight"),
                              forecast=self.forecast(state, time.time()), notices=state.get("notices", []),
                              checkpoint={k: v for k, v in state.get("checkpoint", {}).items()
                                          if k in ("rounds", "reason", "saved_at")} or None,
                              cleanup_due=state.get("cleanup_due"), recovered_by=state.get("recovered_by"))))
        elif args == ["pause"]:
            with self.locked():
                (self.BASE / "PAUSED").touch(mode=0o600)
            print(localize("自动交接已暂停", self.EN))
        elif args == ["resume"]:
            with self.locked():
                (self.BASE / "PAUSED").unlink(missing_ok=True)
            print(localize("自动交接已启用", self.EN))
        else:
            raise Refuse("Commands / 可用命令 status diagnose chain dashboard history read-previous resume-stage project-chain project-confirm show-sidebar group-scan group-repair release show-verify recheck cleanup-preview cleanup-status monitor watch preview recover checkpoint pause resume")


try:
    runtime = Handoff(BASE)
except (ValueError, OSError) as exc:
    if __name__ == "__main__" and sys.argv[1:] == ["hook"]:
        print(encode({"systemMessage": "Invalid configuration / 交接配置无效，运行 install.py doctor"}))
        sys.exit(0)
    raise SystemExit(f"Configuration error / 交接配置异常 {exc}") from None


if __name__ == "__main__":
    try:
        runtime.main()
    except Refuse as e:
        sys.exit(localize(str(e), runtime.EN))
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        sys.exit("Handoff failed. Check settings and storage." if runtime.EN else "交接未完成，请检查配置和文件访问权限")
