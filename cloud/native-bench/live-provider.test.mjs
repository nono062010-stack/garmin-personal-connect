import assert from "node:assert/strict";
import {test} from "node:test";
import {readFile} from "node:fs/promises";
import {createHandler} from "./worker.mjs";
import {createLiveProvider} from "./live-provider.mjs";

const fixtures=JSON.parse(await readFile(new URL("./runtime.generated.json",import.meta.url),"utf8"));
const first="2026-11-03", previous="2026-10-27";
const now=Date.parse(first+"T20:00:00Z");
const dates={start_date:first,end_date:first};
const issuer="https://synthetic.eu.auth0.com/";
const resource="https://garmin-synthetic-oauth.test.workers.dev/mcp";
const key="fixture-garmin-key";
const json=(value)=>Buffer.from(JSON.stringify(value)).toString("base64url");
const accessToken="header."+json({exp:now/1000+7200})+".signature";
const pair=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,
  publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]);
const publicKey={...await crypto.subtle.exportKey("jwk",pair.publicKey),kid:"test"};
const env={MCP_RESOURCE:resource,AUTH0_ISSUER:issuer,OAUTH_CLIENT_ID:"fixture-client",
  OWNER_SUB_SHA256:Buffer.from(await crypto.subtle.digest("SHA-256",Buffer.from("fixture-owner"))).toString("hex"),
  GARMIN_LIVE_MODE:"true",GARMIN_PERSONAL_API_KEY:key};
async function bearer(patch={}) {
  const value=json({alg:"RS256",typ:"at+jwt",kid:"test"})+"."+json({iss:issuer,aud:resource,
    sub:"fixture-owner",client_id:env.OAUTH_CLIENT_ID,scope:"garmin:read",exp:now/1000+7200,...patch});
  return "Bearer "+value+"."+Buffer.from(await crypto.subtle.sign("RSASSA-PKCS1-v1_5",pair.privateKey,
    Buffer.from(value))).toString("base64url");
}
const allowed=await bearer();
const make=(method,params,authorization=allowed)=>new Request(resource,{method:"POST",
  headers:{Authorization:authorization,Accept:"application/json, text/event-stream","Content-Type":"application/json"},
  body:JSON.stringify({jsonrpc:"2.0",id:1,method,params})});
const liveAccount=(request,clock=()=>now)=>createHandler(fixtures,clock,undefined,
  async url=>{assert.equal(url,issuer+".well-known/jwks.json");return Response.json({keys:[publicKey]});},
  createLiveProvider(request,clock));
const tool=(handle,name,args,bindings=env,authorization=allowed)=>handle(
  make("tools/call",{name,arguments:args},authorization),bindings);

function fakeGarmin() {
  const calls=[];
  const sample=(id,day,distance)=>({activityId:id,startTimeLocal:day+" 09:00:00",
    activityType:{typeKey:"running"},distance,duration:1200,startingLatitude:123,ownerDisplayName:"fixture owner"});
  const activity=sample(12345,first,3600), reference=sample(12346,previous,3300);
  const sleep={calendarDate:first,sleepTimeSeconds:27960,deepSleepSeconds:4320,lightSleepSeconds:17520,
    remSleepSeconds:6120,sleepScores:{overall:{value:84}},deviceSerialNumber:"fixture private"};
  async function request(value,options) {
    const url=new URL(value);
    calls.push({path:url.pathname,method:options.method,params:Object.fromEntries(url.searchParams)});
    assert.equal(url.origin,"https://personal.connectapi.garmin.com");
    assert.equal(options.redirect,"error");
    assert.equal(options.cache,"no-store");
    if (url.pathname==="/personalapitoken-service/personal-api/personal-api-key/token") {
      assert.equal(options.method,"POST");
      assert.equal(options.headers.Authorization,"ApiKey "+key);
      return new Response(accessToken);
    }
    assert.equal(options.method,"GET");
    assert.equal(options.headers.Authorization,"Bearer "+accessToken);
    if (url.pathname==="/activitylist-service/activities/search/activities") {
      return Response.json(url.searchParams.get("endDate")===first?[activity]:[reference]);
    }
    if (url.pathname.endsWith("/workouts")) return Response.json([{sport:"running",steps:[{stepIndex:1,durationValue:600}]}]);
    if (url.pathname==="/activity-service/activity/12345" || url.pathname==="/activity-service/activity/12346") {
      const row=url.pathname.endsWith("12345")?activity:reference;
      return Response.json({activityTypeDTO:row.activityType,summaryDTO:row,splitSummaries:[{distance:900,duration:300}]});
    }
    if (url.pathname==="/sleep-service/sleep/dailySleepSummariesByDate") return Response.json([
      {...sleep,calendarDate:"2026-10-01"},sleep]);
    if (url.pathname.startsWith("/hrv-service/hrv/daily/")) return Response.json({hrvSummaries:[
      {calendarDate:"2026-11-02",lastNightAvg:50,weeklyAvg:53},{calendarDate:first,lastNightAvg:52,weeklyAvg:53}]});
    if (url.pathname==="/usersummary-service/v2/dailysummaries") return Response.json({data:[
      {calendarDate:first,stress:{avgLevel:26},bodyBattery:{endOfDayValue:64}}]});
    if (url.pathname.startsWith("/metrics-service/metrics/maxmet/daily/")) return Response.json([
      {generic:{calendarDate:first,vo2MaxValue:47},cycling:{calendarDate:first,vo2MaxValue:44}}]);
    throw new Error("Unexpected fixture request");
  }
  return {calls,request};
}

test("authorized MCP calls project consistent records from Garmin-shaped fixtures",async()=>{
  const mock=fakeGarmin();
  const handle=liveAccount(mock.request);
  const invoke=async(name,args)=>{
    const response=await tool(handle,name,args);
    assert.equal(response.status,200);
    assert.match(response.headers.get("Cache-Control"),/no-store/);
    const {result}=await response.json();
    assert.equal(result.isError,undefined,result.content[0]?.text);
    assert.equal(result.structuredContent.provenance.mode,"live");
    assert.equal(result.structuredContent.provenance.retrieved_at,new Date(now).toISOString());
    assert.doesNotMatch(JSON.stringify(result),/fixture-garmin-key|fixture private|startingLatitude|ownerDisplayName/);
    return result;
  };
  const discovery=await (await handle(make("tools/list",{}),env)).json();
  assert.equal(discovery.result.tools.length,5);
  assert.equal(mock.calls.length,0);
  const list=(await invoke("list_activities",{...dates,limit:1})).structuredContent;
  const details=(await invoke("get_activity_details",{activity_id:"12345",include_analysis:true,
    include_workout:true,compare_activity_id:"12346"})).structuredContent;
  const sleep=(await invoke("get_health_history",{...dates,kind:"sleep"})).structuredContent;
  const compact=await invoke("get_health_history",{start_date:"2026-11-02",end_date:first,kind:"hrv",
    include_trend:true,response_format:"structured_only"});
  const training=(await invoke("get_training_summary",{...dates,grouping:"week",include_estimated_load:true,
    compare_to:{start_date:previous,end_date:previous}})).structuredContent;
  const snapshot=(await invoke("get_daily_snapshot",{calendar_date:first,detail:"expanded",
    include_provider_comparison:true})).structuredContent;
  assert.equal(mock.calls.filter(call=>call.method==="POST").length,1);
  for (const row of [list.activities[0],details.summary,snapshot.latest_activity_in_7_day_window]) {
    assert.equal(row.distance,3600);
    assert.equal(row.duration,1200);
  }
  assert.equal(list.activities[0].activity_id,"12345");
  assert.equal(details.analysis.comparison.metrics.distance.first_minus_second,300);
  assert.equal(details.analysis.lap_analysis.splits[0].distance,900);
  assert.equal(details.analysis.unavailable.heart_rate_drift,"requires_authorized_telemetry");
  assert.equal(details.recorded_workouts[0].steps[0].durationValue,600);
  assert.deepEqual(sleep.records,snapshot.metrics.sleep);
  assert.equal(sleep.records[0].sleepScore,84);
  assert.deepEqual(compact.content,[]);
  assert.equal(compact.structuredContent.trends.hrv.change,2);
  assert.equal(snapshot.metrics.hrv[0].lastNightAvg,52);
  assert.equal(snapshot.metrics.hrv[0].weeklyAvg,53);
  assert.deepEqual(snapshot.metrics.vo2max.map(row=>row.vo2MaxValue),[47,44]);
  assert.equal(training.periods[0].distance_metres,3600);
  assert.equal(training.periods[0].running_pace_seconds_per_km,333.333);
  assert.equal(training.comparison.current_minus_reference.distance_metres,300);
  assert.equal(training.estimated_session_load.availability,"missing_recorded_session_rpe");
  assert.equal(snapshot.provider_comparison_availability,"only_garmin_is_connected");
});

test("synthetic default and OAuth denial make no Garmin requests",async()=>{
  const mock=fakeGarmin();
  const handle=liveAccount(mock.request);
  for (const authorization of ["",await bearer({sub:"other"}),await bearer({client_id:"other"}),
    await bearer({aud:"https://other.invalid/mcp"})]) {
    assert.equal((await tool(handle,"list_activities",dates,env,authorization)).status,401);
  }
  const {result}=await (await tool(handle,"list_activities",dates,{...env,GARMIN_LIVE_MODE:"false"})).json();
  assert.equal(result.structuredContent.source,"Synthetic demo data");
  const missing=await tool(handle,"list_activities",dates,{...env,GARMIN_PERSONAL_API_KEY:undefined});
  assert.match((await missing.json()).result.content[0].text,/binding is unavailable/);
  const invalid=await tool(handle,"list_activities",{...dates,limit:51});
  assert.equal((await invalid.json()).result.isError,true);
  assert.equal(mock.calls.length,0);
});

test("bounded failures honor Retry-After, suppress upstream data and avoid retries",async()=>{
  const mock=fakeGarmin();
  let timestamp=now, reads=0;
  const handle=liveAccount(async (url,options)=>{
    if (options.method==="POST") return mock.request(url,options);
    reads++;
    if (reads===1) return new Response("fixture private",{status:429,headers:{"Retry-After":"120"}});
    return new Response("x".repeat(129*1024));
  },()=>timestamp);
  const result=async()=>(await (await tool(handle,"list_activities",dates)).json()).result;
  assert.match((await result()).content[0].text,/Retry after 120 seconds/);
  assert.match((await result()).content[0].text,/Retry after 120 seconds/);
  assert.equal(reads,1);
  timestamp+=120000;
  assert.match((await result()).content[0].text,/exceeded the size limit/);
  assert.equal(reads,2);
});
