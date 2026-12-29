# Handoff lifecycle / 交接流程

```mermaid
flowchart LR
  A[Desktop hook] --> B[Usage and forecast]
  B --> C[Checkpoint hint]
  B --> D[requested]
  D -->|stage| E[ready]
  E -->|claim| F[claimed]
  F -->|create once and bind| G[Recipient verified]
  G -->|receive| H[received]
  H -->|archive| I[Archive verification]
  H -->|group| K[Verify section membership]
  H -->|keep| L[Leave both chats in place]
  D -->|skip with reason| J[skipped]
```

Each user submission, local tool completion or normal stop provides an opportunity to inspect the current desktop log. Parent and descendant response IDs are deduplicated. The latest main-thread usage drives the context check. Missing response IDs produce an estimate. A fast parallel batch can cross a threshold between events.

A checkpoint is written only after the assistant submits five nonempty sections. The hook does not manufacture summaries from chat history. A checkpoint is limited to 8 KiB and a formal handoff to 32 KiB. The source and recipient share a file lock. The creation request is bound to a thread, a request ID, the selected local project and model. The recipient verifies the one-time code and its own ID before loading the summary. The agent must not repeat an uncertain creation.

主会话触发时重新核对最新用户意图。若跨用户轮次仍有交接需求，旧申请失效，需要按新请求编号重新整理并提交摘要。每隔指定数量的新响应补提醒，重复快照不触发循环。Stop 每轮最多阻止结束一次。当前有子代理时，先等其完成，再领取创建权。

`skip` 必须带原因。可选 `completed`、`paused`、`cancelled`、`waiting`、`denied`。完成后先忽略 skip 自身的工具回执，如果同轮继续调用工具，再次请求交接。暂停、等待和权限不足时保留待复核意图，禁止沿用旧轮次的创建请求。所有跳过都只是当前轮的决策。

Archive is optional. One recipient can request it once after successful receipt. The previous turn must match, finish successfully and remain idle. A final read and the archive request are separate desktop operations. A change in that gap may still race. The worker records whether the archive was confirmed, skipped or unconfirmed.

分组只发生在接手码核销之后。接手方释放状态锁，再通过本机 app-server 查询两个未归档会话的精确编号。来源已有分组时沿用其编号，否则独立建组，不按名字合并。移动前后分别核对成员，回执和接手结果独立记录。桌面接口无法原子完成建组、移动和改名，执行期间并发的手工操作仍可能影响结果。
