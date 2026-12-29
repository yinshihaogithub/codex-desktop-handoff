// 只读核对桌面自己的项目列表和会话归属，不根据标题或服务器分区推断界面。
const threadIds = __THREAD_IDS__;
const readResult = result => {
  if (!result || result.isError) throw Error("Desktop query failed / 桌面查询失败");
  return result.structuredContent ?? JSON.parse(result.content[0].text);
};
const inspectSidebar = async () => {
  const recent = readResult(await tools.mcp__codex_app__list_threads({mode:"recent",limit:50}));
  const projects = readResult(await tools.mcp__codex_app__list_projects({})).projects;
  const entries = [...recent.threads,...recent.pinnedThreads];
  const rows = threadIds.map(id=>entries.find(t=>t.id===id && t.hostId==="local"));
  const missing = rows.filter(row=>!row).length;
  const unknown = rows.filter(row=>row && row.projectId!==null &&
    !(typeof row.projectId==="string" && row.projectId)).length;
  const unassigned = rows.filter(row=>row?.projectId===null).length;
  const projectId = rows[0]?.projectId;
  const conflicts = entries.some(t=>t.hostId==="local" && threadIds.includes(t.id) &&
    t.projectId!==projectId);
  const project = projectId && projects.find(p=>p.projectId===projectId && p.hostId==="local");
  const mode = recent.sidebarPreferences?.grouping?.mode;
  const sameProject = Boolean(!conflicts && project && rows.every(row=>row?.projectId===projectId));
  const status = missing ? "not_in_recent" : unknown ? "unknown" : unassigned ? "unassigned" :
    !sameProject ? "project_mismatch" : mode!=="project" ? "different_view" : "project_listed";
  return {status, total:rows.length, missing, unknown, unassigned, sameProject, mode,
    project:sameProject?project.label:null, visualCheck:"unverified"};
};
let report;
for (const delay of [0,250,750]) {
  if (delay) await new Promise(resolve=>setTimeout(resolve,delay));
  report = await inspectSidebar();
  if (["project_listed","different_view"].includes(report.status)) break;
}
text(report);
