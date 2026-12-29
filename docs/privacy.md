# Data and consent / 数据与授权

- User-level command hooks read local desktop session logs and the thread index. The helper stores usage metadata, hashed response IDs, paths, turn relationships, timing, counters and user-reviewed handoff settings. It does not need an API key. No telemetry or standalone network client is included.
- The assistant writes summaries to private per-thread files under `desktop-handoff/state/`. The receiving assistant reads the summary into its model context. The desktop app and its configured model provider handle that context and normal tool output. Creating a thread can incur model usage.
- Do not include transcripts, personal information, customer data, credentials, code or raw logs in summaries. Pattern checks are incomplete. Permissions are not disk encryption. Backups of user settings can contain confidential values.
- Installation changes user hooks and trust records. The execution scope covers local desktop projects using the same Codex home. The pre-tool guard, automated thread creation, grouping, archiving, effort conversion and cleanup require explicitly selected options.
- Uninstall preserves private state in a backup. Inspect local paths yourself before removing them. Never attach a Codex home, backup, checkpoint, raw doctor transcript with paths or session database to a public issue.

交接摘要会进入接手模型的上下文。请核对桌面端当前模型服务商，涉及敏感项目时先暂停。安装备份可能含有私密配置。自动清理不碰原始聊天记录、项目文件和卸载留档。发现清理异常时先暂停，再检查本地记录。

In group mode, the local helper stores a short topic, generated title, section identifier and grouping outcome in its private state. Grouping requests chat metadata by exact pair and does not request turn contents. Repairing a recorded empty section also checks the local list of section IDs. The desktop client controls the visibility and synchronization of sidebar metadata. The install manifest records the selected local Codex executable path.


`diagnose`, `chain`, `dashboard` and group repair can reveal private thread and section identifiers. The HTML dashboard uses no network resources or scripts. Treat it as private. A reused source can retain earlier summary versions under its private `summaries` directory. Branch records and those versions are excluded from automatic pruning.

`show-verify` outputs a one-use workflow containing sensitive local identifiers and the original receipt marker. Run it only in the original source chat. Its desktop read checks the first item of the returned recipient turn against the exact command. It requests no tool outputs and does not print or save the message body. Desktop tool results can still enter model context. Do not share the generated script, command output, project limits or report files publicly.

异常核验需要读取指定接手方的交接指令，可能进入模型上下文。面板、诊断、分组回执及核验脚本仅供本机使用。旧分支摘要可能长期保留，使用共享设备时请单独检查。

The private grouping receipt includes the verified sidebar section name for display. The receiving assistant is asked to show a redacted recap in chat.
接手会话会收到先展示脱敏总结的提示，私有回执同时记录用于展示的分组名称。
