"""只读诊断、双向接力链和离线用量面板。输出不含摘要、路径、交接码或原始消息。"""
from html import escape
import re
from state import UUID_TEXT, check, sid


class Diagnostics:
    def next_action(self, state):
        """对不可重放的创建操作给出对应的人工核验步骤。"""
        stage = state.get("delivery") or state.get("phase")
        if state.get("group_result", {}).get("status") in ("pending", "unconfirmed"):
            stage = "group"
        if state.get("project_pending") or state.get("project_operation") or state.get("project_source_pending"):
            stage = "project"
        actions = {
            "project": ("Inspect project-chain and show-sidebar. Do not replay writes.",
                        "请用 project-chain 预览并用 show-sidebar 核对桌面，禁止重放结果不明的写操作。"),
            "review_required": ("Review latest intent in the source and stage a fresh summary.",
                                "请在原会话核实最新任务，按新申请重新提交摘要。"),
            "prepared": ("Not dispatched. Use release in the source, then show-open if still needed.",
                         "尚未发出。在来源运行 release，确认任务仍需继续后再用 show-open。"),
            "unknown": ("Creation uncertain. Check the sidebar. Use show-verify only for the original recipient. Never recreate.",
                        "创建结果未知，先核对侧栏。只对原接手方使用 show-verify，禁止重建。"),
            "created": ("Chat created. Use show-verify for the recorded ID only. Never recreate.",
                        "新会话已创建，仅对已登记的编号使用 show-verify，禁止重建。"),
            "bound": ("Bound. Only the original recipient can finish receipt. Use recheck after a timeout.",
                      "已绑定。仅原接手会话可以完成接手，超时后使用 recheck。"),
            "group": ("Preview group-repair for the verified pair. Do not repeat receipt.",
                      "请用 group-repair 预览已确认的交接对，不要重新接手。"),
        }
        if stage in actions:
            return actions[stage][0 if self.EN else 1]

    def diagnose(self, key=None):
        """默认仅列需人工检查的记录，指定编号时显示该记录的状态。"""
        with self.locked():
            keys = [sid(key)] if key else sorted(p.stem for p in self.STATE.glob("*.json")
                                                 if re.fullmatch(UUID_TEXT, p.stem))
            rows = []
            for name in keys:
                state = self.load(name)
                action = self.next_action(state)
                if key or action:
                    rows.append(dict(thread=name, phase=state.get("phase", "watching" if state else "unseen"),
                                     delivery=state.get("delivery"), candidate=state.get("candidate_child"),
                                     expected=state.get("expected_child"), waiting=state.get("waiting_child"),
                                     group=state.get("group_result"), project=state.get("project_result"), action=action))
            return rows

    def chain(self, key):
        """向上找根，再沿双方确认的接力边遍历全部分支。遇到断链或循环终止。"""
        root = sid(key)
        seen = set()
        with self.locked():
            while True:
                check(root not in seen, "交接链存在循环")
                seen.add(root)
                parent = self.load(root).get("parent")
                if not parent:
                    break
                root = sid(parent)
            pending = [(root, None, 0)]
            seen.clear()
            rows = []
            while pending:
                name, parent, depth = pending.pop()
                check(name not in seen, "交接链存在循环")
                seen.add(name)
                state = self.load(name)
                check(state and state.get("parent") == parent, "交接关系不完整")
                self.select_limits(state)
                n, main, agents = self.totals(state)
                stats = state.get("stats")
                rows.append(dict(thread=name, parent=parent, depth=depth, part=self.segment_number(name, state),
                                 phase=state.get("delivery") or state.get("phase", "watching"),
                                 responses=n if stats or main is not None else None, main=main, agents=agents,
                                 context=(stats or {}).get("tokens") or None, limit=self.TOKENS,
                                 rounds_limit=self.rounds_limit(state), active=self.active_children(state) if stats else None,
                                 partial=bool(state.get("meter", {}).get("incomplete") or state.get("snapshot_stale")),
                                 seen=state.get("last_seen")))
                for edge in [state, *reversed(state.get("branches", []))]:
                    if edge.get("phase") == "received":
                        child = edge.get("child")
                        check(child and child == edge.get("expected_child"), "交接关系不完整")
                    elif edge.get("phase") == "recovered":
                        child = edge.get("recovered_by")
                    else:
                        continue
                    pending.append((sid(child), name, depth + 1))
            check(key in seen, "交接关系不完整")
            return rows

    def group_scan(self, key):
        """逐对查询实际归属，跳过未授权的归档与手工恢复关系。"""
        reports = []
        for row in self.chain(key):
            old, child = row["parent"], row["thread"]
            if old:
                with self.locked():
                    parent = self.load(old)
                    eligible = any(e.get("child") == child and e.get("history_mode") in ("keep", "group")
                                   and e.get("archive") == "disabled"
                                   for e in [parent, *parent.get("branches", [])])
                if eligible:
                    reports.append(dict(source=old, child=child,
                                        result=self.grouping(old, child, repair=True, preview=True)))
        return reports

    def tree(self, rows):
        """默认使用终端树形图，完整编号可直接用于诊断。"""
        return "\n".join("  " * row["depth"] + ("└─ " if row["depth"] else "") +
                         f"#{row['part']} {row['thread']}  {row['phase']}" for row in rows)

    def dashboard(self, rows):
        """生成自包含快照，可折叠编号。未知计数显示破折号，不计算为零。"""
        title, main, agents, context, part, usage, note = (
            ("Handoff usage", "Main", "Agents", "Context", "Part", "Responses",
             "Saved snapshots. * Partial. ~ Estimated. — Unavailable. Context is per part.") if self.EN else
            ("接力用量", "主会话", "子代理", "上下文", "段号", "响应次数",
             "以已保存的各段快照为准。* 表示记录不全，~ 表示估算，— 表示未知。上下文逐段展示。"))
        def number(value):
            return "—" if value is None else f"{value:,}"

        def meter(value, maximum):
            if value is None:
                return "—"
            return (f"{number(value)} / {number(maximum)}"
                    f'<meter min="0" max="{int(maximum)}" value="{min(value, maximum)}"></meter>')

        body = []
        for row in rows:
            flag = ("*" if row["partial"] else "") + ("~" if row["main"] is None and row["responses"] else "")
            body.append(f"""<tr><td style="padding-left:{min(row['depth'], 10)+1}em">
<details><summary>#{row['part']} · {escape(row['phase'])} {flag}</summary>
<code>{row['thread']}</code><br><code>↑ {row['parent'] or '—'}</code></details></td>
<td>{number(row['main'])}</td><td>{number(row['agents'])}</td>
<td>{meter(row['responses'], row['rounds_limit'])}</td><td>{meter(row['context'], row['limit'])}</td></tr>""")
        return f"""<!doctype html><html lang="{'en' if self.EN else 'zh-CN'}"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>
body{{background:#f2f5f4;color:#153f40;font:16px/1.6 system-ui;margin:5vw auto;width:min(94%,72rem)}}
h1{{font-size:2rem;margin:0}}p{{color:#456267}}div{{overflow:auto;border:1px solid #d8e3e2;border-radius:12px}}
table{{background:white;width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{padding:1em;text-align:left;border-bottom:1px solid #e2edec;white-space:nowrap}}
th{{background:#17484b;color:#fff}}summary{{cursor:pointer}}code{{font-size:.8rem}}
meter{{display:block;width:100%;height:1em;accent-color:#16807a}}tr:hover{{background:#effbf8}}
</style><h1>{title} · {len(rows)}</h1><p>{note}</p><div><table><thead><tr>
<th>{part}</th><th>{main}</th><th>{agents}</th><th>{usage}</th><th>{context}</th>
</tr></thead><tbody>{''.join(body)}</tbody></table></div></html>"""
