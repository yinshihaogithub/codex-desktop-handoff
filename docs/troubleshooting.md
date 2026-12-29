# Diagnosis and recovery / 诊断与恢复

Run `python3 -IS install.py doctor` in the checkout. Review the selected Codex version, hook trust, pause flag, pending counts and observed events. Counts aggregate registered threads. To inspect one thread locally use `python3 -IS "$helper" status THREAD_UUID` after setting `helper` as in the README. Do not publish the result.

| Observation | Action |
|---|---|
| Doctor fails before install | Check the desktop binary, Python 3.11+, user config and the hooks feature. Specify the desktop binary with --codex-bin |
| Trusted but no events | Start a new local desktop thread. Confirm the CLI path and Codex home match the desktop app |
| requested | The assistant still needs to submit a summary. Stop new work and follow the latest request |
| ready | Summary exists. Only before a creation attempt, use show-open within the source thread to retrieve the current code |
| claimed | Check the sidebar. A creation might already have succeeded. Never repeat it blindly |
| received | The recipient has read the summary. The archive outcome is separate |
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
