# Handoff lifecycle / 交接流程

```mermaid
flowchart LR
  A[Desktop hook] --> B[Usage and forecast]
  B --> C[Checkpoint hint]
  B --> D[requested]
  D -->|stage| S[Local document intent]
  S -->|verify digest| E[ready]
  E -->|claim-v3| F[claimed / prepared]
  F -->|release before dispatch| E
  F -->|persist before desktop call| U[unknown]
  U -->|desktop returned an ID| V[created]
  V -->|verify and bind| G[bound]
  U -->|verify original waiting recipient| G
  G -->|receive| H[received]
  H -->|archive| I[Archive verification]
  H -->|group| K[Verify section membership]
  H -->|project| P[Verify local project membership]
  P --> Q[Read desktop project list and view mode]
  H -->|keep| L[Leave both chats in place]
  D -->|skip with reason| J[skipped]
```

Each user submission, local tool completion or normal stop provides an opportunity to inspect the current desktop log. Parent and descendant response IDs are deduplicated. The latest main-thread usage drives the context check. Missing response IDs produce an estimate. A fast parallel batch can cross a threshold between events.

A checkpoint is written only after the assistant submits five nonempty sections. The hook does not manufacture summaries from chat history. A checkpoint is limited to 8 KiB and a formal handoff to 32 KiB. The source and recipient share a file lock. The creation request is bound to a thread, a request ID, the selected local project and model. The recipient verifies the one-time code and its own ID before loading the summary. The agent must not repeat an uncertain creation.

主会话触发时重新核对最新用户意图。若跨用户轮次仍有交接需求，旧申请失效，需要按新请求编号重新整理并提交摘要。每隔指定数量的新响应补提醒，重复快照不触发循环。Stop 每轮最多阻止结束一次。当前有子代理时，先等其完成，再领取创建权。

`skip` 必须带原因。可选 `completed`、`paused`、`cancelled`、`waiting`、`denied`。完成后先忽略 skip 自身的工具回执，如果同轮继续调用工具，再次请求交接。暂停、等待和权限不足时保留待复核意图，禁止沿用旧轮次的创建请求。所有跳过都只是当前轮的决策。

Archive is optional. One recipient can request it once after successful receipt. The previous turn must match, finish successfully and remain idle. A final read and the archive request are separate desktop operations. A change in that gap may still race. The worker records whether the archive was confirmed, skipped or unconfirmed.

分组只发生在接手码核销之后。接手方释放状态锁，再通过本机 app-server 查询两个未归档会话的精确编号。来源已有分组时沿用其编号，否则独立建组，不按名字合并。移动前后分别核对成员，回执和接手结果独立记录。桌面接口无法原子完成建组、移动和改名，执行期间并发的手工操作仍可能影响结果。


## Interrupted transfers / 中断处理

The source keeps `phase = claimed` until receipt. The `delivery` field distinguishes the four creation steps. The helper writes `unknown` before the desktop call and requires its successful acknowledgement. Losing that acknowledgement may leave a request unsent, but the helper cannot prove it. It never schedules a replacement. The source records the returned ID before checking desktop metadata. The recipient can arrive first and register its ID with the original ticket. Receipt consumes that ticket once.

旧脚本使用的 `claim` 不再签发创建权。新脚本使用 `claim-v3`，每次创建阶段的写入都校验同一次领取编号。跨版本的旧领取一律按可能已发送处理。只有新协议记录的 `prepared` 可以撤回。接手超时不会创建另一段。若旧会话的用户提交了新任务，历史关系保留在 `branches` 中，原归档许可失效。清理跳过有历史分支的记录。

## Module boundaries / 模块职责

`handoff.py` assembles the CLI. `settings.py`, `migration.py` and `state.py` define options, compatibility and private storage. `usage.py`, `forecast.py` and `hooks.py` process events. `checkpoint.py`, `transfer.py`, `recovery.py` and `cleanup.py` handle documents, delivery, observed failures and retention. `group.py` and `projects.py` use the local app-server for sections and projects respectively. `diagnostics.py` and `messages.py` format local reports. The four JS templates run only in the desktop tool environment. Scripts invoking the local helper share the bounded process collector in `process.js`.

分组操作使用独立文件锁，写操作前登记意图，完成后保存分组编号或核验结果。所有本地写入重新核对接力双方。分组调用和本地回执无法组成同一个原子操作。缺少可靠证据时，修复命令保留现场。

## Project evidence / 项目核验

The source writes three dedicated recap lines alongside the pending request. Claim validates them again and puts them above the receipt instruction. Dispatch moves the three lines into the sent record. The history export follows verified parent links and shows that copy. The recipient still verifies the ticket, thread and document before reading the internal summary.

项目写入和会话分区共用互斥锁。每个项目写请求先记录意图，再读回项目编号和原有工作目录。历史补齐会检查中间各段的未完成操作，不能靠重新扫描整条链重复发出结果未知的请求。建项目和分配各段是独立操作，中断可能留下空项目或部分成员。工具不会自动回滚外部修改。

Local app-server IDs and desktop project IDs can use different formats. Each check compares IDs within one interface. Desktop recovery checks membership using the recent and pinned lists because an individual thread read may omit that field. After receipt, the desktop script compares both chats with the project list and grouping preference. Visual confirmation remains a separate step.

## Interruption boundaries / 中断边界

The stage operation saves a request ID, both document digests, topic and recap before replacing the private file. A matching file can finish the local commit without issuing creation. An interrupted receipt records the verified waiting recipient before updating both thread records. After receipt, only that recipient can use `read-previous`. A reopened source keeps the old verified edge, digest and versioned file. Neither readback nor history replays a desktop operation.

领取、发送各自先在锁内读取快照，再释放锁核对项目和活动日志，回锁后检查快照、配置和暂停状态。子代理最新活跃分段失踪时，较旧的终态不能解除等待。活动检查和桌面调用之间仍存在时间差，新的并发操作可能在检查结束后到达。

After an uncertain project write, `project-confirm` confines its reads to the original member list. It checks each live project assignment and working directory twice, then writes local receipts from the last member back to the source, retaining the original journal. A verified historical edge is eligible only for that confirmation. Normal bulk moves still reject branches.

## Counting continuity / 计数连续性

Numbered batches use distinct response IDs even when one response issues many tools. File cursors keep hashed call IDs and local activity, while independent per-file counters retain previously observed usage across cursor resets. Legacy estimates compare their coverage with the known IDs. A copied prefix shares its tool IDs with the earlier segment of the same thread, so the estimated total counts those IDs once. Calls in different threads remain separate.

编号完整的批次直接按去重后的响应计数。首次观测没有编号时，仍保留估算，迟到的一条编号无法证明此前所有记录都已覆盖。缺号正文无法还原精确响应数，预测会等待足够证据。替换日志会重新读取上下文与生命周期，保留的工具哈希仅用于计数，不作为子代理已结束或交接已获授权的证据。
