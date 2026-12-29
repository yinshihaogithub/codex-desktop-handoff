// 离线验证桌面工具的参数。仅使用合成输入，不会调用实际客户端。
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import vm from "node:vm";
const js = (await fs.readFile(new URL("../src/open.js",import.meta.url),"utf8"))
  .replace("__MANAGED_ROOT__","null").replace("__REQUEST__","r1").replace("__CONVERT__","true").replace("__ENGLISH__","false")
  .replace("__SOURCE__","old").replace("__COMMAND__",'"helper"');
const nextId="00000000-0000-4000-8000-000000000001";
const run = new vm.Script("(async()=>{"+js+"})()");
const response = o=>({content:[{type:"text",text:JSON.stringify(o)}]});
async function test(mode){
  const managed=mode.startsWith("managed");
  const projectId=["projectless","managed-unassigned"].includes(mode)?null:"project";
  const effort=mode==="persistent"?"persistent":mode==="unknown"?"future":"high";
  const old={id:"old",projectId,reasoningEffort:effort,model:"test-model",cwd:"/fake/root",hostId:mode==="remote"?"remote":"local",title:"接续 · 【第2段】测试"};
  const project={projectId:"project",path:mode==="worktree"?"/other":"/fake/root",rootPaths:[],hostId:"local"};
  if (managed) {
    project.rootPaths=[project.path];
    if (mode==="managed-conflict")project.rootPaths.push("/other");
    if (mode==="managed-mismatch")project.path="/other";
    old.cwd="/temp";
  }
  if(mode==="missing-field") delete old.projectId;
  let requests=0,claims=0,bindings=0,result;
  const tools={
    mcp__codex_app__list_threads:async()=>response({threads:[...(mode==="pinned"?[]:[old]),
      ...(requests?[{id:nextId,hostId:"local",projectId:mode==="wrong-membership"?"different":projectId}]:[])],
      pinnedThreads:mode==="pinned"?[old]:[]}),
    mcp__codex_app__list_projects:async()=>response({projects:[project]}),
    exec_command:async({cmd})=>{
      if (cmd==="helper dispatch "+"a".repeat(24)+" "+(effort==="persistent"?"ultra":effort)) {
        assert.equal(requests,0);
        return {exit_code:mode==="no-dispatch"?1:0};
      }
      if (cmd==="helper created "+"a".repeat(24)+" "+nextId) {
        assert.equal(requests,1);
        return {exit_code:mode==="no-record"?1:0};
      }
      if (cmd==="helper bind "+"a".repeat(24)+" "+nextId) {
        bindings++;
        assert.equal(requests,1);
        return {exit_code:mode==="bind-error"?1:0};
      }
      assert.equal(cmd,"helper claim-v3 'test-model' '"+old.cwd+"' r1");
      claims++;
      return {exit_code:mode==="duplicate"?1:0,output:JSON.stringify({attempt:"a".repeat(24),next_segment:3,title:mode==="group"?"【第3段】新主题":null,model:mode==="changed"?"other":"test-model",cwd:old.cwd,prompt:"阅读 HANDOFF.md 继续执行"})};
    },
    mcp__codex_app__read_thread:async args=>{
      assert.equal(args.threadId,nextId);
      return response({thread:{id:nextId,hostId:"local",model:old.model,
        reasoningEffort:mode==="wrong-thinking"?"medium":effort==="persistent"?"ultra":effort}});
    },
    mcp__codex_app__create_thread:async job=>{
      requests++;
      assert.equal(job.model,old.model);
      assert.equal(job.title,mode==="group"?"【第3段】新主题":"【第3段】测试");
      assert.equal(job.thinking,effort==="persistent"?"ultra":effort);
      if (effort==="persistent") assert.match(job.prompt,/persistent.*ultra/);
      else assert.equal(job.prompt,"阅读 HANDOFF.md 继续执行");
      assert.equal(job.target.type,projectId?"project":"projectless");
      if(projectId){
        assert.equal(job.target.projectId,projectId);
        assert.equal(job.target.environment.type,"local");
      }
      if(mode==="error")return {isError:true};
      return response({threadId:mode==="bad-id"?"invalid":nextId});
    }
  };
  if(mode==="unavailable") delete tools.mcp__codex_app__create_thread;
  const active=managed?new vm.Script("(async()=>{"+js.replace("const managedRoot = null;",'const managedRoot = "/fake/root";')+"})()"):run;
  const promise=active.runInNewContext({tools,text:t=>{result=t}});
  if(["missing-field","managed-unassigned","managed-conflict","managed-mismatch","wrong-membership","remote","worktree","duplicate","changed","unavailable","error","bad-id","bind-error","wrong-thinking","unknown","no-dispatch","no-record"].includes(mode)){
    await assert.rejects(promise,/无法|不可用|变化|停止|失败|结果不明|未确认接手|未确认项目|未核实|无法传递|未发出/);
    assert.equal(bindings,mode==="bind-error"?1:0);
    assert.equal(requests,["error","bad-id","bind-error","wrong-thinking","wrong-membership","no-record"].includes(mode)?1:0);
    assert.equal(bindings,mode==="bind-error"?1:0);
    if(["missing-field","managed-unassigned","managed-conflict","managed-mismatch","remote","worktree","unavailable"].includes(mode))assert.equal(claims,0);
  }else{
    await promise;
    assert.equal(result.newThread,nextId);
    if(mode==="persistent")assert.match(result.note,/persistent.*ultra/);
    assert.equal(bindings,1);
    assert.equal(requests,1);
    assert.equal(claims,1);
  }
  console.log("OK",mode);
}
for(const mode of ["managed","managed-conflict","managed-unassigned","managed-mismatch","missing-field","wrong-membership","project","group","persistent","projectless","pinned","remote","worktree","duplicate","changed","unavailable","error","bad-id","bind-error","wrong-thinking","unknown","no-dispatch","no-record"])await test(mode);

// 只模拟桌面工具。每个场景都核对旧会话 ID、来源以及是否发出归档请求。
const archive = (await fs.readFile(new URL("../src/archive.js",import.meta.url),"utf8"))
  .replace("__SOURCE__","old").replace("__COMMAND__",'"helper"');
const archiveRun = new vm.Script("(async()=>{"+archive+"})()");
async function checkArchive(mode,expected) {
  let reads=0,archives=0,waits=0,receipt=null,output,rechecks=0;
  const waiting=["wait","timeout","changed-while-waiting","paused-during-wait","tampered-during-wait"].includes(mode);
  const tools={
    exec_command: async({cmd})=>{
      if(cmd==="helper archive-check old"){
        return {exit_code:mode==="no-receipt"?1:0,output:JSON.stringify({
          old:mode==="wrong-source"?"elsewhere":"old",child:mode==="self"?"old":"new",turn:"turn-1"})};
      }
      if(cmd==="helper archive-recheck old"){
        rechecks++;
        if (mode==="paused-during-wait" || mode==="tampered-during-wait") return {exit_code:1};
        return {exit_code:0,output:JSON.stringify({old:"old",child:mode==="wrong-child"?"different":"new",
          turn:mode==="wrong-turn"?"turn-2":"turn-1"})};
      }
      assert.equal(cmd,"helper archive-result old "+expected);
      receipt=expected;
      if(mode==="receipt-error")throw Error("storage unavailable");
      return {exit_code:mode==="receipt-failed"?1:0};
    },
    mcp__codex_app__read_thread: async args=>{
      assert.equal(args.threadId,"old"); assert.equal(args.hostId,"local"); assert.equal(args.turnLimit,1);
      reads++;
      if (mode==="read-error") return {isError:true};
      const active=mode==="timeout" || (waiting&&reads===1);
      const different=mode==="new-turn" || (["changed-while-waiting","changed-after-idle"].includes(mode)&&reads===2);
      return response({thread:{id:mode==="wrong-id"?"other":"old",hostId:mode==="remote"?"remote":"local",
        status:{type:active?"active":"idle"}},turns:[{id:different?"turn-2":"turn-1",
        status:active?"inProgress":mode==="failed"?"failed":"completed"}]});
    },
    mcp__codex_app__wait_threads: async opt=>{
      assert.equal(opt.targets[0].threadId,"old");assert.equal(opt.timeoutMs,30000);waits++;return response({});
    },
    mcp__codex_app__set_thread_archived:async opt=>{
      assert.equal(rechecks,1);
      assert.equal(reads,2);
      assert.deepEqual({...opt},{threadId:"old",hostId:"local",source:"codex",archived:true});
      archives++;
      return mode==="archive-error"?{isError:true}:response({ok:true});
    },
    mcp__codex_app__list_threads:async opt=>{
      assert.equal(opt.mode,"history");assert.equal(opt.archived,true);
      return response({threads:[{hostId:"local",id:mode==="missing"?"unrelated":"old"}]});
    }
  };
  if(mode==="unavailable")delete tools.mcp__codex_app__set_thread_archived;
  const pending=archiveRun.runInNewContext({tools,text:t=>{output=t}});
  if(expected==="denied"){
    await assert.rejects(pending,/无本次归档许可|交接关系异常/);
    assert.equal(reads,0);
  }else{
    await pending;
    assert.equal(output.archive,expected);
    assert.equal(receipt,expected);
    assert.equal(output.recorded,!["receipt-error","receipt-failed"].includes(mode));
  }
  assert.equal(archives,["confirmed","unconfirmed"].includes(expected)?1:0);
  assert.equal(waits,waiting?1:0);
  if (waiting) assert.equal(rechecks,1);
  console.log("OK archive",mode);
}
for (const mode of ["idle","wait","receipt-error","receipt-failed"])await checkArchive(mode,"confirmed");
for (const mode of ["timeout","new-turn","changed-while-waiting","changed-after-idle","paused-during-wait",
  "tampered-during-wait","wrong-child","wrong-turn","wrong-id","remote","failed","unavailable","read-error"])
  await checkArchive(mode,"skipped");
for (const mode of ["missing","archive-error"])await checkArchive(mode,"unconfirmed");
for (const mode of ["no-receipt","wrong-source","self"])await checkArchive(mode,"denied");

// 校验恢复只能读取已知两段，并在全部证据一致时绑定一次。
const verifyTemplate=await fs.readFile(new URL("../src/verify.js",import.meta.url),"utf8");
const proof={source:"old",child:nextId,model:"fixture",effort:"high",cwd:"/demo",attempt:"test",
  command:"helper",marker:" receive old fixture"};
const verifyRun=new vm.Script("(async()=>{"+verifyTemplate.replace("__PROOF__",JSON.stringify(proof))+"})()");
for (const mode of ["ok","no-read-field","no-list-field","missing-list-row","wrong-prompt","wrong-effort","wrong-model","wrong-project","foreign","wrong-id","refused"]) {
  let binds=0;
  const tools={
    mcp__codex_app__list_threads:async()=>response({threads:[
      {id:"old",hostId:"local",projectId:"project"},
      {id:mode==="missing-list-row"?"else":nextId,hostId:"local",projectId:mode==="no-list-field"?undefined:
        mode==="wrong-project"?"other":"project"}],pinnedThreads:[]}),
    mcp__codex_app__read_thread:async p=>{
      assert.equal(p.includeOutputs,false);
      const child=p.threadId===nextId;
      const thread={id:child&&mode==="wrong-id"?"other":p.threadId,hostId:mode==="foreign"?"remote":"local",
        cwd:proof.cwd,model:child&&mode==="wrong-model"?"other":"fixture",
        projectId:child&&mode==="wrong-project"?"other":"project",reasoningEffort:mode==="wrong-effort"?"low":"high"};
      if(["no-read-field","wrong-project"].includes(mode)) delete thread.projectId;
      const line=mode==="wrong-prompt"?"other":proof.command+proof.marker;
      return response({thread,turns:[{items:[{type:"userMessage",content:[{type:"text",text:line}]}]}]});
    },
    exec_command:async ({cmd})=>{
      assert.equal(cmd,"helper verified-bind test "+nextId);
      binds++;
      return {exit_code:mode==="refused"?1:0};
    }
  };
  const call=verifyRun.runInNewContext({tools,text:()=>{}});
  if(["ok","no-read-field"].includes(mode)) await call;
  else await assert.rejects(call,/Wrong thread|Insufficient evidence|Binding refused/);
  assert.equal(binds,["ok","no-read-field","refused"].includes(mode)?1:0);
  console.log("OK verify",mode);
}

// 服务端分区一致也不能替代桌面项目归属。只读脚本不允许请求移动或修改偏好。
const sidebarTemplate=await fs.readFile(new URL("../src/sidebar.js",import.meta.url),"utf8");
const sidebarScript=new vm.Script("(async()=>{"+sidebarTemplate.replace("__THREAD_IDS__",JSON.stringify(["a","b"]))+"})()");
for (const mode of ["project_listed","unknown","unassigned","not_in_recent","project_mismatch","different_view"]){
  let output;
  const threads=["a","b"].map(id=>({id,hostId:"local",projectId:"same"}));
  if(mode==="unknown") delete threads[1].projectId;
  if(mode==="unassigned") threads[1].projectId=null;
  if(mode==="project_mismatch") threads[1].projectId="other";
  if(mode==="not_in_recent") threads.pop();
  const tools={
    mcp__codex_app__list_threads:async()=>response({threads,pinnedThreads:[],
      sidebarPreferences:{grouping:{mode:mode==="different_view"?"list":"project"}}}),
    mcp__codex_app__list_projects:async()=>response({projects:[{projectId:"same",label:"示例",hostId:"local"}]})
  };
  await sidebarScript.runInNewContext({tools,text:t=>{output=t}});
  assert.equal(output.status,mode);
  assert.equal(output.visualCheck,"unverified");
  console.log("OK sidebar",mode);
}
