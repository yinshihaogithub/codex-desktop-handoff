# Configuration / 配置

Use a private copy of [the complete TOML](../examples/config.toml). Keep all sections. Unknown, missing, incorrectly typed and inconsistent options are rejected. Apply an edited file with `python3 -IS install.py upgrade --config local.toml --accept-hooks`. Changing the pre-tool guard this way also changes hook registration. The installed file is located under `$CODEX_HOME/desktop-handoff/config.toml`, separate from Codex's own configuration.

| Section | Keys | Meaning / 含义 |
|---|---|---|
| handoff | enabled, auto_create, auto_archive | 启用钩子、申请新会话、接手后归档。后两项分别选择 |
| handoff | max_rounds, parallel_max_rounds, max_context_tokens | 默认单独 78 次、存在活跃子代理 65 次、主线程上下文 180000。任意条件可触发 |
| handoff | persistent_effort | stop 保留原任务，ultra 明确允许转换 |
| handoff | reminder_interval | 未完成交接时每增加多少个响应再次提醒，默认 3 |
| handoff | pre_tool_guard | 实验性。只在已请求交接的同一轮拒绝明确识别的 spawn_agent 和 apply_patch。默认关闭 |
| agents | wait_seconds, wrap_wait_seconds | 等待提示默认 20 秒和 10 秒，不强制中断正在运行的调用 |
| checkpoint | enabled, thresholds | 保存提示及检查点写入开关。默认 40、55 次。列表按正整数升序排列 |
| forecast | enabled, window_seconds, reserve_seconds, per_agent_seconds | 最近 5 个变化样本，至少 3 个且跨度达到 5 秒。默认 120 秒窗口、12 秒基础预留，最多 6 个活跃代理各增加 4 秒 |
| display | language, show_progress | en 或 zh-CN 控制模型提示和进度文字。部分底层诊断为中文。关闭展示不关闭计数 |
| cleanup | enabled | 默认关闭。开启后每天首个有效主会话事件尝试清理 |
| cleanup | handoff_retention_days, state_retention_days | 已接手且确认归档满 7 天删除私有摘要和检查点，满 30 天精简状态。保留接力关系 |
| cleanup | checkpoint_versions, backup_versions, temporary_hours | 正常完成的历史检查点和可核验升级备份各留 3 份，临时文件留 24 小时 |

Automatic creation is required for archiving and the pre-tool guard. With creation off, a threshold produces a notice. The forecast can request an earlier handoff. Pausing inhibits automatic processing. Deleting old snapshots bypasses the trash. Original install backups, removed installations, dependencies and unverifiable files are protected. Active, interrupted, skipped and unresolved transfers are excluded from thread pruning.

按当前有效配置重新计算保留期限。归档回执与桌面只读索引必须一致，缺少证据时保留。清理预算为 2 秒，在操作之间检查。历史线程未处理完时记录次日续扫位置。只读 `cleanup-preview` 显示当前策略下的候选数量，关闭清理时不列候选。`cleanup-status` 返回最近一次记录，首次执行前为 null。
