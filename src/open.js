// 在 Codex Desktop 的 functions.exec 中执行。仅处理明确授权的同项目交接。
const parseHandoff = r => {
  if (r.isError) throw Error("桌面端调用失败，请核对侧栏，勿重复创建");
  return r.structuredContent ?? JSON.parse(r.content[0].text);
};
const sourceHandoff = "__SOURCE__";
const helperHandoff = __COMMAND__;
const quoteHandoff = value => "'" + value.replaceAll("'", "'\"'\"'") + "'";
const recentHandoff = parseHandoff(await tools.mcp__codex_app__list_threads({mode:"recent",limit:50}));
const originHandoff = [...recentHandoff.threads,...recentHandoff.pinnedThreads].find(t=>t.id===sourceHandoff);
if (!originHandoff || originHandoff.hostId!=="local") throw Error("无法确认原桌面线程");
let targetHandoff = {type:"projectless"};
if (originHandoff.projectId) {
  const projects = parseHandoff(await tools.mcp__codex_app__list_projects({})).projects;
  const project = projects.find(p=>p.projectId===originHandoff.projectId && p.hostId==="local");
  if (!project || ![project.path,...project.rootPaths].includes(originHandoff.cwd))
    throw Error("原目录不是已确认的本地项目根目录，停止跨工作区交接");
  targetHandoff = {type:"project", projectId:project.projectId, environment:{type:"local"}};
}
if (typeof tools.mcp__codex_app__create_thread!=="function") throw Error("桌面端创建会话工具不可用");
if (!originHandoff.model || !originHandoff.cwd) throw Error("无法确认原线程的目录或模型");
const validThinking = ["none","minimal","low","medium","high","xhigh","max","ultra"];
const originalThinking = originHandoff.reasoningEffort;
const englishHandoff = __ENGLISH__;
const convertHandoff = __CONVERT__;
if (originalThinking==="persistent" && !convertHandoff) throw Error("Persistent conversion disabled");
if (originalThinking && originalThinking!=="persistent" && !validThinking.includes(originalThinking))
  throw Error("原会话思考强度无法传递，保留交接文件");
const claimHandoff = await tools.exec_command({cmd:helperHandoff+" claim "+
  quoteHandoff(originHandoff.model)+" "+quoteHandoff(originHandoff.cwd)+" __REQUEST__"});
if (claimHandoff.exit_code!==0) throw Error("无法取得交接，请检查目录、模型及交接状态");
const jobHandoff = JSON.parse(claimHandoff.output);
if (originHandoff.cwd!==jobHandoff.cwd || originHandoff.model!==jobHandoff.model)
  throw Error("原线程的目录或模型已发生变化，停止交接");
if (!Number.isSafeInteger(jobHandoff.next_segment) || jobHandoff.next_segment<2)
  throw Error("无法确认接力段号，停止交接");
if (jobHandoff.effort && originalThinking && jobHandoff.effort!==originalThinking)
  throw Error("原会话思考强度已变化，停止交接");
const effortHandoff = jobHandoff.effort || originalThinking;
if (effortHandoff==="persistent" && !convertHandoff) throw Error("Persistent conversion disabled");
const thinkingHandoff = effortHandoff==="persistent" ? "ultra" : effortHandoff;
if (!validThinking.includes(thinkingHandoff)) throw Error("无法核实思考强度，未创建会话");
const noteHandoff = effortHandoff==="persistent"
  ? (englishHandoff ? "Configured conversion from persistent to ultra. Report this change." : "本机已配置 persistent 转为 ultra，请在首次回复说明差异。")
  : "";
const baseTitleHandoff = (originHandoff.title || "").replace(/^(?:(?:接续\s*·\s*|\[Part \d+\]\s*|【第\s*\d+\s*段】\s*))+/u,"").trim() || (englishHandoff ? "Handoff" : "项目开发");
const nextHandoff = parseHandoff(await tools.mcp__codex_app__create_thread({
  target:targetHandoff, model:jobHandoff.model, thinking:thinkingHandoff,
  prompt:jobHandoff.prompt+(noteHandoff?"\n"+noteHandoff:""),
  title:jobHandoff.title ?? (englishHandoff ? "[Part "+jobHandoff.next_segment+"] " : "【第"+jobHandoff.next_segment+"段】")+Array.from(baseTitleHandoff).slice(0,70).join("")
}));
const childHandoff = nextHandoff.thread?.id ?? nextHandoff.threadId ?? nextHandoff.id;
if (typeof childHandoff!=="string" || !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(childHandoff)
    || childHandoff===sourceHandoff) throw Error("创建结果不明，请检查侧栏，不要重复发送");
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
  throw Error("新会话已创建，但模型或思考强度未核实，保留旧会话。不要重复创建。codex://threads/"+childHandoff);
const boundHandoff = await tools.exec_command({cmd:helperHandoff+" bind "+childHandoff});
if (boundHandoff.exit_code!==0) throw Error("已创建但未确认接手编号，保留旧会话，勿重复创建。codex://threads/"+childHandoff);
text({newThread:childHandoff, thinking:thinkingHandoff, note:noteHandoff, link:"codex://threads/"+childHandoff});
