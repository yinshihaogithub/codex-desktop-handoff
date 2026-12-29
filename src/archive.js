// 仅在 receive 成功之后，由接手会话运行。不会按标题或侧栏顺序猜测来源。
const oldId = "__SOURCE__";
const localHandoff = __COMMAND__;
const auth = await tools.exec_command({cmd:localHandoff+" archive-check "+oldId});
if (auth.exit_code!==0) throw Error("Archive not authorized / 无本次归档许可，保留旧会话");
const ref = JSON.parse(auth.output);
if (!oldId || ref.old!==oldId || !ref.child || ref.child===oldId || !ref.turn)
  throw Error("Unverified pair / 交接关系异常，保留旧会话");
const args = {threadId:oldId,hostId:"local"};
const decoded = r=>{
  if (!r || r.isError) throw Error("Desktop did not confirm / 桌面端未确认");
  return r.structuredContent ?? JSON.parse(r.content[0].text);
};
const inspect = async()=>{
  const d=decoded(await tools.mcp__codex_app__read_thread({
    ...args,turnLimit:1,itemLimit:1,maxOutputCharsPerItem:0,includeOutputs:false
  }));
  const t=d.thread, last=d.turns?.[0];
  if (t?.id!==oldId || t.hostId!=="local" || last?.id!==ref.turn) return "changed";
  if (t.status?.type==="active" && last.status==="inProgress") return "running";
  return t.status?.type==="idle" && last.status==="completed" ? "done" : "busy";
};
let outcome="skipped";
try {
  let state=await inspect();
  if (state==="running" && typeof tools.mcp__codex_app__wait_threads==="function") {
    await tools.mcp__codex_app__wait_threads({targets:[args],timeoutMs:30000});
    state="recheck";
  }
  if (["done","recheck"].includes(state) && typeof tools.mcp__codex_app__set_thread_archived==="function") {
    // 等待期间可能暂停、变更交接文件或收到新消息。提交前同时复查本地状态和旧会话。
    const check=await tools.exec_command({cmd:localHandoff+" archive-recheck "+oldId});
    if (check.exit_code!==0) throw Error("Handoff changed / 交接条件已变化");
    const now=JSON.parse(check.output);
    if (now.old!==oldId || now.child!==ref.child || now.turn!==ref.turn || await inspect()!=="done")
      throw Error("Source changed / 来源会话已变化");
    outcome="unconfirmed";
    const response=await tools.mcp__codex_app__set_thread_archived({...args,source:"codex",archived:true});
    if (response && !response.isError) {
      const history=decoded(await tools.mcp__codex_app__list_threads({
        mode:"history",hostId:"local",source:"codex",archived:true,limit:50
      }));
      if (history.threads?.some(t=>t.id===oldId && t.hostId==="local")) outcome="confirmed";
    }
  }
} catch { /* 保持跳过或未确认状态，禁止重复归档或改用其他目标。 */ }
let recorded=false;
try {
  const saved=await tools.exec_command({cmd:localHandoff+" archive-result "+oldId+" "+outcome});
  recorded=saved.exit_code===0;
} catch { /* 即使回执写入失败，也向接手方返回实际归档结果。 */ }
text({previousThread:oldId,archive:outcome,recorded});
