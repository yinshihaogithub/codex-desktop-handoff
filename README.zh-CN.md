# Codex Desktop Handoff

[English](README.md) · [配置说明](docs/configuration.md) · [隐私边界](docs/privacy.md) · [故障排查](docs/troubleshooting.md)

在 Mac 上运行长任务时，这个工具会合并统计主会话和子代理的响应次数，跟踪上下文用量，提醒助手保存检查点。打开自动接力后，助手会在达到阈值时整理摘要，向桌面端申请新会话。新会话核实身份后接手，按你的选择归档上一段。

**v0.1.0 公开测试版。** 非官方项目。需要 macOS、本地 Codex 桌面端和 Python 3.11 以上版本，无需安装 pip 包。触发交接仍需要模型执行指令，计数可能超过阈值。

## 先试用，不修改 Codex

解压后进入包含 install.py 的目录。演示使用临时目录和模拟日志，不读取个人聊天，不需要 API Key。

```sh
python3 -IS install.py check-config --config examples/config.toml
python3 -IS scripts/demo.py
```

## 选择自动化范围

| 配置 | 自动创建 | 自动归档 | 自动清理 | 思考强度转换 | 工具前拦截 |
|---|---|---|---|---|---|
| `examples/config.toml` 英文观察模式 | 关 | 关 | 关 | 关 | 关 |
| `examples/auto.zh-CN.toml` 中文接力模式 | 开 | 开 | 关 | 关 | 关 |

建议先使用观察模式，将 `language` 改成 `"zh-CN"`。使用接力模式前，请确认允许工具在本机新建会话、发送脱敏摘要给当前模型并归档直接来源。遇到 persistent 时默认停止。只有你明确将 `persistent_effort` 改为 `"ultra"` 才执行转换。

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
```

## 升级、改配置与卸载

请先完成正在交接或恢复的任务，再进入新版本目录。旧版首次迁移须明确指定配置文件。升级保留已有会话状态。卸载按归属移除自己的命令和信任项，保留后续用户配置及私有备份。遇到冲突会中止，请勿用旧配置整份覆盖。

```sh
python3 -IS install.py upgrade --accept-hooks
python3 -IS install.py upgrade --config local.toml --accept-hooks
python3 -IS install.py uninstall
```

[接力流程](docs/architecture.md) · [配置和清理](docs/configuration.md) · [恢复与诊断](docs/troubleshooting.md) · [兼容范围](docs/compatibility.md) · [参与贡献](CONTRIBUTING.md)

使用 MIT 许可证。本项目由社区维护，与 OpenAI 无隶属关系。
