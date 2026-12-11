import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import {performance} from "node:perf_hooks";
import {createRequire} from "node:module";
import {spawn} from "node:child_process";
import {setTimeout as delay} from "node:timers/promises";
import {createInterface} from "node:readline";
import {createHandler} from "./worker.mjs";

const fixtures = JSON.parse((await readFile(new URL("./fixtures.generated.json", import.meta.url), "utf8")).replace(/^\uFEFF/, ""));
const origin = "http://127.0.0.1:8791";
const now = Math.floor(Date.now() / 1000);
const pair = await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5", modulusLength:2048,
  publicExponent:new Uint8Array([1,0,1]), hash:"SHA-256"}, true, ["sign","verify"]);
const env = {FIXTURE_BENCHMARK:"true", FIXTURE_KID:"fixture-key", FIXTURE_ISSUER:"https://synthetic.invalid/",
  FIXTURE_USER:"fixture-owner", FIXTURE_CLIENT:"fixture-client",
  FIXTURE_PUBLIC_JWK:JSON.stringify(await crypto.subtle.exportKey("jwk", pair.publicKey))};
const claims = {iss:env.FIXTURE_ISSUER, sub:env.FIXTURE_USER, client_id:env.FIXTURE_CLIENT,
  aud:origin+"/mcp", scope:"garmin:read", exp:now+3600};
async function token(patch = {}) {
  const head = Buffer.from(JSON.stringify({alg:"RS256",typ:"at+jwt",kid:env.FIXTURE_KID})).toString("base64url");
  const payload = Buffer.from(JSON.stringify({...claims,...patch})).toString("base64url");
  const clear = head+"."+payload;
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", pair.privateKey, Buffer.from(clear));
  return clear+"."+Buffer.from(signature).toString("base64url");
}
const valid = await token();
const make = (method, params, bearer=valid) => new Request(origin+"/mcp", {method:"POST",
  headers:{Accept:"application/json, text/event-stream","Content-Type":"application/json",
    ...(bearer ? {Authorization:"Bearer "+bearer} : {})},
  body:JSON.stringify({jsonrpc:"2.0", id:1, method, params})});
const makeMetadata = () => new Request(origin+"/.well-known/oauth-protected-resource/mcp");
const definitions = [
  ["metadata", makeMetadata],
  ["missing-token", () => make("ping", {}, "")],
  ["OAuth + ping", () => make("ping", {})],
  ["MCP initialize", () => make("initialize", {protocolVersion:"2025-11-25"})],
  ["tools/list", () => make("tools/list", {})],
  ...fixtures.cases.map((item,i) => [`${item.name} #${i+1}`, () => make("tools/call",
    {name:item.name, arguments:item.arguments})]),
];

async function verify(call) {
  assert.equal((await call(makeMetadata())).status, 200);
  assert.equal((await call(make("ping", {}, ""))).status, 401);
  for (const patch of [{sub:"other-user"}, {client_id:"other-client"}, {exp:now-1}, {nbf:now+100},
      {iss:"https://other.invalid/"}, {aud:origin+"/other"}, {scope:"other:read"}]) {
    assert.equal((await call(make("ping", {}, await token(patch)))).status, 401);
  }
  const wrongSignature = valid.split(".");
  wrongSignature[2] = (wrongSignature[2][0] === "A" ? "B" : "A") + wrongSignature[2].slice(1);
  assert.equal((await call(make("ping", {}, wrongSignature.join(".")))).status, 401);
  assert.equal((await (await call(definitions[3][1]())).json()).result.protocolVersion, "2025-11-25");
  assert.deepEqual((await (await call(definitions[4][1]())).json()).result.tools, fixtures.tools);
  for (const item of fixtures.cases) {
    const response = await call(make("tools/call",{name:item.name,arguments:item.arguments}));
    assert.equal(response.status, 200);
    const result = (await response.json()).result;
    assert.deepEqual(result.structuredContent, item.expected);
    assert.deepEqual(JSON.parse(result.content[0].text), item.expected);
  }
  const read = async (name, args) => {
    const response = await call(make("tools/call", {name, arguments:args}));
    assert.equal(response.status, 200);
    return (await response.json()).result.structuredContent;
  };
  const date = "2026-11-03";
  const bounds = {start_date:date,end_date:date};
  const snapshot = await read("get_daily_snapshot",{calendar_date:date,include_provider_comparison:true});
  const listing = await read("list_activities",bounds);
  const details = await read("get_activity_details",{activity_id:"1",include_analysis:true,sample_limit:0});
  const summary = await read("get_training_summary",{...bounds,grouping:"week",include_estimated_load:true});
  const lap = details.analysis.lap_analysis.laps[0].recorded;
  assert.equal(lap.total_distance,3600);
  assert.equal(lap.total_timer_time,1200);
  for (const activity of [listing.activities[0],details.summary,snapshot.latest_activity_in_7_day_window]) {
    assert.equal(activity.distance,lap.total_distance);
    assert.equal(activity.duration,lap.total_timer_time);
  }
  assert.equal(snapshot.provider_comparison[0].preferred.value,lap.total_distance);
  const providerSleep = snapshot.provider_comparison.find(group=>group.preferred.metric==="sleep_score");
  assert.equal(providerSleep.preferred.value,snapshot.metrics.sleep[0].sleepScore);
  assert.equal(providerSleep.preferred.source,"Garmin fixture");
  assert.equal(providerSleep.conflict,true);
  assert.deepEqual(new Set(providerSleep.observations.map(row=>row.value)),new Set([82,84]));
  assert.equal(summary.periods[0].distance_metres,lap.total_distance);
  assert.equal(summary.periods[0].duration_seconds,lap.total_timer_time);
  assert.equal(summary.estimated_session_load.days[0].load_au,(lap.total_timer_time/60)*4);
  const absent = await read("list_activities",{start_date:"2026-11-04",end_date:"2026-11-04"});
  assert.deepEqual(absent.activities,[]);
  for (const [kind, metric, field] of [["sleep","sleep_score","sleepScore"],["hrv","hrv","lastNightAvg"]]) {
    const args = {kind,start_date:"2026-11-01",end_date:date};
    const history = await read("get_health_history",args);
    const {trends} = await read("get_health_history",{...args,include_trend:true});
    assert.equal(history.records.length,3);
    assert.equal(history.records.at(-1).date,date);
    assert.deepEqual(history.records.at(-1),snapshot.metrics[kind][0]);
    assert.equal(trends[metric].first.value,history.records[0][field]);
    assert.equal(trends[metric].last.value,history.records.at(-1)[field]);
    if (kind==="sleep") {
      for (const row of history.records) {
        assert.equal(row.sleepTimeSeconds,row.deepSleepSeconds+row.lightSleepSeconds+row.remSleepSeconds);
      }
    } else {
      const week = await read("get_health_history",{kind,start_date:"2026-10-28",end_date:date});
      assert.equal(week.records.at(-1).weeklyAvg,week.records.reduce((sum,row)=>sum+row.lastNightAvg,0)/7);
      assert.equal(trends[metric].last.unit,"ms");
    }
  }
  const largest = fixtures.cases[5];
  const request = make("tools/call",{name:largest.name,arguments:largest.arguments});
  request.headers.set("X-Fixture-Output","structured-only");
  const compact = await call(request);
  const body=await compact.text();
  const output=JSON.parse(body).result;
  assert.deepEqual(output.structuredContent,largest.expected);
  assert.deepEqual(output.content,[]);
  assert.ok(Buffer.byteLength(body)<40000);
  console.log(JSON.stringify({structuredOnlyBytes:Buffer.byteLength(body)}));
}

function stats(values) {
  values.sort((a,b)=>a-b);
  const round = n => Math.round(n * 1000)/1000;
  return [0.5,0.95,1].map(q => round(values[Math.ceil(q*values.length)-1]));
}
async function benchmark(label, makeRequest, cold) {
  const warmHandler = createHandler(fixtures);
  if (!cold) await (await warmHandler(make("ping",{}), env)).arrayBuffer();
  const cpu = [], wall = [];
  let bytes, failures = 0;
  const batchSize = 60;
  for (let i=0; i<21; i++) {
    const requests = Array.from({length:batchSize}, makeRequest);
    const before = process.cpuUsage();
    for (const req of requests) {
      const started = performance.now();
      const handler = cold ? createHandler(fixtures) : warmHandler;
      const response = await handler(req, env);
      bytes = (await response.arrayBuffer()).byteLength;
      wall.push(performance.now()-started);
      if (response.status !== (label === "missing-token" ? 401 : 200)) failures++;
    }
    const measured = process.cpuUsage(before);
    cpu.push((measured.user + measured.system)/1000/batchSize);
  }
  return {label, mode:cold?"fresh handler/key cache":"warm handler", cpu:stats(cpu),
          wall:stats(wall), bytes, failures};
}
const verifyHandler = createHandler(fixtures);
await verify(req => verifyHandler(req, env));
assert.equal((await verifyHandler(new Request("https://example.workers.dev/mcp"), env)).status, 404);
const candidateOrigin="https://garmin-native-isolated-benchmark.account.workers.dev";
const candidateEnv={...env,FIXTURE_ORIGIN:candidateOrigin,FIXTURE_BENCHMARK:"isolated"};
const candidateRequest=new Request(candidateOrigin+"/mcp",make("ping",{},
  await token({aud:candidateOrigin+"/mcp"})));
assert.equal((await verifyHandler(candidateRequest.clone(),env)).status,404);
assert.equal((await verifyHandler(candidateRequest,candidateEnv)).status,200);
const stagingOrigin="https://garmin-native-isolated-chatgpt.account.workers.dev";
const stagingIssuer="https://synthetic.eu.auth0.com/";
const digest=await crypto.subtle.digest("SHA-256",Buffer.from(env.FIXTURE_USER));
const stagingEnv={AUTH0_STAGING:"true",STAGING_ORIGIN:stagingOrigin,AUTH0_ISSUER:stagingIssuer,
  OAUTH_CLIENT_ID:"staging-client",OWNER_SUB_SHA256:Buffer.from(digest).toString("hex")};
let jwksReads=0;
const stagingHandler=createHandler(fixtures,undefined,undefined,async (url,options)=>{
  assert.equal(url,stagingIssuer+".well-known/jwks.json");
  assert.equal(options.redirect,"error");
  jwksReads++;
  return Response.json({keys:[{...JSON.parse(env.FIXTURE_PUBLIC_JWK),kid:env.FIXTURE_KID}]});
});
const stagingToken=patch=>token({iss:stagingIssuer,aud:stagingOrigin+"/mcp",
  client_id:stagingEnv.OAUTH_CLIENT_ID,...patch});
const stage=async (method,params,patch={})=>stagingHandler(new Request(stagingOrigin+"/mcp",
  make(method,params,await stagingToken(patch))),stagingEnv);
assert.equal((await stage("ping",{}, {sub:"other-user"})).status,401);
assert.equal((await stage("ping",{}, {client_id:"other-client"})).status,401);
assert.equal((await stage("ping",{}, {aud:origin+"/mcp"})).status,401);
assert.equal(jwksReads,0);
const discovered=(await (await stage("tools/list",{})).json()).result.tools;
assert.equal(discovered.length,5);
assert.deepEqual(discovered.find(tool=>tool.name==="get_health_history").inputSchema
  .properties.response_format.enum,["compatible","structured_only"]);
const history=fixtures.cases[5];
const compact=await stage("tools/call",{name:history.name,arguments:{
  ...history.arguments,response_format:"structured_only"}});
const structured=(await compact.json()).result;
assert.deepEqual(structured.content,[]);
assert.deepEqual(structured.structuredContent,history.expected);
assert.equal(jwksReads,1);
const productionOrigin = "https://garmin-synthetic-oauth.account.workers.dev";
const productionResource = productionOrigin + "/mcp";
const productionEnv = {MCP_RESOURCE:productionResource, AUTH0_ISSUER:stagingIssuer,
  OAUTH_CLIENT_ID:"production-client", OWNER_SUB_SHA256:stagingEnv.OWNER_SUB_SHA256};
const productionHandler = createHandler(fixtures, undefined, undefined,
  async () => Response.json({keys:[{...JSON.parse(env.FIXTURE_PUBLIC_JWK), kid:env.FIXTURE_KID}]}), true);
const metadata = await productionHandler(new Request(productionOrigin + "/.well-known/oauth-protected-resource/mcp"), productionEnv);
assert.equal(metadata.status, 200);
assert.deepEqual(await metadata.json(), {resource:productionResource,
  authorization_servers:[stagingIssuer], scopes_supported:["garmin:read"], bearer_methods_supported:["header"]});
const productionCall = async (method, params, claims = {}, config = productionEnv) => {
  const bearer = await token({iss:stagingIssuer, aud:productionResource,
    client_id:productionEnv.OAUTH_CLIENT_ID, ...claims});
  return productionHandler(new Request(productionResource, make(method, params, bearer)), config);
};
assert.equal((await productionHandler(make("ping"), env)).status, 404);
assert.equal((await productionCall("ping", {}, {}, {...productionEnv, MCP_RESOURCE:stagingOrigin+"/mcp"})).status, 404);
assert.equal((await productionCall("ping", {}, {aud:stagingOrigin+"/mcp"})).status, 401);
assert.equal((await productionCall("ping", {}, {sub:"other-user"})).status, 401);
assert.equal((await productionCall("ping", {}, {client_id:stagingEnv.OAUTH_CLIENT_ID})).status, 401);
assert.equal((await productionHandler(new Request(productionResource, make("ping", {}, "")), productionEnv)).status, 401);
assert.equal((await (await productionCall("tools/list", {})).json()).result.tools.length, 5);
for (const testCase of fixtures.cases) {
  const response = await productionCall("tools/call", {name:testCase.name, arguments:testCase.arguments});
  assert.equal(response.status, 200);
  const {result} = await response.json();
  assert.deepEqual(result.structuredContent, testCase.expected, testCase.name);
  assert.deepEqual(JSON.parse(result.content[0].text), testCase.expected, testCase.name);
}
console.log("Production binding and synthetic tool parity assertions passed");
console.log("Auth0-shaped staging: signature, subject/client pins, metadata and structured-only assertions passed");
console.log(JSON.stringify({fixtureParity:fixtures.cases.length, tools:fixtures.tools.length,
                            negativeAuthCases:9}));
if (process.argv.includes("--workerd")) {
  const require = createRequire(process.env.WRANGLER_PACKAGE ??
    new URL("../package.json", import.meta.url));
  const wrangler = require.resolve("wrangler/package.json").replace(/package\.json$/, "bin/wrangler.js");
  const child = spawn(process.execPath, [wrangler,"dev","--local","--config","wrangler.toml",
    ...Object.entries(env).flatMap(([key, value]) => ["--var",key+":"+value])], {
    cwd:fileURLToPath(new URL(".", import.meta.url)),
    env:{...process.env, WRANGLER_SEND_METRICS:"false", CI:"true"}, stdio:["ignore","pipe","pipe"]});
  let output = "";
  child.stdout.on("data", b => {output += b;});
  child.stderr.on("data", b => {output += b;});
  try {
    let ready = false;
    for (let i=0; i<60 && child.exitCode === null; i++) {
      try { ready = (await fetch(makeMetadata())).ok; } catch {}
      if (ready) break;
      await delay(500);
    }
    assert.ok(ready, output);
    await verify(req => fetch(req));
    console.log("Local workerd HTTP: synthetic parity and authorization passed");
  } finally {
    child.kill();
    child.stdout.destroy();
    child.stderr.destroy();
  }
}
if (process.argv.includes("--compare-python")) {
  const child=spawn(process.env.GARMIN_BENCH_PYTHON ?? "python",
    [fileURLToPath(new URL("./fixtures.py",import.meta.url)),"--oracle"],
    {stdio:["pipe","pipe","inherit"]});
  const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  const hostCpu = () => {const c=process.cpuUsage();return (c.user+c.system)/1000;};
  let pythonCpu=0;
  const invoke=async (name,args) => {
    child.stdin.write(JSON.stringify({name,arguments:args})+"\n");
    const line=await lines.next();
    if(line.done) throw new Error("Python reference process exited.");
    const response=JSON.parse(line.value);
    pythonCpu+=response.cpuMs;
    return response.value;
  };
  try {
    const modes=[["native",createHandler(fixtures)],["python via IPC",createHandler(fixtures,undefined,invoke)]];
    for(const [mode,handler] of modes) {
      await (await handler(make("ping",{}),env)).arrayBuffer();
      for(const i of [1,3,5,11,13]){
        const item=fixtures.cases[i], cpu=[], wall=[];
        let bytes, failures=0;
        for(let batch=0;batch<11;batch++){
          const requests=Array.from({length:20},()=>make("tools/call",{name:item.name,arguments:item.arguments}));
          const before=hostCpu(); pythonCpu=0;
          for(const request of requests){
            const start=performance.now();
            const response=await handler(request,env);
            const body=await response.text();
            bytes=Buffer.byteLength(body);
            failures+=Number(response.status!==200||JSON.parse(body).result?.isError===true);
            wall.push(performance.now()-start);
          }
          cpu.push((hostCpu()-before+pythonCpu)/requests.length);
        }
        console.log(JSON.stringify({mode,name:item.name,cpuBatchMs:stats(cpu),wallMs:stats(wall),bytes,failures}));
        assert.equal(failures,0);
      }
    }
  } finally {
    child.stdin.end();
    child.kill();
  }
}
if (!process.argv.includes("--verify-only")) {
  for (const [label, request] of definitions) {
    console.log(JSON.stringify(await benchmark(label, request, true)));
    console.log(JSON.stringify(await benchmark(label, request, false)));
  }
}
