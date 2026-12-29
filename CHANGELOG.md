# Changelog

## 0.5.1 — Preview

- Count complete numbered response batches independently of the number of parallel tool calls. Mark explicit missing response IDs as estimated.
- Preserve observed tool call evidence when logs are replaced or truncated. Deduplicate hashed call IDs beyond the previous 100-item window and across copied segments of the same thread.
- Preserve ordinary titles such as task-runner. Keep existing checks for paths and likely credentials.
- Rebuild old counting cursors from verified logs while retaining transfer state and pause settings. Extend offline regressions for complete, delayed, duplicated, missing and replayed records.

## 0.5.0 — Preview

- Add a private offline `history` view with chat links, saved recap lines and project receipt status. Older transfers without recap lines stay blank.
- Recover an interrupted local summary commit with `resume-stage`. Allow only the verified recipient to retrieve the original document with `read-previous`, including after a branch.
- Check recent activity at claim and dispatch. Protect against missing or partial agent logs, interrupted turns and settings changes. Handle delayed response IDs, mixed estimates and long tool IDs.
- Add `project-confirm` for manually verified assignments. Preserve uncertain requests, guard upgrade and uninstall, and keep slow project queries outside the shared state lock.
- Bound desktop list refreshes and same-process output collection. Check the original item across pages in the same turn during late verification. Reject conflicting project evidence.
- Identify invalid recap fields without echoing private text. Accept ordinary hyphenated terms such as task-runner.

## 0.4.0 — Preview

- Put a separately written, validated three-line recap and a previous-chat link at the top of new handoff messages. Keep older requests compatible.
- Add opt-in local project assignment, a historical chain preview and a read-only desktop project check. Preserve existing section settings and pause state on upgrade.
- Check desktop list membership before binding project chats and during late verification. Reject missing evidence, conflicting roots, manual moves and uncertain writes.

## 0.3.1 — Preview

- Ask the recipient to show a short recap with the previous chat link, verified progress, pending work and the next step. Report the verified sidebar group name when available.

## 0.3.0 — Preview

- Split creation into unsent, unknown, created and bound steps. Added original-recipient verification and a configurable binding wait.
- Added read-only upgrade preflight, versioned state and configuration, fresh review for stale requests and exact project limits.
- Recorded group actions individually. Added pair-scoped previews and repair, verified historical backfill and manual edit protection.
- Added branch-aware history, a terminal tree and an offline HTML usage report. Improved title handling and Chinese and English errors.
- Split runtime responsibilities into modules and expanded interruption, migration, privacy and desktop simulation coverage.

## 0.2.0 — Preview

- Added native sidebar sections for verified handoffs and short, redacted titles for new parts.
- Added archive, group and keep modes. Existing boolean archive settings retain their original behavior.
- Added grouping receipts and conflict checks to protect manual moves and title edits.

## 0.1.0 — Preview

- Added reviewable English and Chinese presets, explicit opt-in for automated actions and validated settings.
- Added ongoing reminders, request-bound creation, cross-turn review, reasoned skips and a narrow optional PreToolUse guard.
- Added installation diagnostics, repeatable upgrades, state preservation and incremental hook removal.
- Included offline usage, recovery, concurrency, cleanup and desktop-tool simulations. Added a separate macOS app-server smoke test.
- Documented privacy, platform limits and recovery. No background service or automatic retries of uncertain creation.
