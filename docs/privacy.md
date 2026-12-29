# Data and consent / 数据与授权

- User-level command hooks read local desktop session logs and the thread index. The helper stores usage metadata, hashed response and tool call IDs, paths, turn relationships, timing, counters and user-reviewed handoff settings. It does not need an API key. No telemetry or standalone network client is included.
- The assistant writes summaries to private per-thread files under `desktop-handoff/state/`. The receiving assistant reads the summary into its model context. The desktop app and its configured model provider handle that context and normal tool output. Creating a thread can incur model usage.
- Do not include transcripts, personal information, customer data, credentials, code or raw logs in summaries. Pattern checks are incomplete. Permissions are not disk encryption. Backups of user settings can contain confidential values.
- Installation changes user hooks and trust records. The execution scope covers local desktop projects using the same Codex home. The pre-tool guard, automated thread creation, project assignment, grouping, archiving, effort conversion and cleanup require explicitly selected options.
- Uninstall preserves private state in a backup. Inspect local paths yourself before removing them. Never attach a Codex home, backup, checkpoint, raw doctor transcript with paths or session database to a public issue.

交接摘要会进入接手模型的上下文。请核对桌面端当前模型服务商，涉及敏感项目时先暂停。安装备份可能含有私密配置。自动清理不碰原始聊天记录、项目文件和卸载留档。发现清理异常时先暂停，再检查本地记录。

In group mode, the local helper stores a short topic, generated title, section identifier and grouping outcome in its private state. Grouping requests chat metadata by exact pair and does not request turn contents. Repairing a recorded empty section also checks the local list of section IDs. The desktop client controls the visibility and synchronization of sidebar metadata. The install manifest records the selected local Codex executable path.


`diagnose`, `chain`, `dashboard` and group repair can reveal private thread and section identifiers. The HTML dashboard uses no network resources or scripts. Treat it as private. A reused source can retain earlier summary versions under its private `summaries` directory. Branch records and those versions are excluded from automatic pruning.

`show-verify` outputs a one-use workflow containing sensitive local identifiers and the original receipt marker. Run it only in the original source chat. Its desktop read checks the first item of the returned recipient turn against the exact command. It requests no tool outputs. It can read up to five pages of 16 items from the latest recipient turn to reach its beginning. It does not print or save the message body. Desktop tool results can still enter model context. Do not share the generated script, command output, project limits or report files publicly.

异常核验需要读取指定接手方的交接指令，可能进入模型上下文。面板、诊断、分组回执及核验脚本仅供本机使用。旧分支摘要可能长期保留，使用共享设备时请单独检查。

The first message includes the previous chat link and three separately authored recap lines. These are visible to anyone who can view that chat and may appear in previews. The local state retains pending lines during staging and a separate copy at dispatch. The history export shows only verified deliveries. Rejected, interrupted or older workflows can leave local records. Checks for likely identifiers, paths and secrets are incomplete. The full handoff is never used to fill missing recap lines.

In project mode the local app-server reads project and chat metadata, can create a project with the original directory as its root and can assign chats to it. The desktop controls project visibility, workspace access and synchronization. The helper keeps operation IDs, project receipts and pending member IDs locally. The read-only sidebar script requests recent and pinned chats plus the project list. It returns aggregate counts, view mode and the matching project label. Treat these outputs as private.

三行总结和上一段链接会随新会话首条消息发送，可能出现在聊天预览中。请单独脱敏，切勿复制五节正文。项目模式可能将原目录、项目名称和会话归属展示给使用同一桌面端的人。工具只向本机接口写入项目资料和归属，保留已有会话的工作目录。分区回执还可能包含分区名。暂停不会删除已保存的资料。

## Private history / 历史资料

The `history` export includes thread links, IDs, saved usage, local project status and separately written recap lines. It never opens the full handoff or checkpoints. The links can open chats in the desktop app. The report contains no scripts or external resources. Files you export are outside automatic cleanup. `read-previous` returns the full verified document to the original recipient and can expose it again to the model provider.

三行总结在发出前保存在本地状态，已登记发送的总结随状态保留。默认关闭清理。启用后，仅对符合归档条件的记录按设置清理，默认满 7 天删除文档，满 30 天精简状态并移除三行总结。历史分支、项目记录和无法核实的状态可能长期保留。暂停仍可导出历史和查看元数据，不能取回完整正文或补写确认。请在私有目录中生成报告，妥善处理旧导出、备份和卸载留档。

Tool call hashes now cover the observed log history instead of only its last 100 calls. The helper retains per-file hash sets, count floors and response coverage to detect replayed prefixes and preserve uncertain counts across replacement. These records contain no tool arguments, outputs or message bodies. Their retention follows the containing thread state.

工具调用只保存编号的哈希，用于日志重放去重。新版本不再只保留最近百个编号，因此长会话的私有状态文件可能增大。原始工具参数、执行结果和聊天正文不会为计数而复制到该文件。
