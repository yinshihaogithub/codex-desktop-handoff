// 在 Codex Desktop 的 functions.exec 中执行。仅处理明确授权的同项目交接。
const parseHandoff = r => {
  if (r.isError) throw Error("Desktop call failed. Do not recreate. / 桌面端调用失败，请核对侧栏，勿重复创建");
  return r.structuredContent ?? JSON.parse(r.content[0].text);
};
const sourceHandoff = "__SOURCE__";
const helperHandoff = __COMMAND__;
const quoteHandoff = value => "'" + value.replaceAll("'", "'\"'\"'") + "'";
const recentHandoff = parseHandoff(await tools.mcp__codex_app__list_threads({mode:"recent",limit:50}));
const originals = [...recentHandoff.threads,...recentHandoff.pinnedThreads].filter(t=>t.id===sourceHandoff && t.hostId==="local");
const originHandoff = originals[0];
if (!originHandoff || originals.some(t=>["projectId","cwd","model","reasoningEffort"].some(k=>t[k]!==originHandoff[k]))) throw Error("Cannot verify local source / 无法确认原桌面线程");
if (originHandoff.projectId!==null && !(typeof originHandoff.projectId==="string" && originHandoff.projectId))
  throw Error("Unknown project / 无法确认项目归属，停止创建");
const managedRoot = __MANAGED_ROOT__;
if (managedRoot && !originHandoff.projectId)
  throw Error("Missing desktop project / 桌面尚未确认项目归属，请核对，禁止另建");
let targetHandoff = {type:"projectless"};
if (originHandoff.projectId) {
  const projects = parseHandoff(await tools.mcp__codex_app__list_projects({})).projects;
  const project = projects.find(p=>p.projectId===originHandoff.projectId && p.hostId==="local");
  const expectedRoot = managedRoot ?? originHandoff.cwd;
  if (!project || project.path!==expectedRoot || !Array.isArray(project.rootPaths)
      || (project.rootPaths.length && !project.rootPaths.includes(expectedRoot))
      || (managedRoot && originHandoff.cwd!==managedRoot
          && (project.rootPaths.length!==1 || project.rootPaths[0]!==managedRoot)))
    throw Error("Project root mismatch / 原目录不是已确认的本地项目根目录，停止跨工作区交接");
  targetHandoff = {type:"project", projectId:project.projectId, environment:{type:"local"}};
}
if (typeof tools.mcp__codex_app__create_thread!=="function") throw Error("Creation unavailable / 桌面端创建会话工具不可用");
if (!originHandoff.model || !originHandoff.cwd) throw Error("Missing source model or directory / 无法确认原线程的目录或模型");
const validThinking = ["none","minimal","low","medium","high","xhigh","max","ultra"];
const originalThinking = originHandoff.reasoningEffort;
const englishHandoff = __ENGLISH__;
const convertHandoff = __CONVERT__;
if (originalThinking==="persistent" && !convertHandoff) throw Error("Persistent conversion disabled / 未授权转换思考强度");
if (originalThinking && originalThinking!=="persistent" && !validThinking.includes(originalThinking))
  throw Error("Unsupported effort / 原会话思考强度无法传递，保留交接文件");
const claimHandoff = await runHandoff({cmd:helperHandoff+" claim-v3 "+
  quoteHandoff(originHandoff.model)+" "+quoteHandoff(originHandoff.cwd)+" __REQUEST__"});
if (claimHandoff.exit_code!==0) throw Error("Claim refused. Check status. / 无法取得交接，请检查目录、模型及交接状态");
const jobHandoff = JSON.parse(claimHandoff.output);
if (originHandoff.cwd!==jobHandoff.cwd || originHandoff.model!==jobHandoff.model)
  throw Error("Source model or directory changed / 原线程的目录或模型已发生变化，停止交接");
if (!Number.isSafeInteger(jobHandoff.next_segment) || jobHandoff.next_segment<2)
  throw Error("Invalid part number / 无法确认接力段号，停止交接");
if (jobHandoff.effort && originalThinking && jobHandoff.effort!==originalThinking)
  throw Error("Source effort changed / 原会话思考强度已变化，停止交接");
const effortHandoff = jobHandoff.effort || originalThinking;
if (effortHandoff==="persistent" && !convertHandoff) throw Error("Persistent conversion disabled / 未授权转换思考强度");
const thinkingHandoff = effortHandoff==="persistent" ? "ultra" : effortHandoff;
if (!validThinking.includes(thinkingHandoff)) throw Error("Unverified effort / 无法核实思考强度，未创建会话");
const noteHandoff = effortHandoff==="persistent"
  ? (englishHandoff ? "Configured conversion from persistent to ultra. Report this change." : "本机已配置 persistent 转为 ultra，请在首次回复说明差异。")
  : "";
// 统一段号、空白和长度，疑似路径、链接、联系方式或密钥不进入后续标题。
const baseTitleHandoff = (originHandoff.title || "").normalize("NFC")
  .replace(/\s+/gu," ").trim().replace(/^(?:(?:接续\s*·\s*|\[Part \d+\]\s*|【第\s*\d+\s*段】\s*))+/iu,"").trim();
const sensitiveHandoff = /[\/\\@]|\d{11}|(?:(?<![a-z0-9])sk-|ghp_|github_pat_|password|token|secret|api[_-]?key)|[\p{Cc}\p{Cf}]/iu;
const topicHandoff = baseTitleHandoff && !sensitiveHandoff.test(baseTitleHandoff)
  ? Array.from(baseTitleHandoff).slice(0,48).join("").trimEnd() : (englishHandoff?"Handoff":"项目开发");
const payloadHandoff = {
  target:targetHandoff, model:jobHandoff.model, thinking:thinkingHandoff,
  prompt:jobHandoff.prompt+(noteHandoff?"\n"+noteHandoff:""),
  title:jobHandoff.title ?? (englishHandoff ? "[Part "+jobHandoff.next_segment+"] " : "【第"+jobHandoff.next_segment+"段】")+topicHandoff
};
const attemptHandoff = jobHandoff.attempt;
if (!/^[0-9a-f]{24}$/.test(attemptHandoff)) throw Error("Invalid attempt / 创建申请已失效");
// 必须收到本次发送凭证已写入的回执。之后发生任何异常都不再创建。
const dispatchedHandoff = await runHandoff({cmd:helperHandoff+" dispatch "+attemptHandoff+" "+thinkingHandoff});
if (dispatchedHandoff.exit_code!==0) throw Error("Dispatch blocked / 未发出创建，请核对状态");
const nextHandoff = parseHandoff(await tools.mcp__codex_app__create_thread(payloadHandoff));
const childHandoff = nextHandoff.thread?.id ?? nextHandoff.threadId ?? nextHandoff.id;
if (typeof childHandoff!=="string" || !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(childHandoff)
    || childHandoff===sourceHandoff) throw Error("Unknown creation result. Do not retry. / 创建结果不明，请检查侧栏，不要重复发送");
const savedHandoff = await runHandoff({cmd:helperHandoff+" created "+attemptHandoff+" "+childHandoff});
if (savedHandoff.exit_code!==0) throw Error("Cannot record new chat / 已创建但编号记录失败，勿重建。codex://threads/"+childHandoff);
// 只有桌面端确认了新会话的模型和强度，才允许接手与后续归档。
let actualHandoff = nextHandoff.thread;
if (!actualHandoff?.reasoningEffort || !actualHandoff?.model || !actualHandoff?.hostId) {
  try {
    actualHandoff = parseHandoff(await tools.mcp__codex_app__read_thread({
      threadId:childHandoff,hostId:"local",includeTurns:false,includeOutputs:false
    })).thread;
  } catch { actualHandoff=null; }
}
if (actualHandoff?.id!==childHandoff || actualHandoff.hostId!=="local" ||
    actualHandoff.model!==jobHandoff.model || actualHandoff.reasoningEffort!==thinkingHandoff)
  throw Error("Created but model or effort unverified. Do not recreate. / 新会话已创建，但模型或思考强度未核实，保留旧会话。不要重复创建。codex://threads/"+childHandoff);
// 仅在桌面列表未刷新时补读。绝不重新申请、发送或移动会话。
let membershipVerified = false;
for (const delay of [0,250,750]) {
  if (delay) await new Promise(resolve=>setTimeout(resolve,delay));
  const recent = parseHandoff(await tools.mcp__codex_app__list_threads({mode:"recent",limit:50}));
  const rows = [...recent.threads,...recent.pinnedThreads];
  const entries = id => rows.filter(t=>t.id===id && t.hostId==="local");
  const source = entries(sourceHandoff), child = entries(childHandoff);
  const conflict = row => row.projectId!=null && row.projectId!==originHandoff.projectId;
  if (source.some(conflict) || child.some(conflict) ||
      (actualHandoff.projectId!==undefined && actualHandoff.projectId!==originHandoff.projectId)) break;
  if (source.length && child.length &&
      [...source,...child].every(row=>row.projectId===originHandoff.projectId)) {
    membershipVerified = true;
    break;
  }
}
if (!membershipVerified)
  throw Error("Created but project unverified. Do not recreate. / 已创建但项目归属未核实，禁止重建。codex://threads/"+childHandoff);
const boundHandoff = await runHandoff({cmd:helperHandoff+" bind "+attemptHandoff+" "+childHandoff});
if (boundHandoff.exit_code!==0) throw Error("Binding unconfirmed. Do not recreate. / 已创建但未确认接手编号，保留旧会话，勿重复创建。codex://threads/"+childHandoff);
text({newThread:childHandoff, thinking:thinkingHandoff, note:noteHandoff, link:"codex://threads/"+childHandoff});
