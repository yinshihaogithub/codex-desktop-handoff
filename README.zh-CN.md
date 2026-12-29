# Codex Desktop Handoff

[English](README.md) · [配置说明](docs/configuration.md) · [隐私边界](docs/privacy.md) · [故障排查](docs/troubleshooting.md)

在 Mac 上运行长任务时，这个工具会合并统计主会话和子代理的响应次数，跟踪上下文用量，提醒助手保存检查点。打开自动接力后，助手会在达到阈值时整理摘要，向桌面端申请新会话。新会话核实身份后接手，根据配置将新旧会话放进同一分组、保留原位置或归档上一段。

**v0.3.0 公开测试版。** 非官方项目。需要 macOS、本地 Codex 桌面端和 Python 3.11 以上版本，无需安装 pip 包。触发交接仍需要模型执行指令，计数可能超过阈值。

## 先试用，不修改 Codex

解压后进入包含 install.py 的目录。演示使用临时目录和模拟日志，不读取个人聊天，不需要 API Key。

```sh
python3 -IS install.py check-config --config examples/config.toml
python3 -IS scripts/demo.py
```

## 选择自动化范围

| 配置 | 自动创建 | 历史会话 | 自动清理 | 思考强度转换 | 工具前拦截 |
|---|---|---|---|---|---|
| `examples/config.toml` 英文观察模式 | 关 | 保留 | 关 | 关 | 关 |
| `examples/auto.zh-CN.toml` 中文归档模式 | 开 | 归档 | 关 | 关 | 关 |
| [中文分组模式](examples/group.zh-CN.toml) | 开 | 同组保留 | 关 | 关 | 关 |

建议先使用观察模式，将 `language` 改成 `"zh-CN"`。启用接力前，请确认允许工具在本机新建会话、向当前模型提供脱敏摘要，并执行所选的历史会话操作。遇到 persistent 时默认停止。只有你明确将 `persistent_effort` 改为 `"ultra"` 才执行转换。

要在侧栏回看每一段，复制 `examples/group.zh-CN.toml` 作为本地配置。首次成功接手时，新会话沿用来源所在的原生分组。来源尚未分组时，工具用脱敏短标题建组。分组不会改变各段的工作目录、项目归属或访问权限。工具保留用户手动修改的标题。分组失败会提示，也会保留新旧会话。

## 安装

先启动一次桌面端，确认用户配置存在且已启用钩子。请始终使用同一个稳定的 Python 路径。以下命令在仓库根目录执行。

```sh
python3 -IS install.py doctor
cp -n examples/config.toml local.toml
# 按需编辑 local.toml，再检查配置
python3 -IS install.py check-config --config local.toml
python3 -IS install.py install --config local.toml --accept-hooks
python3 -IS install.py verify
```

安装器会备份原始配置，写入当前用户的 hooks.json 和 config.toml。安装前请先检查程序。只有同意信任这些本地命令时才传入 `--accept-hooks`。如自动查找的程序不正确，可指定 `--codex-bin` 和桌面端自带的 Codex 可执行文件路径。

新开一个桌面会话，运行一次工具后重新执行 `doctor`。检查 `observed.post_seen` 是否有记录。信任检查通过仍需实际触发验证。

## 日常使用

```sh
helper="${CODEX_HOME:-$HOME/.codex}/desktop-handoff/handoff.py"
python3 -IS "$helper" status
python3 -IS "$helper" pause
python3 -IS "$helper" resume
python3 -IS "$helper" cleanup-preview
python3 -IS "$helper" cleanup-status
python3 -IS "$helper" monitor
python3 -IS "$helper" diagnose
```

## 查交接链和用量

将 THREAD_UUID 换成任意一段的完整编号。工具会回溯到第一段，再展示所有已核实的后续分支。回到旧会话发送新消息时，用量保护会重新启用。面板是离线 HTML 快照，点击段号可以展开编号。请在仓库外的私有目录中生成并保存。

```sh
python3 -IS "$helper" chain THREAD_UUID
python3 -IS "$helper" chain THREAD_UUID --json
(umask 077 && python3 -IS "$helper" dashboard THREAD_UUID > handoff-usage.html)
```

交接中断先看 `diagnose`。只有能证明尚未发出的申请才可释放。结果不明时先核实已有接手方，禁止重复创建。分组失败可先预览缺失步骤，详见[诊断和修复](docs/troubleshooting.md)。[配置说明](docs/configuration.md)介绍了按项目设置阈值和调整默认 30 秒绑定等待的方法。

## 升级、改配置与卸载

请先完成正在交接或恢复的任务，再进入新版本目录。没有独立配置的旧版首次迁移须明确指定配置文件。先运行只读预检，替换配置时给预检和升级传入同一个 --config 文件。升级保留已有会话状态。卸载按归属移除自己的命令和信任项，保留后续用户配置及私有备份。遇到冲突会中止，请勿用旧配置整份覆盖。

```sh
python3 -IS install.py preflight
python3 -IS install.py upgrade --accept-hooks
python3 -IS install.py upgrade --config local.toml --accept-hooks
python3 -IS install.py uninstall
```

[接力流程](docs/architecture.md) · [配置和清理](docs/configuration.md) · [恢复与诊断](docs/troubleshooting.md) · [兼容范围](docs/compatibility.md) · [参与贡献](CONTRIBUTING.md)

使用 MIT 许可证。本项目由社区维护，与 OpenAI 无隶属关系。
