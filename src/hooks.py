"""处理桌面事件、用量提示及交接申请。"""
import re
import secrets
import time
from pathlib import Path
from state import Refuse, check, sid


class Hooks:
    def footer(self, state):
        n = self.totals(state)[0]
        hint = "有子代理时 wait_agent 每次显式设置 timeout_ms=20000，返回后检查最新用量。"
        if self.active_children(state) and n >= self.PARALLEL_WARN:
            hint = "停止派发新子代理，wait_agent 每次显式设置 timeout_ms=10000（10 秒），返回后检查最新用量。"
            if n >= self.CHILD_WRAP:
                hint += "已有子代理立即收尾，优先返回已有结果和未完成项。"
            if n >= self.PARALLEL_COLLECT:
                hint += "只收集已有结果，停止新的探索，优先整理交接。"
        elif n >= self.SOLO_WRAP:
            hint = "停止派发子代理，现有子代理尽快收尾，wait_agent 每次显式设置 timeout_ms=10000（10 秒），优先保存进度。"
        elif n >= self.SOLO_WARN:
            hint = "不要再批量派发子代理，准备交接，wait_agent 每次显式设置 timeout_ms=10000（10 秒）。"
        estimate = state.get("prediction", {})
        if estimate.get("warning"):
            ahead = estimate["seconds_left"]
            hint += (f"近期用量估计约 {ahead:g} 秒触及本地阈值，活跃子代理 {self.active_children(state)} 个，"
                     f"剩余 {estimate['rounds_left']} 次。提前收尾，停止新增并行工作。")
        wait = self.CFG["agents"]["wrap_wait_seconds" if "10000" in hint else "wait_seconds"]
        hint = re.sub(r"timeout_ms=(20000|10000)", f"timeout_ms={wait * 1000}", hint).replace("（10 秒）", f"（{wait} 秒）")
        if self.EN:
            hint = f"With agents, use wait_agent timeout_ms={wait*1000} and check usage after each wait."
            if self.active_children(state) and n >= self.PARALLEL_WARN or n >= self.SOLO_WARN:
                hint += " Avoid new agents and prepare to hand off."
            if self.active_children(state) and n >= self.CHILD_WRAP:
                hint += " Collect results and wrap up now."
            if estimate.get("warning"):
                hint += f" Estimated {estimate['seconds_left']:g}s left. Save progress now."
            return hint + (" For ordinary answers append this progress line once unless asked to omit it.\n\n`"
                           + self.progress(state) + "`" if self.DISPLAY["show_progress"] else "")
        if not self.DISPLAY["show_progress"]:
            return hint
        return (hint + "普通最终回复正文后空一行，单独照录下面一行 Markdown 行内代码，保留两端反引号，"
                "仅一次。指定格式、纯代码或用户要求省略时不加。不为刷新另调工具。\n\n`" + self.progress(state) + "`")

    def request(self, state):
        sections = "\n\n".join("## " + h for h in self.SECTIONS)
        title_arg = hint = ""
        if self.OPTIONS["history_mode"] in ("group", "project"):
            title_arg = " 'TOPIC'"
            hint = ("Replace TOPIC with a redacted 2–40 character topic for this segment. Only letters, numbers, spaces and hyphens. It will be visible in the sidebar.\n"
                    if self.EN else "把 TOPIC 替换为本段实际工作内容的脱敏短标题，保留单引号，只用汉字、字母、数字、空格和短横线，2 至 40 字。标题会展示在侧栏，不含路径、账号或私密信息。\n")
        if self.OPTIONS["history_mode"] == "project":
            hint += ("The topic may become a local project name.\n" if self.EN else "标题可能用于本地项目名称。\n")
        hint += ("Fill DONE, CHECKED and NEXT separately for the first chat message. Keep the labels and blank line. "
                 "Use 2–100 characters per line, letters, numbers, spaces and simple punctuation. No paths, links, names, IDs or private details. State when untested.\n"
                 if self.EN else "前三行直接展示在新会话开头。分别填写已完成、实际验证和下一步，未验证须写明。保留英文标签和空行，"
                 "每行正文 2 至 100 字，只用中英文字、数字、空格和简单标点，不含路径、链接、姓名、编号或私有资料。\n")
        s = state["stats"]
        if self.EN:
            return f"""{self.footer(state)}
Handoff requested. Recheck the latest user intent. Do not start more work. If done, paused, cancelled, waiting for a decision or lacking permission, run {self.command()} skip REASON (completed|paused|cancelled|waiting|denied) if allowed, then stop.
For unfinished work, collect existing agent results and finish pending writes. Use tools.exec_command with a short redacted summary. No credentials, private code, raw logs or transcript. Fill all five sections and list the first next action.
{hint}{self.command()} stage {state['request_id']}{title_arg} --recap <<'HANDOFF_END'
DONE |
CHECKED |
NEXT |

{sections}
HANDOFF_END
Review and run the returned JavaScript directly once in functions.exec. Keep the model and project. Do not retry uncertain creation. If stage was aborted before dispatch, retry only stage. Finish with a short, redacted recap of completed work, checks and next steps plus the new link."""
        return f"""{self.footer(state)}\n本机配置已启用交接，先复核最新用户意图。本段主会话和子代理合计约 {self.totals(state)[0]} 次，最近上下文约 {s['tokens']} tokens。
若任务已验收、用户取消/暂停、待用户决定或权限不足，切勿开新对话。若本轮允许执行命令，运行 {self.command()} skip 原因 后结束，原因仅可选 completed、paused、cancelled、waiting、denied。否则任务尚未完成时现在执行交接，别再开始新工作。收尾最小改动，先等已有子代理和写操作结束，收齐已返回的子代理消息后立即写简短摘要。若写摘要的工具明确返回 aborted before dispatch，待消息收齐后重试写摘要，不要回到原任务。创建会话的调用结果不明时严禁重试。不要压缩、换模型、复制聊天记录、伪造验证或重复派发。思考强度按当前配置处理，未开启转换时遇到 persistent 停止创建。
用 functions.exec 的 tools.exec_command 在当前线程运行下列命令，把各标题下的空行补成真实简明的交接内容。只写相对路径、符号和摘要，不含账号、密钥、身份信息、私有源码、保密资料或未脱敏日志。按顺序写 1 至 3 条下一步。无需另写文件。
{hint}{self.command()} stage {state['request_id']}{title_arg} --recap <<'HANDOFF_END'
DONE |
CHECKED |
NEXT |

{sections}
HANDOFF_END
stage 成功会输出用户已授权的开会话代码。检查其只使用当前线程、同一项目和模型，然后立即在 functions.exec 直接运行返回的 JS 一次，不用 eval，不要只向用户展示命令。它会调用 mcp__codex_app__create_thread 并发出首条消息。成功后先向用户简要总结本段的完成事项、验证和遗留问题，再给出新会话链接并停止原任务；失败时说明原因和本机私有文件位置 ~/.codex/desktop-handoff/state/当前线程完整编号/HANDOFF.md，不要盲目重试、改用终端或另建重复会话。"""

    def followup(self, state, ready=False):
        prefix = self.footer(state) + "\n"
        if not ready and state.get("stage_operation"):
            resume = f"{self.command()} resume-stage {state['request_id']}"
            return prefix + (f"Staging interrupted. Check the original document. To finish a complete local write use {resume}. "
                             "Stop on mismatch. Never repeat creation." if self.EN else
                             f"摘要提交中断，先核对原文。已完整落盘时运行 {resume} 补齐本地记录。内容不符立即停止，勿重复创建。")
        if self.EN:
            instruction = ("Summary ready. Do not rewrite. Use show-open if needed. Run once only before a creation attempt."
                           if ready else "Summary pending. Stop new work, collect agents and run stage with the three recap lines and five sections.")
            return prefix + instruction + f" Never repeat uncertain creation. To end, run {self.command()} skip REASON (completed|paused|cancelled|waiting|denied)."
        guard = (f"若任务已完成、取消、暂停、待用户决定或权限不足，运行 {self.command()} skip 原因 后结束，原因仅可选 completed、paused、cancelled、waiting、denied。"
                 "创建结果不明时不要重试。")
        if ready:
            return (prefix + "交接摘要已写好，不要重写。仅在任务仍需继续且尚未尝试创建时，"
                    "立即核对并执行上一步返回的同项目、同模型开会话代码一次。"
                    f"若未收到代码，运行 {self.command()} show-open 只读取回代码。"+ guard)
        return (prefix + "交接尚未写入。停止新探索，收齐子代理消息，按本轮交接指令完成三行展示总结和五节摘要。"
                "若上次 stage 明确返回 aborted before dispatch，收齐消息后重试该步骤。"
                "若文件冲突或权限异常，保留现场并报告。"+ guard)

    def reopen(self, key, state):
        """保留上一支已核验的关系，撤销旧归档权，下一段可以产生独立分支。"""
        child = state.get("child") if state["phase"] == "received" else state.get("recovered_by")
        check(child and self.load(child).get("parent") == key, "交接关系不完整")
        edge = {k: state[k] for k in ("phase", "child", "recovered_by", "expected_child", "history_mode", "topic",
                                     "group_result", "archive", "before", "received_at", "requested_turn", "storage", "sent_recap")
                if k in state}
        keep = ("parent", "root", "cwd", "meter", "stats", "segment", "section_id", "generated_title",
                "group_receipt", "project_result", "project_operation", "project_pending",
                "project_source_pending", "project_history", "events", "post_seen", "pre_seen", "pre_recognized", "pre_denied")
        resumed = {k: state[k] for k in keep if k in state}
        if state.get("project_pending"):
            resumed["project_pending_child"] = sid(state.get("project_pending_child", child))
        resumed["branches"] = [*state.get("branches", []), edge]
        resumed["resumed"] = True
        return resumed

    def pre_tool(self, event):
        """只拦截明确可识别的新增工作。通用执行器和交接、等待、停止工具一律放行。"""
        if not self.OPTIONS["pre_tool_guard"] or event.get("agent_id") or event.get("agent_type"):
            return {}
        with self.open_rollout(Path(event["transcript_path"])) as (_, meta):
            key = sid(event["session_id"])
            if meta["id"] != key or meta["thread_source"] == "subagent":
                return {}
        with self.locked():
            state = self.load(key)
            turn = event.get("turn_id")
            if (not turn or state.get("observed_turn") != turn or (self.BASE / "PAUSED").exists()
                    or state.get("phase") in ("claimed", "received", "recovering", "recovered")):
                return {}
            state["pre_seen"] = True
            recognized = event.get("tool_name") in ("spawn_agent", "apply_patch")
            if recognized:
                state["pre_recognized"] = True
            deny = (recognized and state.get("phase") in ("requested", "ready")
                    and state.get("requested_turn") == turn)
            if deny:
                state["pre_denied"] = state.get("pre_denied", 0) + 1
            self.store(key, state)
        if deny:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": ("Handoff pending. Finish the handoff or record why it ended."
                    if self.EN else "交接待处理，请完成交接或记录结束原因。")}}
        return {}

    def hook(self, event):
        name = event.get("hook_event_name")
        if (not self.OPTIONS["enabled"] or name not in ("UserPromptSubmit", "PostToolUse", "Stop", "PreToolUse")
                or event.get("tool_target_is_remote") or not event.get("transcript_path")
                or (self.BASE / "PAUSED").exists()):
            return {}
        if name == "PreToolUse":
            return self.pre_tool(event)
        if event.get("agent_id") or event.get("agent_type"):
            return self.child_notice(event)
        if name == "PostToolUse":
            with self.open_rollout(Path(event["transcript_path"])) as (_, meta):
                if meta["thread_source"] == "subagent":
                    return self.child_notice(event)
        key = sid(event["session_id"])
        turn = event.get("turn_id")
        if not turn:
            return {}
        with self.locked():
            state = self.load(key)
            if (self.BASE / "PAUSED").exists() or state.get("phase") == "recovering":
                return {}
            if state.get("phase") in ("received", "recovered", "claimed"):
                # 只有明确的新用户提交能重新启用历史段，迟到的工具回执不能重开。
                if name != "UserPromptSubmit" or turn in (state.get("observed_turn"), state.get("requested_turn")):
                    return {}
                with self.open_rollout(Path(event["transcript_path"])) as (_, metadata):
                    if metadata["id"] != key or metadata["thread_source"] == "subagent":
                        return {}
                if state["phase"] == "claimed":
                    if state["delivery"] != "prepared":
                        return {"systemMessage": self.next_action(state)}
                    self.clear_prepared(state)
                    state.update(phase="review_required", pending_intent=True)
                else:
                    state = self.reopen(key, state)
            if state.get("phase") == "review_required":
                state.pop("phase")
                state["pending_intent"] = True
            if state.get("skipped_turn") == turn:
                # skip 自己也会产生工具回执；只有声明完成后又开始工作才重新请求。
                if state.get("skip_reason") == "completed" and name == "PostToolUse":
                    if not state.get("skip_ack"):
                        state["skip_ack"] = True
                        self.store(key, state)
                        return {}
                    state.pop("skipped_turn", None)
                    state.pop("phase", None)
                    state["pending_intent"] = True
                else:
                    return {}
            if not state and name == "UserPromptSubmit":
                state["first_turn"] = turn
            if state.get("observed_turn") != turn:
                state.update(observed_turn=turn, samples=[])
                if state.get("phase") in ("skipped", "unsafe_file"):
                    state.pop("phase", None)
            s = self.scan(event, key, state)
            self.select_limits(state)
            state["segment"] = self.segment_number(key, state)
            rounds = self.totals(state)[0]
            value = {}
            pending = state.get("phase") in ("requested", "ready")
            if pending and state.get("requested_turn") != turn:
                # 新用户轮次不得沿用旧指令、旧计数阈值或旧文档的创建权。
                state.pop("phase", None)
                state["pending_intent"] = True
                pending = False
            limit = self.rounds_limit(state)
            now = time.time()
            self.sample(state, now)
            prediction = state["prediction"] = self.forecast(state, now)
            reason = ("rounds" if rounds >= limit else "tokens" if s["tokens"] >= self.TOKENS else
                      "forecast" if name == "PostToolUse" and prediction["urgent"] else None)
            if state.get("pending_intent") and not pending:
                reason = "review"
            due = self.OPTIONS["auto_create"] and (pending or bool(reason))
            if not self.OPTIONS["auto_create"] and pending:
                state.pop("phase", None)
                state["pending_intent"] = True
            if name in ("UserPromptSubmit", "PostToolUse") and not due:
                # 仅向模型提供最新快照，不阻断回复，也不为展示额外发起模型调用。
                extra = self.notice(state, event, prediction)
                if reason and not self.OPTIONS["auto_create"]:
                    extra += ("\nLimit reached. Automatic creation is off. Report progress and ask before continuing."
                              if self.EN else "\n达到交接条件。自动创建已关闭，请报告进度，等待用户决定。")
                snapshot = [turn, rounds, s["tokens"], self.active_children(state), limit]
                if extra or name == "UserPromptSubmit" or state.get("last_footer") != snapshot:
                    state["last_footer"] = snapshot
                    value = {"hookSpecificOutput": {"hookEventName": name, "additionalContext": self.footer(state) + extra}}
            elif due:
                if not pending:
                    state.pop("pending_intent", None)
                    state.pop("visible_recap", None)
                    state.pop("stage_operation", None)
                    state.update(request_id=secrets.token_hex(12), recap_required=True, phase="requested", requested_turn=turn, prompted=False, blocked=False,
                                 storage="private-v1", history_mode=self.OPTIONS["history_mode"], trigger_reason=reason,
                                 trigger_limit=limit, reminders=0, ready_notified=False,
                                 dispatch_aborted=False, last_prompt_round=rounds,
                                 waiting_children=bool(self.active_children(state)))
                    try:
                        state["before"] = self.digest(self.document(key, state, create=True))
                    except (Refuse, OSError):
                        state.update(phase="unsafe_file", skipped_turn=turn)
                        self.store(key, state)
                        return {"systemMessage": "自动交接暂停，私有交接路径不安全或不可用"}
                if name in ("UserPromptSubmit", "PostToolUse") and not state["prompted"] and not state["blocked"]:
                    state["prompted"] = True
                    value = {"hookSpecificOutput": {"hookEventName": name, "additionalContext": self.request(state)}}
                elif name == "PostToolUse":
                    # 只有实际主线程事件才能补提醒。拒绝自动重放命令或重复申请创建权。
                    ready = state["phase"] == "ready"
                    drained = state.get("waiting_children") and not self.active_children(state)
                    elapsed = rounds - state.get("last_prompt_round", 0)
                    # 按真实新用量持续提醒，重复上报同一快照不会形成循环。
                    notify = ((ready and not state.get("ready_notified")) or drained
                              or elapsed >= self.OPTIONS["reminder_interval"]
                              or (state.get("dispatch_aborted") and state.get("reminders", 0) < 2))
                    if notify:
                        if ready:
                            state["ready_notified"] = True
                        else:
                            state["reminders"] = state.get("reminders", 0) + 1
                        state.update(last_prompt_round=rounds, dispatch_aborted=False,
                                     waiting_children=bool(self.active_children(state)))
                        value = {"hookSpecificOutput": {"hookEventName": name,
                                 "additionalContext": self.followup(state, ready)}}
                elif name == "Stop" and not event.get("stop_hook_active") and not state["blocked"]:
                    state["blocked"] = True
                    ready = state["phase"] == "ready"
                    reason = self.followup(state, ready) if ready or state.get("stage_operation") else self.request(state)
                    value = {"decision": "block", "reason": reason}
            state["last_event"] = name
            state["events"] = state.get("events", 0) + 1
            state["last_seen"] = int(time.time())
            if name == "PostToolUse":
                state["post_seen"] = True
            self.store(key, state)
            if self.CLEAN["enabled"]:
                self.daily_cleanup(key, now, value)
            return value
