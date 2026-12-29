# Compatibility / 兼容范围

The preview targets local macOS Codex Desktop sessions. Python 3.11+ is required. POSIX locking and shell commands are used. Windows and remote workspaces are outside the tested scope. Linux can run the offline tests. Node.js 20+ is used for JS tests only.

The integration uses [Codex hooks](https://developers.openai.com/codex/hooks/), local desktop log metadata and an optional read-only index. The desktop tool names, JSONL records and SQLite schema are version-sensitive. Run doctor and the isolated smoke test after a desktop upgrade. The local index currently uses state_5.sqlite. Some builds may omit it. Missing or unverified archive evidence prevents pruning.

The optional PreToolUse guard follows the documented deny response. Recognition by hooks/list alone cannot prove runtime coverage. Only exact spawn_agent and apply_patch events on a pending main turn are eligible. Generic exec wrappers, waiting and handoff commands remain available. Never use this helper as a security boundary or as a guarantee of a fixed request count.

本地验证基线为 macOS、Python 3.14 和桌面端随附的 codex-cli 0.180.0-alpha.5.1。真实 app-server 用于隔离安装、升级和模拟模型下的原生分组演练。创建、接手与归档使用模拟桌面工具回归。新版尚未完成多机器、多客户端版本或长时间真实接力验证。

For upgrade preflight use the installer in the new checkout. An older generated creation script cannot start a new claim on 0.3. If the previous helper already issued a ticket, check `diagnose` before taking any further action. A legacy record without enough evidence cannot be recovered automatically. Back up the private profile before reverting to older code. Older versions cannot interpret new delivery states safely.
