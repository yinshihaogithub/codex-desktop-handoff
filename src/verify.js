// 在来源会话直接执行。只读核验指定的原接手方，不调用创建、归档或分组。
const proof = __PROOF__;
const readLocal = async (threadId, turns) => {
  const result = await tools.mcp__codex_app__read_thread({
    threadId, hostId:"local", includeTurns:turns, includeOutputs:false,
    turnLimit:1, itemLimit:1, maxOutputCharsPerItem:20000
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
const listing = await tools.mcp__codex_app__list_threads({mode:"recent",limit:50});
if (!listing || listing.isError) throw Error("Cannot verify project / 无法核对桌面项目");
const recent = listing.structuredContent ?? JSON.parse(listing.content[0].text);
const membership = thread => {
  const row = [...recent.threads,...recent.pinnedThreads].find(t=>t.id===thread.id && t.hostId==="local");
  if (!row || !(row.projectId===null || (typeof row.projectId==="string" && row.projectId)) ||
      (thread.projectId!==undefined && thread.projectId!==row.projectId))
    throw Error("Insufficient evidence / 缺少一致的项目归属记录，禁止重建");
  return row.projectId;
};
const first = candidate.turns?.[0]?.items?.[0];
const message = first?.type==="userMessage" && first.content?.find(c=>c.type==="text")?.text;
if (origin.cwd!==proof.cwd || origin.model!==proof.model ||
    membership(origin)!==membership(candidate.thread) ||
    candidate.thread.model!==proof.model || candidate.thread.reasoningEffort!==proof.effort ||
    !message || !message.split("\n").includes(proof.command+proof.marker))
  throw Error("Insufficient evidence. Do not recreate. / 原始交接指令或会话参数不符，禁止重建");
const bind = await tools.exec_command({cmd:proof.command+" verified-bind "+proof.attempt+" "+proof.child});
if (bind.exit_code!==0) throw Error("Binding refused / 未确认原接手方，请保留现场");
text({bound:proof.child, next:"recheck "+proof.source});
