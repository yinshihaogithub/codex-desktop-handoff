// 用真实子进程执行脚本生成的命令。所有会话、目录和桌面工具调用都在测试内构造。
import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {spawnSync} from "node:child_process";
import * as fs from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import vm from "node:vm";

const python = process.env.HANDOFF_PYTHON || "python3";
const response = data => ({content:[{type:"text",text:JSON.stringify(data)}]});
const script = code => new vm.Script("(async()=>{"+code+"})()");

async function flow(mode) {
  const folder = fs.realpathSync(fs.mkdtempSync(join(tmpdir(), "handoff-test-")));
  try {
    const home = join(folder,".codex"), install = join(home,"desktop-handoff");
    const root = join(folder,"带 空格的项目 ' $HOME"), other = join(folder,"接手目录");
    for (const p of [install,join(home,"sessions"),root,other]) fs.mkdirSync(p,{recursive:true,mode:0o700});
    for (const name of fs.readdirSync(new URL("../src/",import.meta.url)).filter(n=>/\.(py|js)$/.test(n))) {
      fs.copyFileSync(new URL("../src/"+name,import.meta.url),join(install,name));
    }
    const config=fs.readFileSync(new URL("../examples/auto.zh-CN.toml",import.meta.url),"utf8");
    fs.writeFileSync(join(install,"config.toml"),config.replace('persistent_effort = "stop"','persistent_effort = "ultra"'));
    const old=randomUUID(),child=randomUUID(),turn=randomUUID(),model="test-model";
    let current=old;
    const run = (bin,args,input) => {
      const r=spawnSync(bin,args,{input,encoding:"utf8",timeout:10000,cwd:current===old?root:other,
        env:{PATH:process.env.PATH,HOME:folder,CODEX_HOME:home,CODEX_THREAD_ID:current}});
      if (r.error) throw r.error;
      return {exit_code:r.status,output:r.stdout,stderr:r.stderr};
    };
    const helper = (args,input) => {
      const r=run(python,["-IS",join(install,"handoff.py"),...args],input);
      assert.equal(r.exit_code,0,r.stderr);
      return r.output;
    };
    const parallel=mode==="parallel", split=mode==="split"||parallel;
    const log=join(home,"sessions","rollout-"+old+(split?"_"+randomUUID():"")+".jsonl");
    const add=(type,payload,file=log)=>fs.appendFileSync(file,JSON.stringify({type,payload})+"\n");
    const meta={id:old,cwd:root,originator:"Codex Desktop",source:"vscode",thread_source:"user"};
    if(split){
      meta.session_id=old;
      const original=join(home,"sessions","rollout-"+old+".jsonl");
      add("session_meta",meta,original);
      const first=JSON.parse(helper(["hook"],JSON.stringify({hook_event_name:"UserPromptSubmit",
        session_id:old,turn_id:randomUUID(),transcript_path:original,model})));
      assert.match(first.hookSpecificOutput.additionalContext,/待统计/);
    }
    add("session_meta",meta);
    add("turn_context",{effort:"persistent"});
    const hook=()=>JSON.parse(helper(["hook"],JSON.stringify({hook_event_name:"PostToolUse",session_id:old,
      turn_id:turn,transcript_path:log,model})));
    let instruction;
    if(split){
      const agent=randomUUID(), sub=join(home,"sessions","rollout-"+agent+"_"+randomUUID()+".jsonl");
      add("session_meta",{...meta,id:agent,thread_source:"subagent",source:{subagent:{}},parent_thread_id:old},sub);
      const usage=n=>{
        const main=n<=40||n===71;
        add("token_usage_record",{session_id:old,thread_id:main?old:agent,
          response_id:"fixture-"+n,usage:{total_tokens:24000}},main?log:sub);
      };
      if(parallel){
        add("event_msg",{type:"task_started"},sub);
        for(let n=1;n<=64;n++)usage(n);
        assert.match(hook().hookSpecificOutput.additionalContext,/64\/65 次/);
        usage(65);
        instruction=hook().hookSpecificOutput.additionalContext;
        assert.match(instruction,/65\/65 次/);
        add("response_item",{type:"custom_tool_call_output",output:"aborted before dispatch"});
        add("event_msg",{type:"task_complete"},sub);
        assert.match(hook().hookSpecificOutput.additionalContext,/交接尚未写入/);
        assert.deepEqual(hook(),{});
      }else{
      for(let n=1;n<=70;n++)usage(n);
      assert.match(hook().hookSpecificOutput.additionalContext,/70\/78 次 ｜ 主 40 · 子 30/);
      for(let n=71;n<=82;n++)usage(n);
      instruction=hook().hookSpecificOutput.additionalContext;
      assert.match(instruction,/82\/78 次 ｜ 主 41 · 子 41/);
      assert.deepEqual(hook(),{});
      }
    }else{
      for(let n=1;n<=77;n++)add("response_item",{type:"custom_tool_call",call_id:"test"+n});
      assert.match(hook().hookSpecificOutput.additionalContext,/🔴 第 1 段会话 ｜ 77\/78 轮/);
      add("response_item",{type:"custom_tool_call",call_id:"test78"});
      instruction=hook().hookSpecificOutput.additionalContext;
      assert.match(instruction,/78 次/);
    }
    const headings=instruction.split("\n").filter(t=>t.startsWith("## "));
    assert.equal(headings.length,5);
    const body=headings.map((h,i)=>h+"\n示例摘要 "+i+"。\n").join("\n");
    assert.match(instruction,/stage [a-f0-9]{24} --recap/);
    const recap="DONE | 完成示例开发\nCHECKED | 离线校验通过\nNEXT | 补充文档\n\n";
    const request=instruction.match(/stage ([a-f0-9]{24}) --recap/)[1];
    const open=helper(["stage",request,"--recap"],recap+body);
    assert.equal(fs.readFileSync(join(install,"state",old,"HANDOFF.md"),"utf8"),body);
    assert.equal(fs.existsSync(join(root,"HANDOFF.md")),false);
    if(parallel){
      assert.match(hook().hookSpecificOutput.additionalContext,/不要重写/);
      assert.equal(helper(["show-open"]),open);
      assert.deepEqual(hook(),{});
    }
    let prompt,opened,waits=0,reads=0,archives=0,outcome;
    const tools={
      exec_command:async({cmd})=>run("/bin/sh",["-c",cmd]),
      mcp__codex_app__list_threads:async params=>{
        if(params.mode==="recent") return response({threads:[{id:old,hostId:"local",model,cwd:root,projectId:null},
          ...(prompt?[{id:child,hostId:"local",projectId:null}]:[])],pinnedThreads:[]});
        assert.equal(params.archived,true);
        return response({threads:archives?[{id:old,hostId:"local"}]:[]});
      },
      mcp__codex_app__create_thread:async job=>{
        assert.equal(job.model,model);
        assert.equal(job.thinking,"ultra");
        assert.match(job.prompt,/persistent.*ultra/);
        assert.equal(job.title,"【第2段】项目开发");
        assert.equal(job.target.type,"projectless");
        assert.ok(job.prompt.startsWith("**[上段总结](codex://threads/"+old+")**"));
        assert.match(job.prompt,/完成示例开发\n.*离线校验通过\n.*补充文档/);
        assert.ok(!job.prompt.includes("示例摘要"));
        prompt=job.prompt;
        return response({threadId:child});
      },
      mcp__codex_app__read_thread:async params=>{
        if(params.threadId===child) return response({thread:{id:child,hostId:"local",model,reasoningEffort:"ultra"}});
        assert.equal(params.threadId,old);
        reads++;
        const executing=reads===1;
        return response({thread:{id:old,hostId:"local",status:{type:executing?"active":"idle"}},
          turns:[{id:!executing&&mode==="new-turn"?randomUUID():turn,status:executing?"inProgress":"completed"}]});
      },
      mcp__codex_app__wait_threads:async params=>{
        waits++;
        assert.equal(params.targets[0].threadId,old);
        if(mode==="pause")helper(["pause"]);
        if(mode==="change")fs.writeFileSync(join(install,"state",old,"HANDOFF.md"),"new content");
        return response({});
      },
      mcp__codex_app__set_thread_archived:async params=>{
        archives++;
        assert.deepEqual({...params},{threadId:old,hostId:"local",source:"codex",archived:true});
        return response({});
      },
    };
    await script(open).runInNewContext({tools,text:o=>{opened=o}});
    assert.equal(opened.newThread,child);
    current=child;
    const receive=prompt.split("\n").find(l=>l.includes(" receive "));
    const doc=await tools.exec_command({cmd:receive});
    assert.equal(doc.exit_code,0,doc.stderr);
    assert.ok(doc.output.includes("上段总结"));
    assert.ok(doc.output.includes("codex://threads/"+old));
    assert.ok(doc.output.trim().endsWith(("原工作目录 "+root+"\n\n"+body).trim()));
    assert.equal(JSON.parse(helper(["status",child])).segment,2);
    const code=prompt.split("```js\n")[1].split("\n```")[0];
    const archive=script(code);
    await archive.runInNewContext({tools,text:o=>{outcome=o}});
    const expected=mode==="success"||split?"confirmed":"skipped";
    assert.equal(outcome.archive,expected);
    assert.equal(outcome.recorded,true);
    assert.equal(waits,1);
    const state=JSON.parse(helper(["status",old]));
    assert.equal(state.phase,"received");
    assert.equal(state.child,child);
    assert.equal(state.archive,expected);
    assert.notEqual((await tools.exec_command({cmd:receive})).exit_code,0);
    await assert.rejects(archive.runInNewContext({tools,text:()=>{}}),/无本次归档许可/);
    assert.equal(archives,mode==="success"||split?1:0);
    console.log("OK flow",mode);
  } finally {
    fs.rmSync(folder,{recursive:true,force:true});
  }
}
for (const mode of ["success","pause","change","new-turn","split","parallel"]) await flow(mode);
