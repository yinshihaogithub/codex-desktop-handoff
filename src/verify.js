// 在来源会话直接执行。只读核验指定的原接手方，不调用创建、归档或分组。
const proof = __PROOF__;
const readLocal = async (threadId, turns) => {
  const result = await tools.mcp__codex_app__read_thread({
    threadId, hostId:"local", includeTurns:turns, includeOutputs:false,
    turnLimit:1, itemLimit:turns?16:1, maxOutputCharsPerItem:4096
  });
  if (!result || result.isError) throw Error("Cannot verify / 桌面读取失败");
  const data = result.structuredContent ?? JSON.parse(result.content[0].text);
  if (data.thread?.hostId!=="local" || data.thread.id!==threadId)
    throw Error("Wrong thread / 会话身份不符");
  return data;
};
const origin = (await readLocal(proof.source,false)).thread;
const candidate = await readLocal(proof.child,true);
// 单条读取可能没有项目字段，不能把两个缺失值视作项目一致。
let verified = false;
for (const delay of [0,250,750]) {
  if (delay) await new Promise(resolve=>setTimeout(resolve,delay));
  const listing = await tools.mcp__codex_app__list_threads({mode:"recent",limit:50});
  if (!listing || listing.isError) throw Error("Cannot verify project / 无法核对桌面项目");
  const recent = listing.structuredContent ?? JSON.parse(listing.content[0].text);
  const membership = thread => {
    const rows = [...recent.threads,...recent.pinnedThreads].filter(t=>t.id===thread.id && t.hostId==="local");
    const value = rows[0]?.projectId;
    if (!rows.length || !(value===null || (typeof value==="string" && value))) return undefined;
    if (rows.some(r=>r.projectId!==value) || (thread.projectId!==undefined && thread.projectId!==value))
      throw Error("Insufficient evidence / 项目归属冲突，禁止重建");
    return value;
  };
  const source = membership(origin), child = membership(candidate.thread);
  if (source!==undefined && child!==undefined) {
    verified = source===child;
    break;
  }
}
// 接口先返回最新的一页。只追溯同一轮、同一线程的已有条目，无法到达开头时停止。
const turn = candidate.turns?.[0];
let page = turn;
const seen = new Set();
while (page?.nextItemCursor) {
  const itemCursor = page.nextItemCursor;
  if (!turn.id || seen.has(itemCursor) || seen.size>=4)
    throw Error("Insufficient evidence / 无法核对原始交接指令，禁止重建");
  seen.add(itemCursor);
  const result = await tools.mcp__codex_app__read_thread({
    threadId:proof.child,hostId:"local",includeTurns:true,includeOutputs:false,
    itemCursor,itemLimit:16,maxOutputCharsPerItem:4096
  });
  if (!result || result.isError) throw Error("Insufficient evidence / 读取交接指令失败");
  page = result.structuredContent ?? JSON.parse(result.content[0].text);
  if (page.threadId!==proof.child || page.turnId!==turn.id)
    throw Error("Insufficient evidence / 接手会话或轮次不符");
}
const first = page?.items?.[0];
const message = first?.type==="userMessage" && first.content?.find(c=>c.type==="text")?.text;
if (origin.cwd!==proof.cwd || origin.model!==proof.model ||
    !verified ||
    candidate.thread.model!==proof.model || candidate.thread.reasoningEffort!==proof.effort ||
    !message || !message.split("\n").includes(proof.command+proof.marker))
  throw Error("Insufficient evidence. Do not recreate. / 原始交接指令或会话参数不符，禁止重建");
const bind = await runHandoff({cmd:proof.command+" verified-bind "+proof.attempt+" "+proof.child});
if (bind.exit_code!==0) throw Error("Binding refused / 未确认原接手方，请保留现场");
text({bound:proof.child, next:"recheck "+proof.source});
