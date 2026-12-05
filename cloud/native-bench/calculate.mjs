const source = "Synthetic demo data";
const dayMs = 86400000;
const iso = time => new Date(time).toISOString().slice(0,10);
const utc = time => new Date(time).toISOString().replace(".000Z","+00:00");
function date(value) {
  if(typeof value!=="string" || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error("Invalid date.");
  const time=Date.parse(value+"T00:00:00Z");
  if(!Number.isFinite(time) || iso(time)!==value) throw new Error("Invalid date.");
  return time;
}
function range(start,end,max) {
  const a=date(start), b=date(end);
  if(b<a || (b-a)/dayMs>max) throw new Error("Invalid date range.");
  return [a,b];
}
function integer(value,min,max) {
  if(!Number.isInteger(value)||value<min||value>max) throw new Error("Invalid numeric input.");
  return value;
}
function flag(a,key) {
  if(Object.hasOwn(a,key)&&typeof a[key]!=="boolean") throw new Error("Expected boolean.");
  return a[key]===true;
}
const activity = d => ({distance:2500,duration:1800,startTimeLocal:d+" 09:00:00",activityType:"walking"});
const dates = (a,b) => [...new Set([a,a+Math.floor((b-a)/dayMs/2)*dayMs,b])];
const sample = (metric,unit,value,time,extra={}) => ({subject:"synthetic-subject",event_id:"demo-1",metric,
  time:utc(time),value,unit,source:"Garmin fixture",method:"recorded",synthetic:true,...extra});
function daily(kind,d) {
  const samples={
    sleep:{sleepTimeSeconds:28800,sleepScore:82},
    daily:{movement:{steps:{value:6000}},heartRate:{restingValue:60}},
    hrv:{lastNightAvg:50,weeklyAvg:51},
    vo2max:{garmin_bucket:"generic",vo2MaxValue:45},
  };
  if(!Object.hasOwn(samples,kind)) throw new Error("Unsupported health kind.");
  return {date:d,...samples[kind]};
}

function trends(kind,days) {
  const fields={
    sleep:[["sleep_duration","s",27600,180],["sleep_score","points",82,1],
      ["deep_sleep","s",4200,60],["rem_sleep","s",6000,60],["light_sleep","s",17400,60]],
    hrv:[["hrv","ms",50,1]],daily:[["stress","points",24,1],["body_battery","points",62,1]],
    vo2max:[["vo2max","mL/kg/min",45,1]],
  };
  return Object.fromEntries(fields[kind].map(([metric,unit,base,step]) => {
    const last=base+step*(days.length-1);
    return [metric,{measurement_kind:"calculated",observations:days.length,
      change:days.length>1?last-base:null,min:base,max:last,
      first:sample(metric,unit,base,days[0]),last:sample(metric,unit,last,days.at(-1))}];
  }));
}

const period = d => ({period_start:d,activity_count:1,activity_types:{walking:1},distance_metres:2500,
  duration_seconds:1800,running_pace_seconds_per_km:null,running_pace_sample_count:0,
  missing:{distance:0,duration:0,activity_type:0,running_pace:0}});
function training(a) {
  const [first,last]=range(a.start_date,a.end_date,365);
  if(!["week","month","year"].includes(a.grouping)) throw new Error("Invalid grouping.");
  const start=a.grouping==="week"?iso(first-((new Date(first).getUTCDay()+6)%7)*dayMs):
    a.grouping==="month"?a.start_date.slice(0,7)+"-01":a.start_date.slice(0,4)+"-01-01";
  const out={source,grouping:a.grouping,periods:[period(start)],undated_activity_count:0,
    pace_method:"Recorded running duration divided by distance for paired positive readings."};
  if(Object.hasOwn(a,"compare_to")){
    const ref=a.compare_to;
    if(!ref||typeof ref!=="object"||Object.keys(ref).length!==2) throw new Error("Invalid comparison.");
    const [r,s]=range(ref.start_date,ref.end_date,365);
    if(last-first!==s-r) throw new Error("Comparison requires equal-length ranges.");
    const zero={activity_count:0,distance_metres:0,duration_seconds:0,running_pace_seconds_per_km:null};
    out.comparison={current:{...period(a.start_date),period_end:a.end_date},
      reference:{...period(ref.start_date),period_end:ref.end_date},current_minus_reference:zero,
      percentage_change:zero,availability:{activity_count:"available",distance_metres:"available",
        duration_seconds:"available",running_pace_seconds_per_km:"missing_inputs"},
      method:"Calculated from recorded activity summaries. Missing inputs suppress the affected delta. A negative pace delta means faster running.",
      provenance:{input_source:source,input_kind:"synthetic_fixture",output_kind:"calculated",
        units:{distance_metres:"m",duration_seconds:"s",running_pace_seconds_per_km:"s/km",percentage_change:"%"}}};
  }
  if(flag(a,"include_estimated_load")) out.estimated_session_load={measurement_kind:"estimated",
    time_basis:"UTC date of recorded session",days:[...new Set([a.start_date,a.end_date])].map(date=>
      ({date,load_au:30*4,sessions:1,input_sources:["Garmin fixture"]}))};
  return out;
}

function analyze(data,offset,limit,reference) {
  const records=data.fitRows, lap=data.fitLaps[0], start=Date.UTC(2026,10,3,9);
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
    const other=reference==="1"?lap:{total_distance:3300,total_timer_time:1200};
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
    return {source,activities:offset?[]:[activity(a.start_date)],offset,limit,next_offset:!offset&&limit===1?1:null,
      pagination_note:"A full page may have more results. Narrow the dates if the offset cap is reached."};
  }
  if(name==="get_activity_details"){
    if(typeof a.activity_id!=="string"||!/^[1-9][0-9]{0,18}$/.test(a.activity_id)||
      BigInt(a.activity_id)>9223372036854775807n) throw new Error("Invalid activity ID.");
    const found=a.activity_id==="1", enabled=flag(a,"include_analysis"), workout=flag(a,"include_workout");
    if(!enabled&&["sample_limit","sample_offset","compare_activity_id"].some(key=>Object.hasOwn(a,key))) throw new Error("Enable analysis.");
    if(Object.hasOwn(a,"compare_activity_id")&&!["1","2"].includes(a.compare_activity_id)) throw new Error("Invalid reference ID.");
    const out={source,activity_id:a.activity_id,units:data.units,summary:found?{distance:2500,duration:1800}:{},
      status:found?"available":"no_demo_record"};
    if(workout) out.recorded_workouts=[];
    if(enabled){
      if(!found) throw new Error("No detailed telemetry.");
      const offset=integer(Object.hasOwn(a,"sample_offset")?a.sample_offset:0,0,121);
      const limit=integer(Object.hasOwn(a,"sample_limit")?a.sample_limit:30,0,121);
      out.analysis=analyze(data,offset,limit,a.compare_activity_id);
    }
    return out;
  }
  if(name==="get_health_history"){
    const [first,last]=range(a.start_date,a.end_date,89);
    daily(a.kind,a.start_date);
    if(flag(a,"include_trend")) return {source,metric:a.kind,sampling:"Up to three synthetic dates",trends:trends(a.kind,dates(first,last))};
    const records=a.kind==="sleep"?Array.from({length:(last-first)/dayMs+1},(_,i)=>
      ({date:iso(first+i*dayMs),...data.sleepFields,sleepScore:83})):[daily(a.kind,a.start_date)];
    return {source,metric:a.kind,records,units:data.units};
  }
  if(name==="get_training_summary") return training(a);
  if(name==="get_daily_snapshot"){
    const instant=date(a.calendar_date), detail=Object.hasOwn(a,"detail")?a.detail:"compact";
    if(instant<date("0001-01-08")||!["compact","expanded"].includes(detail)) throw new Error("Invalid snapshot options.");
    const kinds=detail==="compact"?["sleep","daily","hrv"]:["sleep","daily","hrv","vo2max"];
    const out={source,date:a.calendar_date,date_basis:"Garmin calendar date",latest_activity_in_7_day_window:activity(a.calendar_date),
      unavailable_from_api:["coach_calendar","active_coach_plan","training_readiness","training_status","recovery_time","acute_load","training_load_focus"],
      metrics:Object.fromEntries(kinds.map(kind=>[kind,[daily(kind,a.calendar_date)]])),missing_metrics:[],units:data.units};
    if(flag(a,"include_provider_comparison")){
      const first=sample("distance","m",3.6*1000,instant);
      const second=sample("distance","m",3595,instant,{source:"Fitness AI fixture",method:"estimated"});
      const sleep=sample("sleep_score","points",82,instant,{source:"Fitness AI fixture"});
      out.provider_comparison=[{preferred:first,observations:[first,second],conflict:first.value!==second.value},
        {preferred:sleep,observations:[sleep],conflict:false}];
    }
    return out;
  }
  throw new Error("Unknown tool.");
}
