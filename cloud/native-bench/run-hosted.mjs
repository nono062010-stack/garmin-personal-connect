import assert from "node:assert/strict";
import {readFile, writeFile, unlink} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import {createRequire} from "node:module";
import {spawn} from "node:child_process";
import {setTimeout as delay} from "node:timers/promises";

const origin = process.env.GARMIN_FIXTURE_ORIGIN;
assert.match(origin ?? "", /^https:\/\/garmin-native-isolated-benchmark\.[a-z0-9-]+\.workers\.dev$/);
const coldCase=process.env.GARMIN_COLD_CASE;
if(coldCase!==undefined) assert.ok(["3","11","13"].includes(coldCase));
const directory=fileURLToPath(new URL(".",import.meta.url));
const require=createRequire(process.env.WRANGLER_PACKAGE ?? new URL("../package.json",import.meta.url));
const wrangler=require.resolve("wrangler/package.json").replace(/package\.json$/,"bin/wrangler.js");
const spec=JSON.parse((await readFile(new URL("./fixtures.generated.json",import.meta.url),"utf8")).replace(/^\uFEFF/,""));
const now=Math.floor(Date.now()/1000), enc=new TextEncoder();
const pair=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,
  publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]);
const fixture={FIXTURE_BENCHMARK:"isolated",FIXTURE_ORIGIN:origin,FIXTURE_KID:"performance-fixture",
  FIXTURE_ISSUER:"https://synthetic.invalid/",FIXTURE_CLIENT:"isolated-benchmark-client",
  FIXTURE_USER:"isolated-benchmark-owner",
  FIXTURE_PUBLIC_JWK:JSON.stringify(await crypto.subtle.exportKey("jwk",pair.publicKey))};
const claims={iss:fixture.FIXTURE_ISSUER,sub:fixture.FIXTURE_USER,client_id:fixture.FIXTURE_CLIENT,
  aud:origin+"/mcp",scope:"garmin:read",exp:now+1800};
async function signed(patch={}){
  const b64=o=>Buffer.from(JSON.stringify(o)).toString("base64url");
  const clear=b64({alg:"RS256",typ:"at+jwt",kid:fixture.FIXTURE_KID})+"."+b64({...claims,...patch});
  const bytes=await crypto.subtle.sign("RSASSA-PKCS1-v1_5",pair.privateKey,enc.encode(clear));
  return clear+"."+Buffer.from(bytes).toString("base64url");
}
const valid=await signed();
const runTag=crypto.randomUUID().slice(0,8);
const childEnv={...process.env,WRANGLER_SEND_METRICS:"false",CI:"true"};
function launch(args){return spawn(process.execPath,[wrangler,...args],{cwd:directory,env:childEnv,stdio:["ignore","pipe","pipe"]});}
async function cli(args){
  const p=launch(args);
  let output="";
  p.stdout.on("data",b=>output+=b);p.stderr.on("data",b=>output+=b);
  const code=await new Promise((resolve,reject)=>{p.once("error",reject);p.once("close",resolve);});
  if(code!==0)throw new Error(output.split("\n").filter(x=>!/FIXTURE_|Bearer|token/i.test(x)).slice(-15).join("\n"));
  return output;
}
const uploaded=new URL("./wrangler.fixture-active.toml",import.meta.url);
const cfg=(await readFile(new URL("./wrangler.candidate.toml",import.meta.url),"utf8")).replace("workers_dev = false","workers_dev = true");
await writeFile(uploaded,cfg,"utf8");
let tail;
try{
  const report=await cli(["deploy","--config",fileURLToPath(uploaded),
    ...Object.entries(fixture).flatMap(([key,value])=>["--var",key+":"+value])]);
  console.log(JSON.stringify({deployment:report.match(/Current Version ID:\s*([\w-]+)/)?.[1],
    startupMs:Number(report.match(/Worker Startup Time:\s*(\d+) ms/)?.[1]??0),origin}));
  const traces=new Map(), calls=[];
  tail=launch(["tail","garmin-native-isolated-benchmark","--config",fileURLToPath(uploaded),"--format","json",
    "--header","X-Garmin-Bench:"+runTag]);
  let buffer="", block="",connected=false;
  tail.stdout.setEncoding("utf8");
  tail.stdout.on("data",part=>{
    buffer+=part;
    const lines=buffer.split(/\r?\n/);
    buffer=lines.pop();
    for(const line of lines){
      if(line.includes("Connected")) connected=true;
      if(line.startsWith("{")||block){
        block+=line;
        if(line==="}"){
          try{
            const event=JSON.parse(block);
            const id=new URL(event.event.request.url).searchParams.get("bench");
            if(id?.startsWith(runTag+"-")) traces.set(id,{cpu:event.cpuTime,wall:event.wallTime,
              status:event.event.response?.status,outcome:event.outcome});
          }catch{}
          block="";
        }
      }
    }
  });
  tail.stderr.on("data",part=>{if(String(part).includes("Connected"))connected=true;});
  for(let i=0;i<50&&!connected;i++) await delay(200);
  async function invoke(label,method,params,{token=valid,expect=200,compact=false,expected=null}={}){
    const id=runTag+"-"+calls.length;
    const path=method==="metadata"?"/.well-known/oauth-protected-resource/mcp":"/mcp";
    const headers={Accept:"application/json, text/event-stream","Content-Type":"application/json",
      "X-Garmin-Bench":runTag};
    if(token)headers.Authorization="Bearer "+token;
    if(compact)headers["X-Fixture-Output"]="structured-only";
    const start=performance.now();
    const response=await fetch(origin+path+"?bench="+id,{method:method==="metadata"?"GET":"POST",headers,
      ...(method==="metadata"?{}:{body:JSON.stringify({jsonrpc:"2.0",id:1,method,params})})});
    const body=await response.text();
    const wall=performance.now()-start;
    const entry={id,label,status:response.status,isolate:response.headers.get("X-Fixture-Isolate-State"),
      wall,bytes:Buffer.byteLength(body),pass:response.status===expect};
    if(expected&&entry.pass){
      try{
        const result=JSON.parse(body).result;
        assert.deepEqual(result.structuredContent,expected);
        if(compact)assert.deepEqual(result.content,[]);else assert.deepEqual(JSON.parse(result.content[0].text),expected);
      }catch{entry.pass=false;}
    }
    calls.push(entry);
    await delay(350);
  }
  // A fresh deployment is used only for an explicitly requested cold case.
  const sleep=spec.cases[5];
  if(coldCase!==undefined){
    const item=spec.cases[Number(coldCase)];
    await invoke(item.name,"tools/call",{name:item.name,arguments:item.arguments},{expected:item.expected});
  }else{
  await invoke("large sleep","tools/call",{name:sleep.name,arguments:sleep.arguments},{expected:sleep.expected});
  for(let repeat=0;repeat<5;repeat++){
    for(const i of [0,1,2,3,4,5,10,11,12,13]){
      const item=spec.cases[i];
      const label=item.name+" "+([0,2,4,10,12].includes(i)?"representative":"maximum");
      await invoke(label,"tools/call",{name:item.name,arguments:item.arguments},{expected:item.expected});
    }
    await invoke("large sleep structured-only","tools/call",{name:sleep.name,arguments:sleep.arguments},
      {compact:true,expected:sleep.expected});
  }
  await invoke("metadata","metadata",null,{token:""});
  await invoke("no token","ping",{}, {token:"",expect:401});
  await invoke("initialize","initialize",{protocolVersion:"2025-11-25"});
  await invoke("OAuth + ping","ping",{});
  for(const patch of [{sub:"other-user"},{client_id:"other-client"},{exp:now-1},{nbf:now+100},
      {iss:"https://other.invalid/"},{aud:origin+"/other"},{scope:"other:read"}]){
    await invoke("invalid signed token","ping",{}, {token:await signed(patch),expect:401});
  }
  const wrong=valid.split(".");
  wrong[2]=(wrong[2][0]==="A"?"B":"A")+wrong[2].slice(1);
  await invoke("invalid signature","ping",{}, {token:wrong.join("."),expect:401});
  }
  for(let i=0;i<50&&traces.size<calls.length;i++)await delay(200);
  const stats=values=>{
    if(!values.length)return null;
    values.sort((a,b)=>a-b);
    return [.5,.95,1].map(q=>Math.round(values[Math.ceil(q*values.length)-1]*1000)/1000);
  };
  const total=calls.map(c=>({...c,trace:traces.get(c.id)??null}));
  const grouped=new Map();
  for(const call of total){
    const key=call.label+" / "+call.isolate;
    if(!grouped.has(key))grouped.set(key,[]);
    grouped.get(key).push(call);
  }
  console.log(JSON.stringify({requests:total.length,traceCount:traces.size,tailExitCode:tail.exitCode,
    failures:total.filter(c=>!c.pass).length,groups:[...grouped].map(([name,rows])=>({
      name,count:rows.length,traceCount:rows.filter(r=>r.trace).length,
      cpu:stats(rows.flatMap(r=>Number.isFinite(r.trace?.cpu)?[r.trace.cpu]:[])),
      workerWall:stats(rows.flatMap(r=>Number.isFinite(r.trace?.wall)?[r.trace.wall]:[])),
      clientWall:stats(rows.map(r=>r.wall)),bytes:Math.max(...rows.map(r=>r.bytes)),
      failures:rows.filter(r=>!r.pass).length
    }))}));
  assert.ok(total.every(c=>c.pass),"A hosted check failed");
}finally{
  if(tail){tail.kill();tail.stdout.destroy();tail.stderr.destroy();}
  await unlink(uploaded).catch(()=>{});
}
