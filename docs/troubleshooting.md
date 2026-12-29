# Diagnosis and recovery / 诊断与恢复

Run `python3 -IS install.py doctor` in the checkout. Review the selected Codex version, hook trust, pause flag, pending counts and observed events. Counts aggregate registered threads. To inspect one thread locally use `python3 -IS "$helper" status THREAD_UUID` after setting `helper` as in the README. Do not publish the result.

| Observation | Action |
|---|---|
| Doctor fails before install | Check the desktop binary, Python 3.11+, user config and the hooks feature. Specify the desktop binary with --codex-bin |
| Trusted but no events | Start a new local desktop thread. Confirm the CLI path and Codex home match the desktop app |
| requested | The assistant still needs to submit a summary. Stop new work and follow the latest request |
| ready | Summary exists. Only before a creation attempt, use show-open within the source thread to retrieve the current code |
| claimed | Inspect delivery with diagnose. Follow the table below |
| review_required | Return to the original thread, check the current task and stage a new summary only if needed |
| received | Receipt is recorded. Use read-previous if the output was lost. Check project or archive status separately |
| pre_seen with no pre_recognized | The observed event names do not prove that the guard can recognize specific actions |
| Cleanup reports errors | Check permissions, backup manifests and archive evidence. Do not force deletion |

`monitor` and `watch` inspect state without creating threads. Only a matching terminal error with a valid summary or checkpoint for that turn permits recovery. An interruption or a ten-minute stall allows preview only. Use the original working directory and confirm no other thread has taken over.

```sh
helper="${CODEX_HOME:-$HOME/.codex}/desktop-handoff/handoff.py"
python3 -IS "$helper" monitor
python3 -IS "$helper" monitor THREAD_UUID
python3 -IS "$helper" preview THREAD_UUID
```

若 `can_recover` 为 true，确认旧任务已失败、没有接手者后，在原工作目录新建本地桌面主会话。第一条消息要求新助手通过工具执行下列命令，把占位符换成完整源编号。终端没有接手方身份。恢复不会自动归档，结果不明的操作不要重放。

```sh
python3 -IS "${CODEX_HOME:-$HOME/.codex}/desktop-handoff/handoff.py" recover THREAD_UUID
```

If an installation or uninstall detects modified trust entries, do not restore an entire old config. Pause, inspect only the managed command groups, compare your own edits and preserve unrelated settings. A changed Python path requires the original interpreter for the migration.


## Local summary interrupted / 摘要写入中断

If `status` shows `stage_pending`, inspect the original request in the source. When the same document reached disk, use the original request ID from its stage instruction. The command checks the turn and digest and returns the creation script without running it. A new turn invalidates the old request. If the document never reached disk, only the exact original stage input can finish that request. Stop on a mismatch.

```sh
python3 -IS "$helper" resume-stage REQUEST_ID
```

若显示日志不全，先等待子代理结束、日志恢复或最后一行完整写入，再检查 `status` 和 `monitor`。领取与发出之前都会复核。缺少活动证据时禁止接管。助手命令返回进程编号时只收取原进程的输出，超时后先查状态。

## Creation interrupted / 创建中断

Run `python3 -IS "$helper" diagnose` to list unresolved creation, review and grouping records. Supply a thread ID to inspect one. `status THREAD_UUID` includes the schema, phase, delivery step and next action. The following commands requiring source or recipient identity must be run by that chat's assistant. A terminal has no chat identity. Replace the placeholders with the exact verified IDs.

| delivery | What can be done | 操作边界 |
|---|---|---|
| prepared | In the source run `release`, then `show-open` only if the task is still current. A fresh user turn invalidates the unsent attempt. | 尚未发送。旧脚本失效，需核对新任务 |
| unknown | Check the desktop for the original child. Do not create another chat. | 没有可靠接手证据时停下，不能按超时推断失败 |
| created | Use the recorded candidate ID only. Check the model and effort. | 已创建，禁止改绑另一编号 |
| bound | Wait for the registered recipient to finish. After a timeout use `recheck` there. | 仅允许已登记等待的原接手方复核 |

For an unknown or created result, the original recipient must have supplied the correct ticket and registered its wait. In the **source** run the following. Review the generated JS privately and run it directly once in the desktop functions tool. It reads the two local threads, verifies the recipient's exact handoff instruction, model, effort and project association, and binds only the matching waiting ID. If the original instruction is unavailable or the check fails, stop. Late verification grants no archive permission.

```sh
python3 -IS "$helper" show-verify CHILD_UUID
```

After the binding is confirmed, the **original waiting recipient** can read the summary once with the next command. A completed receipt cannot be replayed. If a command returns a running process ID, collect that process's output before diagnosing a failure.

```sh
python3 -IS "$helper" recheck SOURCE_UUID
```

先核对侧栏和 `diagnose`。原接手方必须已经用正确的交接码登记等待。在来源会话执行 `show-verify`，只在该会话内核对并执行输出的脚本一次。确认绑定后回到原接手会话运行 `recheck`。找不到最初指令、编号不符、模型或强度不符时停止。不要另开会话、重复运行创建脚本或手改状态。

If `delivery` is still `bound` after an interrupted receipt, the registered recipient can finish with `recheck`. If the source already shows `received`, run the following **only in the verified recipient**. This reads the original document, including a verified historical version if the source was reused. It refuses a paused installation, changed content or an expired document.

```sh
python3 -IS "$helper" read-previous
```

接手已登记但输出丢失时，只在原接手方用 `read-previous` 取回正文。它不会重放接手、归档或移动。当前仅需查看上段总结时，按 README 中的 `history` 命令导出。

## Project view / 侧栏仍在“最近”

A confirmed thread section can coexist with an empty project field. Check the current desktop view first. The following commands only generate a read-only desktop check or preview an assignment. Replace the ID and short redacted topic. Run the generated JavaScript in the desktop functions tool after review. Keep the output private.

```sh
python3 -IS "$helper" show-sidebar THREAD_UUID
python3 -IS "$helper" project-chain THREAD_UUID '示例项目'
```

| Desktop check | Meaning / 含义 |
|---|---|
| `project_listed` | All checked chats match a listed project in project view. 仍需目视核对，脚本不会检查像素或展开侧栏 |
| `unassigned` | 至少一段尚未加入项目 |
| `project_mismatch` | 归属不一致或项目列表中没有该项目 |
| `different_view` | 归属相同，桌面未按项目展示。工具不会更改偏好 |
| `not_in_recent` | 最近最多 50 条和置顶列表未覆盖整条链。可能已归档或超出范围 |
| `unknown` | 桌面端缺少可核实的项目字段 |

Read `create_project`, the target project ID or new project name, `members` and `unassigned` in the local preview. Only use the next command if the preview is correct and you explicitly intend to create the indicated project or assign the listed chats. It requires project mode, automatic creation and an unpaused installation.

```sh
python3 -IS "$helper" project-chain THREAD_UUID '示例项目' --apply
```

历史补齐仅处理双方关系完整、原目录一致且当前未归档的单条接力链。存在分支、手工恢复、已归档会话、项目冲突或手动移出时会停止。它不会恢复归档。来源无项目但原目录已经注册时，先在桌面端核对来源应属的项目。项目回执 `assigned` 只说明本机服务读回一致。再运行 `show-sidebar`，核对桌面项目列表和实际显示。

If a write is interrupted, inspect `diagnose`, `status` and the preview. A missing creation result or unverified move is never automatically resent. An older operation may have created an empty project or assigned some members. Keep that evidence. Do not repeat receipt, create another project or edit the state file.

### Confirm an existing project / 确认现有项目

If a pending project write has an unknown outcome, preview the original members. Use the original source thread ID. Resolve membership manually in the desktop app first. Run the preview again and check that `unassigned` is empty. Use only the exact local `target_project_id` shown in that preview. The desktop project ID may use a different format.

```sh
python3 -IS "$helper" project-confirm SOURCE_UUID
# Only after checking every member and the original root
python3 -IS "$helper" project-confirm SOURCE_UUID PROJECT_UUID
```

不传项目编号时只读预览，暂停期间也能使用。传入编号后会再次核对原工作目录、接力关系和全部未归档成员，只写本地回执并保留原操作记录。需要已启用且未暂停的项目模式。若来源后来分支，只按当时的操作范围确认。项目冲突、目录变化或成员无法核实时停止。该命令不会创建、移动、恢复归档或删除空项目。

## Missing recap / 看不到总结

New requests require all three recap fields and the blank line before the first heading. If validation fails before staging, correct only those lines. Check whether the installed helper and original request predate 0.4. Existing messages are never rewritten. A collapsed first message may need to be expanded in the desktop UI.

## Grouping / 修复分组

Use group mode. `group-scan` reads eligible pairs in the verified chain. Preview a specific pair first. Apply only when the missing steps match your intended sidebar layout. No repair command creates or deletes sections, archives a thread, or moves an existing member out of a different section.

```sh
python3 -IS "$helper" group-scan THREAD_UUID
python3 -IS "$helper" group-repair SOURCE_UUID CHILD_UUID
python3 -IS "$helper" group-repair SOURCE_UUID CHILD_UUID --apply
```

Read `step`, `inflight`, `error`, `section_created`, `source_moved`, `child_moved`, `membership_verified` and `title_updated` together. A title may stay unchanged because it was manually edited. A move that was sent but cannot be verified is never repeated. If creation may have succeeded without a recorded section ID, inspect the sidebar manually. Names alone do not identify a section.

修复只处理双向确认的前后两段。历史 `keep` 段可以沿用来源现有分组，也可依据后继段已记录且仍属实的分组向前补齐。没有可靠分组编号时，先人工核对侧栏。移组结果不明、手动移出、已归档、成员冲突时不会强行覆盖。分组扫描只读，只有 `--apply` 会写入。每次只修一对，完成后重新扫描。

## Usage estimates / 计数偏高或回退

Check `count_source`, the estimate marker and the saved phase. Complete response-ID batches should count each response once regardless of parallel tool count. If an earlier snapshot had no IDs, the helper retains an estimate until enough identifiers cover the old evidence. Unknown message boundaries cannot establish an exact count. Existing `requested` or `ready` transfers still require review of the latest task before proceeding.

v0.5.1 修复了完整并行批次被多算、日志替换后工具估算回退，以及跨分段前缀重放重复计数。旧版错误缓存会从可核实日志重建。不要手改交接状态消除提示。若日志缺失或无法关联响应编号，保留估算并先检查原始记录是否完整。
