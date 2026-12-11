import {date, dayMs, flag, integer, iso, range} from "./calculate.mjs";

const origin = "https://personal.connectapi.garmin.com";
const exchangePath = "/personalapitoken-service/personal-api/personal-api-key/token";
const activitiesPath = "/activitylist-service/activities/search/activities";
const source = "Garmin Connect Personal API";
const decoder = new TextDecoder("utf-8",{fatal:true});
const pageSize = 25;
const trainingPages = 4;
const numeric = value => Number.isFinite(value) && Math.abs(value) < 1e15;
const label = value => typeof value === "string" && /^[a-zA-Z0-9_ -]{1,64}$/.test(value) ? value : null;
const round = value => Math.round(value * 1000) / 1000;
const object = value => value && typeof value === "object" && !Array.isArray(value);
const pick = (row, fields) => Object.fromEntries(fields.filter(field => numeric(row?.[field]))
  .map(field => [field,row[field]]));
const kinds = ["sleep","daily","hrv","vo2max"];
const dayOrder = (a,b) => a === b ? 0 : a < b ? -1 : 1;

export class GarminProviderError extends Error {}

function rows(value) {
  if (!Array.isArray(value) || value.length>400 || value.some(row => !object(row))) {
    throw new GarminProviderError("Garmin returned an unexpected record collection.");
  }
  return value;
}

function dateLabel(value) {
  try { return iso(date(value)); }
  catch { return null; }
}

function activityId(value) {
  const id = Number.isSafeInteger(value) ? String(value) : value;
  return typeof id === "string" && /^[1-9][0-9]{0,18}$/.test(id) && BigInt(id) <= 9223372036854775807n
    ? id : null;
}

function activity(row, fields) {
  const output = pick(row,fields);
  const stamp = row.startTimeLocal;
  const kind = object(row.activityType) ? row.activityType.typeKey : row.activityType;
  if (typeof stamp === "string" && /^\d{4}-\d\d-\d\d[ T](?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?$/.test(stamp)
      && dateLabel(stamp.slice(0,10))) output.startTimeLocal = stamp;
  if (typeof kind === "string" && /^[a-z][a-z0-9_]{0,49}$/.test(kind)) output.activityType = kind;
  const id = activityId(row.activityId);
  if (id) output.activity_id = id;
  return output;
}

async function readBounded(response, max) {
  if (Number(response.headers.get("Content-Length")) > max) {
    await response.body?.cancel();
    throw new GarminProviderError("Garmin response exceeded the size limit. Narrow the date range.");
  }
  if (!response.body) return "";
  const reader = response.body.getReader();
  const chunks = [];
  let length = 0;
  try {
    for (;;) {
      const {done,value} = await reader.read();
      if (done) break;
      if (length + value.length > max) {
        await reader.cancel();
        throw new GarminProviderError("Garmin response exceeded the size limit. Narrow the date range.");
      }
      chunks.push(value);
      length += value.length;
    }
  } finally {
    reader.releaseLock();
  }
  if (chunks.length <= 1) return chunks.length ? decoder.decode(chunks[0]) : "";
  const bytes = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk,offset);
    offset += chunk.length;
  }
  return decoder.decode(bytes);
}

function retryDelay(header, now) {
  if (header && /^\d+$/.test(header)) return Math.min(Number(header),Number.MAX_SAFE_INTEGER/1000);
  const stamp = Date.parse(header ?? "");
  return Number.isFinite(stamp) ? Math.max(0,Math.ceil((stamp-now)/1000)) : 60;
}

function expires(token, now) {
  if (!/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(token)) throw new Error();
  const encoded = token.split(".")[1].replaceAll("-","+").replaceAll("_","/");
  const exp = JSON.parse(atob(encoded)).exp;
  if (!Number.isSafeInteger(exp) || exp*1000 <= now) throw new Error();
  // Garmin validates this bearer. Its expiration is used only as a cache hint.
  return Math.min(exp*1000,now+86400000);
}

const pathForHealth = {
  sleep: () => "/sleep-service/sleep/dailySleepSummariesByDate",
  daily: () => "/usersummary-service/v2/dailysummaries",
  hrv: (first,last) => "/hrv-service/hrv/daily/"+first+"/"+last,
  vo2max: (first,last) => "/metrics-service/metrics/maxmet/daily/"+first+"/"+last,
};

function projectedHealth(kind, payload, fields) {
  if (Array.isArray(payload) && !payload.length) return [];
  const raw = kind === "daily" ? payload?.data : kind === "hrv" ? payload?.hrvSummaries : payload;
  const result = [];
  for (const row of rows(raw)) {
    if (kind === "vo2max") {
      for (const bucket of ["generic","cycling","rowing"]) {
        const record = row[bucket];
        const day = dateLabel(record?.calendarDate);
        const values = pick(record,["vo2MaxPreciseValue","vo2MaxValue"]);
        if (day && Object.keys(values).length) result.push({date:day,garmin_bucket:bucket,...values});
      }
      continue;
    }
    const day = dateLabel(row.calendarDate);
    if (!day) continue;
    const record = {date:day};
    if (kind === "sleep") {
      Object.assign(record,pick(row,fields.sleep));
      const score = row.sleepScores?.overall?.value;
      if (numeric(score)) record.sleepScore = score;
    } else if (kind === "hrv") {
      Object.assign(record,pick(row,["weeklyAvg","lastNightAvg","lastNight5MinHigh"]));
      const baseline = pick(row.baseline,["lowUpper","balancedLow","balancedUpper","markerValue"]);
      if (Object.keys(baseline).length) record.baseline = baseline;
      const status = label(row.status);
      if (status) record.status = status;
    } else {
      for (const [key,list] of Object.entries(fields.daily)) {
        const values = pick(row[key],list);
        if (Object.keys(values).length) record[key] = values;
      }
      const movement = {};
      for (const key of ["steps","floorsAscended","floorsDescended"]) {
        const values = pick(row.movement?.[key],["value","distanceInMeters"]);
        if (Object.keys(values).length) movement[key] = values;
      }
      if (Object.keys(movement).length) record.movement = movement;
    }
    if (Object.keys(record).length > 1) result.push(record);
  }
  return result;
}

function healthTrends(records, kind, fieldMap) {
  const buckets = kind === "vo2max" ? ["generic","cycling","rowing"] : [null];
  return Object.fromEntries(buckets.flatMap(bucket => Object.entries(fieldMap).map(([metric,[unit,...path]]) => {
    const observations = new Map();
    const conflicts = new Set();
    for (const row of records) {
      if (bucket && row.garmin_bucket !== bucket) continue;
      const value = path.reduce((item,key) => item?.[key],row);
      if (!numeric(value)) continue;
      if (observations.has(row.date) && observations.get(row.date) !== value) conflicts.add(row.date);
      observations.set(row.date,value);
    }
    for (const day of conflicts) observations.delete(day);
    const ordered = [...observations].sort(([a],[b])=>dayOrder(a,b));
    const values = ordered.map(([,value])=>value);
    const point = entry => entry ? {date:entry[0],value:entry[1],source,measurement_kind:"recorded"} : null;
    return [bucket ? metric+"_"+bucket : metric,{unit,measurement_kind:"calculated",
      observations:ordered.length,conflicting_dates:conflicts.size,first:point(ordered[0]),
      last:point(ordered.at(-1)),change:values.length>1?round(values.at(-1)-values[0]):null,
      min:values.length?Math.min(...values):null,max:values.length?Math.max(...values):null}];
  })));
}

function summarize(start, items) {
  const types = new Map();
  const missing = {distance:0,duration:0,activity_type:0,running_pace:0};
  let distance=0, duration=0, runDistance=0, runDuration=0, paceCount=0;
  for (const item of items) {
    const hasDistance = numeric(item.distance) && item.distance >= 0;
    const hasDuration = numeric(item.duration) && item.duration >= 0;
    if (hasDistance) distance += item.distance; else missing.distance++;
    if (hasDuration) duration += item.duration; else missing.duration++;
    if (item.activityType) types.set(item.activityType,(types.get(item.activityType) ?? 0)+1);
    else missing.activity_type++;
    if (item.activityType === "running" || item.activityType?.endsWith("_running")) {
      if (hasDistance && item.distance>0 && hasDuration && item.duration>0) {
        paceCount++; runDistance += item.distance; runDuration += item.duration;
      } else missing.running_pace++;
    }
  }
  return {period_start:start,activity_count:items.length,activity_types:Object.fromEntries(types),
    distance_metres:items.length>missing.distance?round(distance):null,
    duration_seconds:items.length>missing.duration?round(duration):null,
    running_pace_seconds_per_km:paceCount?round(runDuration*1000/runDistance):null,
    running_pace_sample_count:paceCount,missing};
}

function periodStart(day, grouping) {
  if (grouping === "month") return day.slice(0,7)+"-01";
  if (grouping === "year") return day.slice(0,4)+"-01-01";
  const instant = date(day);
  return iso(instant-((new Date(instant).getUTCDay()+6)%7)*dayMs);
}

function compare(current, reference) {
  const current_minus_reference = {}, percentage_change = {}, availability = {};
  const metrics = {activity_count:null,distance_metres:"distance",duration_seconds:"duration",
    running_pace_seconds_per_km:"running_pace"};
  for (const [metric, field] of Object.entries(metrics)) {
    const a=current[metric], b=reference[metric];
    const partial=current.undated_activity_count || reference.undated_activity_count ||
      (field !== null && (current.missing[field] || reference.missing[field]));
    const delta=numeric(a) && numeric(b) && !partial ? round(a-b) : null;
    current_minus_reference[metric]=delta;
    percentage_change[metric]=delta!==null && b ? round(100*delta/b):null;
    availability[metric]=!numeric(a)||!numeric(b)?"missing_inputs":partial?"partial_inputs":b?"available":"zero_reference";
  }
  return {current,reference,current_minus_reference,percentage_change,availability,
    provenance:{source,measurement_kind:"calculated",input_kind:"recorded_activity_summary"}};
}

export function createLiveProvider(request = fetch, clock = Date.now) {
  let tokenCache;
  let retryAt = 0;

  async function fetchText(path, method, authorization, query) {
    const now = clock();
    if (now < retryAt) throw new GarminProviderError("Garmin rate limited the request. Retry after "+Math.ceil((retryAt-now)/1000)+" seconds.");
    try {
      const url = origin+path+(query ? "?"+new URLSearchParams(query) : "");
      const response = await request(url,{method,redirect:"error",cache:"no-store",
        signal:AbortSignal.timeout(8000),headers:{Authorization:authorization,
          Accept:method==="POST"?"*/*":"application/json"}});
      if (!response.ok) {
        await response.body?.cancel();
        if (response.status===429) {
          const receivedAt = clock();
          const wait = retryDelay(response.headers.get("Retry-After"),receivedAt);
          retryAt = Math.max(retryAt,receivedAt+wait*1000);
          throw new GarminProviderError("Garmin rate limited the request. Retry after "+wait+" seconds.");
        }
        if (response.status===401) tokenCache=undefined;
        if (response.status===401 || response.status===403) throw new GarminProviderError("Garmin rejected access. Review the key and account authorization.");
        throw new GarminProviderError("Garmin returned HTTP "+response.status+".");
      }
      return await readBounded(response,method==="POST"?8192:128*1024);
    } catch (error) {
      if (error instanceof GarminProviderError) throw error;
      throw new GarminProviderError("Garmin could not be reached or returned invalid data.");
    }
  }

  async function tokenFor(secret) {
    const fingerprint = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",
      new TextEncoder().encode(secret))), value=>value.toString(16).padStart(2,"0")).join("");
    const now = clock();
    if (tokenCache?.fingerprint===fingerprint && tokenCache.expiry>now+60000) return tokenCache.token;
    const token = (await fetchText(exchangePath,"POST","ApiKey "+secret)).trim();
    try { tokenCache = {fingerprint,token,expiry:expires(token,now)}; }
    catch { throw new GarminProviderError("Garmin returned an invalid or expired access token."); }
    return token;
  }

  return async function live(name, args, data, secret) {
    if (typeof secret!=="string" || !/^[!-~]{1,4096}$/.test(secret)) {
      throw new GarminProviderError("Live Garmin credential binding is unavailable.");
    }
    let token;
    const read = async (path, query) => {
      token ??= await tokenFor(secret);
      const body = await fetchText(path,"GET","Bearer "+token,query);
      try { return body ? JSON.parse(body) : []; }
      catch { throw new GarminProviderError("Garmin returned invalid JSON."); }
    };
    const fields = data.liveFields;
    const readActivities = async (first,last,limit,start) => {
      const payload = await read(activitiesPath,{startDate:first,endDate:last,limit,start});
      return rows(Array.isArray(payload)?payload:payload?.data??payload?.activities);
    };
    const activityProjection = (raw,first,last) => raw.map(row=>activity(row,fields.list))
      .filter(row=>row.startTimeLocal && row.startTimeLocal.slice(0,10)>=first && row.startTimeLocal.slice(0,10)<=last);
    const history = async (kind, first, last) => {
      if (!kinds.includes(kind)) throw new Error();
      const [start,end] = range(first,last,89);
      const records = [];
      for (let day=start; day<=end; day+=30*dayMs) {
        const a=iso(day), b=iso(Math.min(end,day+29*dayMs));
        const query=kind==="sleep"||kind==="daily"?{startDate:a,endDate:b}:undefined;
        const raw=await read(pathForHealth[kind](a,b),query);
        records.push(...projectedHealth(kind,raw,fields).filter(row=>row.date>=a&&row.date<=b));
        if (records.length>270) throw new GarminProviderError("Too many Garmin health records. Narrow the date range.");
      }
      return records.sort((a,b)=>dayOrder(a.date,b.date));
    };
    const details = async id => {
      const raw = await read("/activity-service/activity/"+id);
      if (!object(raw)) throw new GarminProviderError("Garmin returned unexpected activity details.");
      const rawSummary = raw.summaryDTO ?? {};
      const summary = {...activity({startTimeLocal:rawSummary.startTimeLocal,activityType:raw.activityTypeDTO},[]),
        ...pick(rawSummary,fields.activity)};
      if ("poolLength" in summary) {
        const unit=label(rawSummary.unitOfPoolLength?.unitKey);
        if (unit) summary.poolLengthUnit=unit; else delete summary.poolLength;
      }
      const splits=rows(raw.splitSummaries ?? []);
      return {activity_id:id,summary,split_summaries:splits.slice(0,20).map(row=>pick(row,fields.activity)),
        splits_truncated:splits.length>20};
    };
    const trainingHistory = async (first,last) => {
      const unique = new Map();
      let undated = 0;
      for (let page=0;page<trainingPages;page++) {
        const raw=await readActivities(first,last,pageSize,page*pageSize);
        for (const item of raw) {
          const row=activity(item,fields.list);
          if (!row.activity_id) throw new GarminProviderError("An activity ID was missing. Training totals could not be deduplicated.");
          if (unique.has(row.activity_id)) continue;
          const day=row.startTimeLocal?.slice(0,10);
          if (!day) undated++;
          unique.set(row.activity_id,day && day>=first && day<=last?row:null);
        }
        if (raw.length<pageSize) return {items:[...unique.values()].filter(Boolean),undated};
      }
      throw new GarminProviderError("Training range reached the activity-page limit. Narrow both periods.");
    };

    let result;
    if (name==="list_activities") {
      const {start_date:first,end_date:last}=args;
      range(first,last,366);
      const limit=integer(args.limit===undefined?20:args.limit,1,50);
      const offset=integer(args.offset===undefined?0:args.offset,0,10000);
      const raw=await readActivities(first,last,limit,offset);
      result={activities:activityProjection(raw.slice(0,limit),first,last),offset,limit,
        next_offset:raw.length>=limit && offset+limit<=10000?offset+limit:null,
        pagination_note:"A full upstream page may have more results."};
    } else if (name==="get_activity_details") {
      const id=typeof args.activity_id==="string" && activityId(args.activity_id);
      const analysis=flag(args,"include_analysis"), workout=flag(args,"include_workout");
      const other=Object.hasOwn(args,"compare_activity_id") && typeof args.compare_activity_id==="string"
        ? activityId(args.compare_activity_id):null;
      if (!id || (Object.hasOwn(args,"compare_activity_id") && (!analysis || !other)) ||
          (!analysis && ("sample_limit" in args || "sample_offset" in args))) throw new Error();
      for (const field of ["sample_limit","sample_offset"]) if (field in args) integer(args[field],0,121);
      result=await details(id);
      if (workout) {
        const workouts=rows(await read("/activity-service/activity/"+id+"/workouts"));
        const steps = row => rows(row.steps ?? []);
        result.recorded_workouts=workouts.slice(0,3).map(row=>({sport:label(row.sport),
          steps:steps(row).slice(0,30).map(step=>({
            ...pick(step,["stepIndex","durationValue","targetValue","targetValueLow","targetValueHigh","exerciseWeightValue"]),
            ...Object.fromEntries(["intensity","durationType","targetType","exerciseCategory","exerciseName","weightDisplayUnit"]
              .filter(key=>label(step[key])).map(key=>[key,step[key]])),
          }))}));
        result.workouts_truncated=workouts.length>3 || workouts.slice(0,3).some(row=>steps(row).length>30);
      }
      if (analysis) {
        result.analysis={provenance:{source,input_kind:"recorded_activity_detail"},lap_analysis:{
          input_source:"Garmin recorded split summaries",splits:result.split_summaries,truncated:result.splits_truncated},
          unavailable:{original_fit:"offline_only",heart_rate_samples:"requires_authorized_telemetry",
            heart_rate_zones:"requires_authorized_telemetry",heart_rate_drift:"requires_authorized_telemetry"}};
        if (other) {
          const left=result.summary, right=other===id?left:(await details(other)).summary;
          const comparable=Boolean(left.activityType && left.activityType===right.activityType);
          const metrics=Object.fromEntries(["distance","duration","averageSpeed","averageHR","elevationGain"].map(key=>
            [key,{first:left[key]??null,second:right[key]??null,
              first_minus_second:comparable&&numeric(left[key])&&numeric(right[key])?round(left[key]-right[key]):null}]));
          result.analysis.comparison={reference_activity_id:other,measurement_kind:"calculated",
            comparable_activity_type:comparable,metrics};
        }
      }
    } else if (name==="get_health_history") {
      const {kind,start_date:first,end_date:last}=args;
      const trend=flag(args,"include_trend");
      const records=await history(kind,first,last);
      result=trend?{metric:kind,sampling:"Observed Garmin records in the inclusive range",
        trends:healthTrends(records,kind,data.trendFields[kind])}:{metric:kind,records};
    } else if (name==="get_training_summary") {
      const {start_date:first,end_date:last,grouping,compare_to:reference}=args;
      const bounds=range(first,last,365);
      const estimate=flag(args,"include_estimated_load");
      if (!["week","month","year"].includes(grouping)) throw new Error();
      if ("compare_to" in args) {
        if (!object(reference) || Object.keys(reference).length!==2) throw new Error();
        const other=range(reference.start_date,reference.end_date,365);
        if (bounds[1]-bounds[0]!==other[1]-other[0]) throw new Error();
      }
      const {items,undated}=await trainingHistory(first,last);
      const groups=new Map();
      for (const row of items) {
        const day=periodStart(row.startTimeLocal.slice(0,10),grouping);
        if (!groups.has(day)) groups.set(day,[]);
        groups.get(day).push(row);
      }
      result={grouping,undated_activity_count:undated,periods:[...groups]
        .sort(([a],[b])=>dayOrder(a,b)).map(([day,items])=>summarize(day,items)),
        pace_method:"Recorded running duration divided by distance for paired positive readings.",
        measurement_kind:"calculated"};
      if (reference) {
        const previous=first===reference.start_date?{items,undated}:
          await trainingHistory(reference.start_date,reference.end_date);
        result.comparison=compare({...summarize(first,items),period_end:last,undated_activity_count:undated},
          {...summarize(reference.start_date,previous.items),period_end:reference.end_date,
            undated_activity_count:previous.undated});
      }
      if (estimate) result.estimated_session_load={measurement_kind:"estimated",availability:"missing_recorded_session_rpe",days:[]};
    } else if (name==="get_daily_snapshot") {
      const day=args.calendar_date, instant=date(day);
      const detail=args.detail===undefined?"compact":args.detail;
      const providerComparison=flag(args,"include_provider_comparison");
      if (instant<date("0001-01-08") || !["compact","expanded"].includes(detail)) throw new Error();
      const first=iso(instant-6*dayMs);
      const raw=await readActivities(first,day,1,0);
      const metrics={};
      for (const kind of detail==="compact"?kinds.slice(0,3):kinds) metrics[kind]=await history(kind,day,day);
      result={date:day,date_basis:"Garmin calendar date",latest_activity_in_7_day_window:
        activityProjection(raw.slice(0,1),first,day)[0]??null,metrics,
        missing_metrics:Object.keys(metrics).filter(key=>!metrics[key].length),
        unavailable_from_api:["coach_calendar","active_coach_plan","training_readiness","training_status","recovery_time","acute_load","training_load_focus"]};
      if (providerComparison) {
        result.provider_comparison=[];
        result.provider_comparison_availability="only_garmin_is_connected";
      }
    } else {
      throw new Error();
    }
    return {source,...result,units:data.units,provenance:{mode:"live",provider:source,
      retrieved_at:new Date(clock()).toISOString(),upstream_sync_time:"not_provided"}};
  };
}
