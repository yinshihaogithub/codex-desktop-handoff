# Compatibility / 兼容范围

The preview targets local macOS Codex Desktop sessions. Python 3.11+ is required. POSIX locking and shell commands are used. Windows and remote workspaces are outside the tested scope. Linux can run the offline tests. Node.js 20+ is used for JS tests only.

The integration uses [Codex hooks](https://developers.openai.com/codex/hooks/), local desktop log metadata and an optional read-only index. The desktop tool names, JSONL records and SQLite schema are version-sensitive. Run doctor and the isolated smoke test after a desktop upgrade. The local index currently uses state_5.sqlite. Some builds may omit it. Missing or unverified archive evidence prevents pruning.

The optional PreToolUse guard follows the documented deny response. Recognition by hooks/list alone cannot prove runtime coverage. Only exact spawn_agent and apply_patch events on a pending main turn are eligible. Generic exec wrappers, waiting and handoff commands remain available. Never use this helper as a security boundary or as a guarantee of a fixed request count.

本地验证基线为 macOS、Python 3.14 和桌面端随附的 codex-cli 0.180.0-alpha.5.1。真实 app-server 用于隔离安装、升级和模拟模型下的原生分组演练。创建、接手与归档使用模拟桌面工具回归。新版尚未完成多机器、多客户端版本或长时间真实接力验证。

For upgrade preflight use the installer in the new checkout. Scripts using the old unversioned claim command cannot start a new claim on 0.3 and later. If the previous helper already issued a ticket, check `diagnose` before taking any further action. A legacy record without enough evidence cannot be recovered automatically. Back up the private profile before reverting to older code. Older versions cannot interpret new delivery states safely.

Project mode requires a local app-server supporting `project/list`, `project/read`, `project/create`, `thread/list` with project metadata and `thread/metadata/update`. The desktop check needs `list_threads` and `list_projects`. It uses the latest 50 entries plus pinned chats. An absent ID or an unavailable list cannot establish visible membership.

隔离环境用本机 app-server 和回环模拟模型验证七个不同目录的测试会话归入同一项目，重启服务后复核目录和归属。另一次演练模拟七段连续接力，使用真实本机项目接口和模拟桌面创建结果。离线测试检查首条消息和桌面工具调用。实际侧栏渲染、项目同步时机及其他客户端版本仍需单独核实。

In 0.5, the desktop scripts can query the recent list up to three times, waiting 250 ms and then 750 ms. Local commands that return a process ID use up to three 5-second output collections on that process. No timeout authorizes replay. Late verification follows at most four item cursors after the initial page, with the same thread and turn IDs. Missing or conflicting evidence stops the bind.

升级演练覆盖 v0.1、v0.2、v0.3.1、v0.4.0 和 v0.5.0，检查暂停、设置、信任记录和私有状态。七段连续接力使用隔离的本机服务、回环模拟模型、合成的桌面来源和用量事件。该演练没有操作真实聊天或验证桌面侧栏渲染。
