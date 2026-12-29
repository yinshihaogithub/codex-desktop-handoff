# Codex Desktop Handoff

[English](README.md) · [配置说明](docs/configuration.md) · [隐私边界](docs/privacy.md) · [故障排查](docs/troubleshooting.md)

在 Mac 上运行长任务时，这个工具会合并统计主会话和子代理的响应次数，跟踪上下文用量，提醒助手保存检查点。打开自动接力后，助手会在达到阈值时整理摘要，向桌面端申请新会话。新会话核实身份后接手，可按配置加入同一项目、记录会话分区、保留原位置或归档上一段。

**v0.5.1 公开测试版。** 非官方项目。需要 macOS、本地 Codex 桌面端和 Python 3.11 以上版本，无需安装 pip 包。触发交接仍需要模型执行指令，计数可能超过阈值。

## 新会话开头会看到什么

新申请把上一段的链接和三行脱敏总结放在首条消息开头。以下是示例。

> **上段总结**
> - **已完成**  加入项目归组和冲突检查。
> - **验证结果**  模拟接力通过，尚未核对桌面显示。
> - **下一步**  核对侧栏里各段所属的项目。

助手单独撰写这三行。五节交接文档留在私有目录，接手核验后才读取。旧申请没有三行总结时，接手方仍会收到先回顾进度的提示。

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
| [中文项目模式](examples/project.zh-CN.toml) | 开 | 归入同一本地项目 | 关 | 关 | 关 |
| [中文分区模式](examples/group.zh-CN.toml) | 开 | 只记录原生会话分区 | 关 | 关 | 关 |

建议先使用观察模式，将 `language` 改成 `"zh-CN"`。启用接力前，请确认允许工具在本机新建会话、向当前模型提供脱敏摘要，并执行所选的历史会话操作。遇到 persistent 时默认停止。只有你明确将 `persistent_effort` 改为 `"ultra"` 才执行转换。

**侧栏按项目排列时，请选 `history_mode = "project"`。** 这会授权工具在成功接手后沿用来源项目，或为尚未分配的会话用原工作目录和脱敏标题创建本地项目。只处理本次交接的两段，不归档，不改侧栏偏好。工具会分别核对本机项目编号和桌面项目列表。桌面实际显示仍需目视确认。

旧版 `group` 只操作会话分区。即使分区相同，未分配项目的会话也可能仍在“最近”里。升级保留原配置和暂停状态。历史会话不会自动迁移，可先[只读预览整条接力链](docs/troubleshooting.md)。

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
(umask 077 && set -C && python3 -IS "$helper" history THREAD_UUID > handoff-history.html)
```

想回看每次交接的内容，用 `history` 生成接力历史。每段可以打开对应会话，查看接手时收到的三行总结和本地项目回执。旧记录缺少总结会直接标明。`dashboard` 和 `chain` 只展示用量或关系。历史文件含私有信息，请另存到仓库外的新文件中。

接手已登记但没收到完整输出时，让原接手会话执行 `read-previous` 取回原文。摘要提交中断或项目归属待核实时，先看[恢复步骤](docs/troubleshooting.md)中的 `resume-stage` 和 `project-confirm`。三个命令都不会创建或移动会话。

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
