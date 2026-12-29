# Data and consent / 数据与授权

- User-level command hooks read local desktop session logs and the thread index. The helper stores usage metadata, hashed response IDs, paths, turn relationships, timing, counters and user-reviewed handoff settings. It does not need an API key. No telemetry or standalone network client is included.
- The assistant writes summaries to private per-thread files under `desktop-handoff/state/`. The receiving assistant reads the summary into its model context. The desktop app and its configured model provider handle that context and normal tool output. Creating a thread can incur model usage.
- Do not include transcripts, personal information, customer data, credentials, code or raw logs in summaries. Pattern checks are incomplete. Permissions are not disk encryption. Backups of user settings can contain confidential values.
- Installation changes user hooks and trust records. The execution scope covers local desktop projects using the same Codex home. The pre-tool guard, automated thread creation, grouping, archiving, effort conversion and cleanup require explicitly selected options.
- Uninstall preserves private state in a backup. Inspect local paths yourself before removing them. Never attach a Codex home, backup, checkpoint, raw doctor transcript with paths or session database to a public issue.

交接摘要会进入接手模型的上下文。请核对桌面端当前模型服务商，涉及敏感项目时先暂停。安装备份可能含有私密配置。自动清理不碰原始聊天记录、项目文件和卸载留档。发现清理异常时先暂停，再检查本地记录。

In group mode, the local helper stores a short topic, generated title, section identifier and grouping outcome in its private state. It requests only the two chat records by ID and does not request turn contents. The desktop client controls the visibility and synchronization of sidebar metadata. The install manifest records the selected local Codex executable path.
