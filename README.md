# Codex Desktop Handoff

[简体中文](README.zh-CN.md) · [Configuration](docs/configuration.md) · [Privacy](docs/privacy.md) · [Troubleshooting](docs/troubleshooting.md)

A local macOS helper for long Codex Desktop tasks. It counts distinct responses across the main thread and its agents, tracks recent context usage and asks the assistant to save short checkpoints. With explicit opt-in it can request a fresh conversation, resume from a summary and assign related chats to one local project, manage a section or archive the previous chat after verification.

**0.5.1 preview · Unofficial · macOS · Python 3.11+ · No pip packages.** Desktop tools, log fields and the local index can change. Model cooperation is required. A threshold is a request to hand off, never a hard quota guarantee.

New transfers start with a link to the previous chat and three short lines covering completed work, actual checks and the next step. The assistant writes these separately. The full five-section handoff stays in private storage until the recipient verifies it. Older requests retain the instruction to recap after receipt.

## Try it without changing Codex

From the extracted repository, run the following with a stable Python executable. The demo uses temporary files and simulated events. It never creates a real conversation.

```sh
python3 -IS install.py check-config --config examples/config.toml
python3 -IS scripts/demo.py
```

The demo shows a normal progress event, a checkpoint and a threshold crossing. To test the full handoff with simulated desktop tools, install Node.js 20+ and run `node tests/test_flow.mjs`.

## Choose how to keep history

With `auto_create = true`, select one `handoff.history_mode` in a private preset. Choose `language = "en"` for English prompts.

| Mode | Effect |
|---|---|
| [project](examples/project.zh-CN.toml) | For sidebars grouped by project. Reuse the source project or authorize creation of a local project at the original root and assignment of the verified pair. |
| [group](examples/group.zh-CN.toml) | Manage a native thread section. Unassigned chats may still appear in Recent. |
| keep | Leave both chats in place. |
| archive | Request archiving only the immediate source after verification. |

The helper checks local membership and desktop project listings separately. It leaves sidebar preferences unchanged. Check the actual view in the desktop app. Upgrades preserve existing modes and pause state. See [history preview and verification](docs/troubleshooting.md) before moving earlier chats.

## Install on a Mac

1. Open the local desktop app once and ensure its user configuration exists and hooks are enabled. Choose one Python executable for the lifetime of the installation.
2. Read [what runs and what leaves your machine](docs/privacy.md). Inspect the installer and scripts, then copy a preset to a private location outside the repository.
3. Review the options and decide whether to trust the local commands. Installation registers user-level hooks for all local desktop projects and writes their trust entries. The default preset only reports progress and requests checkpoints. Creation, archiving, retention cleanup, effort conversion and pre-tool blocking are off.

```sh
python3 -IS install.py doctor
cp -n examples/config.toml ./local.toml
# Edit local.toml before proceeding.
python3 -IS install.py check-config --config local.toml
python3 -IS install.py install --config local.toml --accept-hooks
python3 -IS install.py verify
```

Start a fresh desktop thread. Run `python3 -IS install.py doctor` after a tool call. Check the observed event counters. Trust alone does not establish event delivery. If discovery selects the wrong executable, pass `--codex-bin /absolute/path/to/codex` to the installer commands. Use the desktop app's own binary. Node.js is only required for the JS tests.

## Control and upgrade

```sh
helper="${CODEX_HOME:-$HOME/.codex}/desktop-handoff/handoff.py"
python3 -IS "$helper" status
python3 -IS "$helper" pause
python3 -IS "$helper" resume
python3 -IS "$helper" cleanup-preview
python3 -IS "$helper" cleanup-status
python3 -IS "$helper" diagnose
python3 -IS install.py preflight
python3 -IS install.py upgrade --accept-hooks
python3 -IS install.py upgrade --config local.toml --accept-hooks
python3 -IS install.py uninstall
```

Run upgrade from a reviewed new checkout. It keeps selected options unless a replacement is supplied. Migration from a legacy build without a handoff config requires an explicit preset. Finish ongoing transfers first. The installer protects existing settings and retains the removed installation in a private backup. Read the [compatibility notes](docs/compatibility.md) before upgrading.

## Inspect a transfer

Use the full thread ID from a private local session. The tree follows both ordinary handoffs and verified recoveries. A new user turn in an earlier chat can start another branch. The dashboard is an offline HTML snapshot with expandable IDs. Keep it outside your repository.

```sh
python3 -IS "$helper" chain THREAD_UUID
python3 -IS "$helper" chain THREAD_UUID --json
(umask 077 && python3 -IS "$helper" dashboard THREAD_UUID > handoff-usage.html)
(umask 077 && set -C && python3 -IS "$helper" history THREAD_UUID > handoff-history.html)
```

The optional `history` export adds chat links, the three saved recap lines and local project receipts. `dashboard` and `chain` omit those lines. The history file contains private data. Save it in a new file outside the checkout.

If a receipt succeeded but its output was lost, the original recipient can run `read-previous` to fetch the verified document. For an interrupted summary write or uncertain project assignment, follow the [recovery steps](docs/troubleshooting.md) for `resume-stage` or `project-confirm`. These commands never create a chat or move a member.

If creation stops, run `diagnose` first. Only an unsent attempt can be released. An unknown result must be verified against the existing recipient. Never reissue the create request. See [recovery and grouping repair](docs/troubleshooting.md) for the exact steps.

Read-only upgrade preflight checks the selected settings and state formats, including [per-project limits](docs/configuration.md) and the binding wait. Pass the same `--config` to preflight and upgrade when replacing settings.

## Learn more

- [How handoff works](docs/architecture.md)
- [Options and retention](docs/configuration.md)
- [Troubleshooting and recovery](docs/troubleshooting.md)
- [Contributing and tests](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md)

MIT license. This community project is not affiliated with or endorsed by OpenAI.
