const source = "Synthetic demo data";
export const dayMs = 86400000;
export const iso = time => new Date(time).toISOString().slice(0,10);
const utc = time => new Date(time).toISOString().replace(".000Z","+00:00");
export function date(value) {
  if(typeof value!=="string" || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error("Invalid date.");
  const time=Date.parse(value+"T00:00:00Z");
  if(!Number.isFinite(time) || iso(time)!==value) throw new Error("Invalid date.");
  return time;
}
export function range(start,end,max) {
  const a=date(start), b=date(end);
  if(b<a || (b-a)/dayMs>max) throw new Error("Invalid date range.");
  return [a,b];
}
export function integer(value,min,max) {
  if(!Number.isInteger(value)||value<min||value>max) throw new Error("Invalid numeric input.");
  return value;
}
export function flag(a,key) {
  if(Object.hasOwn(a,key)&&typeof a[key]!=="boolean") throw new Error("Expected boolean.");
  return a[key]===true;
}
const activityDay = row => row.startTimeLocal.slice(0,10);
const activitiesIn = (data, a, b) => data.activities.filter(row => a <= activityDay(row) && activityDay(row) <= b);
const activitySummary = ({id, ...row}) => row;
const dates = (a,b) => [...new Set([a,a+Math.floor((b-a)/dayMs/2)*dayMs,b])];
const sample = (metric,unit,value,time,extra={}) => ({subject:"synthetic-subject",event_id:"demo-1",metric,
  time:utc(time),value,unit,source:"Garmin fixture",method:"recorded",synthetic:true,...extra});
function daily(kind,time,data) {
  const cycle = data.healthCycleDays;
  const dayOffset = (time-Date.parse(data.healthOrigin))/dayMs;
  const step = ((dayOffset % cycle) + cycle) % cycle;
  const day = iso(time);
  switch (kind) {
    case "sleep": {
      const deepSleepSeconds = 4200 + step*60;
      const remSleepSeconds = 6000 + step*60;
      const lightSleepSeconds = 17400 + step*60;
      return {date:day, deepSleepSeconds, remSleepSeconds, lightSleepSeconds,
        sleepTimeSeconds:deepSleepSeconds+remSleepSeconds+lightSleepSeconds, sleepScore:82+step};
    }
    case "hrv":
      return {date:day,lastNightAvg:50+step,weeklyAvg:50+(cycle-1)/2};
    case "daily":
      return {date:day,movement:{steps:{value:6000}},heartRate:{restingValue:60},
        stress:{avgLevel:24+step},bodyBattery:{endOfDayValue:62+step}};
    case "vo2max":
      return {date:day,garmin_bucket:"generic",vo2MaxValue:45+step};
    default:
      throw new Error("Unsupported health kind.");
  }
}

function trends(kind,days,data) {
  const rows = days.map(day => daily(kind,day,data));
  return Object.fromEntries(Object.entries(data.trendFields[kind]).map(([metric,[unit,...path]]) => {
    const values = rows.map(row => path.reduce((value,key) => value[key], row));
    const first = values[0], last = values.at(-1);
    return [metric,{measurement_kind:"calculated",observations:days.length,
      change:days.length>1?last-first:null,min:Math.min(...values),max:Math.max(...values),
      first:sample(metric,unit,first,days[0]),last:sample(metric,unit,last,days.at(-1))}];
  }));
}

const total = (rows,key) => rows.length ? rows.reduce((sum,row) => sum+row[key], 0) : null;
const period = (d,rows) => ({period_start:d,activity_count:rows.length,activity_types:rows.length?{walking:rows.length}:{},
  distance_metres:total(rows,"distance"),duration_seconds:total(rows,"duration"),
  running_pace_seconds_per_km:null,running_pace_sample_count:0,
  missing:{distance:0,duration:0,activity_type:0,running_pace:0}});
function training(a,data) {
  const [first,last]=range(a.start_date,a.end_date,365);
  if(!["week","month","year"].includes(a.grouping)) throw new Error("Invalid grouping.");
  const rows = activitiesIn(data,a.start_date,a.end_date).reverse();
  const groups = new Map();
  for (const row of rows) {
    const day = activityDay(row), time = date(day);
    const start = a.grouping==="week"?iso(time-((new Date(time).getUTCDay()+6)%7)*dayMs):
      a.grouping==="month"?day.slice(0,7)+"-01":day.slice(0,4)+"-01-01";
    if (!groups.has(start)) groups.set(start,[]);
    groups.get(start).push(row);
  }
  const out={source,grouping:a.grouping,periods:[...groups].map(([day,items])=>period(day,items)),undated_activity_count:0,
    pace_method:"Recorded running duration divided by distance for paired positive readings."};
  if(Object.hasOwn(a,"compare_to")){
    const ref=a.compare_to;
    if(!ref||typeof ref!=="object"||Object.keys(ref).length!==2) throw new Error("Invalid comparison.");
    const [r,s]=range(ref.start_date,ref.end_date,365);
    if(last-first!==s-r) throw new Error("Comparison requires equal-length ranges.");
    const current = {...period(a.start_date,rows),period_end:a.end_date};
    const reference = {...period(ref.start_date,activitiesIn(data,ref.start_date,ref.end_date)),period_end:ref.end_date};
    const current_minus_reference = {}, percentage_change = {}, availability = {};
    for (const key of ["activity_count","distance_metres","duration_seconds","running_pace_seconds_per_km"]) {
      const left = current[key], right = reference[key];
      const missing = left === null || right === null;
      current_minus_reference[key] = missing ? null : left-right;
      percentage_change[key] = missing || !right ? null : Math.round(100000*(left-right)/right)/1000;
      availability[key] = missing ? "missing_inputs" : right ? "available" : "zero_reference";
    }
    out.comparison={current,reference,current_minus_reference,percentage_change,availability,
      method:"Calculated from recorded activity summaries. Missing inputs suppress the affected delta. A negative pace delta means faster running.",
      provenance:{input_source:source,input_kind:"synthetic_fixture",output_kind:"calculated",
        units:{distance_metres:"m",duration_seconds:"s",running_pace_seconds_per_km:"s/km",percentage_change:"%"}}};
  }
  if(flag(a,"include_estimated_load")) out.estimated_session_load={measurement_kind:"estimated",
    time_basis:"UTC date of recorded session",days:rows.map(row=>
      ({date:activityDay(row),load_au:row.duration/60*data.sessionRpe,sessions:1,input_sources:["Garmin fixture"]}))};
  return out;
}

function analyze(data,offset,limit,reference) {
  const records=data.fitRows, lap=data.fitLaps[0], start=Date.parse(data.activities[0].startTimeLocal.replace(" ","T")+"Z");
  const bounds=[130,145,160], zone=[0,0,0,0], halves=[[0,0,0],[0,0,0]];
  const elapsed=records.at(-1)[0]-records[0][0], midpoint=elapsed/2;
  for(let i=0;i+1<records.length;i++){
    const [t,hr,speed]=records[i], duration=records[i+1][0]-t;
    if(duration>10 || hr<=0) continue;
    zone[bounds.filter(boundary=>hr>=boundary).length]+=duration;
    if(speed<=0) continue;
    const early=Math.max(0,Math.min(duration,midpoint-(t-records[0][0])));
    for(const [index,covered] of [early,duration-early].entries()){
      halves[index][0]+=covered; halves[index][1]+=speed*covered; halves[index][2]+=hr*covered;
    }
  }
  const coverage=halves.map(row=>row[0]);
  const [early,late]=halves.map(row=>row[1]/row[2]);
  const heart_rate_drift_pct=elapsed>=1200&&coverage.every(value=>value>=midpoint*.8)
    ?100*(1-late/early):null;
  const page=records.slice(offset,offset+limit);
  const input_source="Synthetic FIT projection";
  const out={source,activity_id:"1",provenance:{input_source,synthetic:true,heart_rate_and_pace_kind:"calculated"},
    heart_rate_samples:page.map(([t,bpm,speed_m_s])=>({timestamp:utc(start+t*1000),bpm,speed_m_s})),
    sample_page:{offset,limit,total:records.length,next_offset:limit&&offset+page.length<records.length?offset+page.length:null},
    heart_rate_analysis:{measurement_kind:"calculated",zone_lower_bounds_bpm:bounds,seconds_by_zone:zone,
      paired_seconds_by_half:coverage,elapsed_seconds:elapsed,heart_rate_drift_pct},
    lap_analysis:{input_source,laps:[{lap:1,recorded:lap,pace_seconds_per_km:lap.total_timer_time*1000/lap.total_distance}],
      pace_kind:"calculated",pace_time_basis:"FIT lap timer time"}};
  if(reference) {
    const summary = data.activities.find(row => row.id === reference);
    const other=reference==="1"?lap:{total_distance:summary.distance,total_timer_time:summary.duration};
    out.comparison={reference_activity_id:reference,reference_source:reference==="1"?input_source:"Synthetic reference workout",
      measurement_kind:"calculated",lap_totals:Object.fromEntries(
        ["total_distance","total_timer_time","total_ascent","total_descent"].map(key=>{
          const first=lap[key]??null,second=other[key]??null;
          return [key,{first,second,first_minus_second:first===null||second===null?null:first-second}];
        }))};
  }
  return out;
}

export function calculate(name,a,data) {
  if(name==="list_activities"){
    range(a.start_date,a.end_date,366);
    const limit=integer(Object.hasOwn(a,"limit")?a.limit:20,1,50);
    const offset=integer(Object.hasOwn(a,"offset")?a.offset:0,0,10000);
    const rows = activitiesIn(data,a.start_date,a.end_date).slice(offset,offset+limit).map(activitySummary);
    return {source,activities:rows,offset,limit,next_offset:rows.length===limit&&offset+limit<=10000?offset+limit:null,
      pagination_note:"A full page may have more results. Narrow the dates if the offset cap is reached."};
  }
  if(name==="get_activity_details"){
    if(typeof a.activity_id!=="string"||!/^[1-9][0-9]{0,18}$/.test(a.activity_id)||
      BigInt(a.activity_id)>9223372036854775807n) throw new Error("Invalid activity ID.");
    const found=data.activities.find(row=>row.id===a.activity_id);
    const enabled=flag(a,"include_analysis"), workout=flag(a,"include_workout");
    if(!enabled&&["sample_limit","sample_offset","compare_activity_id"].some(key=>Object.hasOwn(a,key))) throw new Error("Enable analysis.");
    if(Object.hasOwn(a,"compare_activity_id")&&!["1","2"].includes(a.compare_activity_id)) throw new Error("Invalid reference ID.");
    const out={source,activity_id:a.activity_id,units:data.units,summary:found?{distance:found.distance,duration:found.duration}:{},
      status:found?"available":"no_demo_record"};
    if(workout) out.recorded_workouts=[];
    if(enabled){
      if(a.activity_id!=="1") throw new Error("No detailed telemetry.");
      const offset=integer(Object.hasOwn(a,"sample_offset")?a.sample_offset:0,0,121);
      const limit=integer(Object.hasOwn(a,"sample_limit")?a.sample_limit:30,0,121);
      out.analysis=analyze(data,offset,limit,a.compare_activity_id);
    }
    return out;
  }
  if(name==="get_health_history"){
    const [first,last]=range(a.start_date,a.end_date,89);
    if(typeof a.kind!=="string" || !Object.hasOwn(data.trendFields,a.kind)) throw new Error("Unsupported health kind.");
    if(flag(a,"include_trend")) return {source,metric:a.kind,sampling:"Up to three synthetic dates",trends:trends(a.kind,dates(first,last),data)};
    const records=Array.from({length:(last-first)/dayMs+1},(_,i)=>daily(a.kind,first+i*dayMs,data));
    return {source,metric:a.kind,records,units:data.units};
  }
  if(name==="get_training_summary") return training(a,data);
  if(name==="get_daily_snapshot"){
    const instant=date(a.calendar_date), detail=Object.hasOwn(a,"detail")?a.detail:"compact";
    if(instant<date("0001-01-08")||!["compact","expanded"].includes(detail)) throw new Error("Invalid snapshot options.");
    const kinds=detail==="compact"?["sleep","daily","hrv"]:["sleep","daily","hrv","vo2max"];
    const recent = activitiesIn(data,iso(instant-6*dayMs),a.calendar_date)[0];
    const out={source,date:a.calendar_date,date_basis:"Garmin calendar date",latest_activity_in_7_day_window:recent?activitySummary(recent):null,
      unavailable_from_api:["coach_calendar","active_coach_plan","training_readiness","training_status","recovery_time","acute_load","training_load_focus"],
      metrics:Object.fromEntries(kinds.map(kind=>[kind,[daily(kind,instant,data)]])),missing_metrics:[],units:data.units};
    if(flag(a,"include_provider_comparison")){
      const first=sample("distance","m",data.activities[0].distance,instant);
      const second=sample("distance","m",3595,instant,{source:"Fitness AI fixture",method:"estimated"});
      const sleep=sample("sleep_score","points",out.metrics.sleep[0].sleepScore,instant);
      const partnerSleep=sample("sleep_score","points",82,instant,{source:"Fitness AI fixture"});
      out.provider_comparison=a.calendar_date===activityDay(data.activities[0])?
        [{preferred:first,observations:[first,second],conflict:first.value!==second.value},
          {preferred:sleep,observations:[partnerSleep,sleep],conflict:partnerSleep.value!==sleep.value}]:[];
    }
    return out;
  }
  throw new Error("Unknown tool.");
}
