import {calculate} from "./calculate.mjs";
import {createLiveProvider, GarminProviderError} from "./live-provider.mjs";

const scope = "garmin:read";
const versions = ["2025-03-26", "2025-06-18", "2025-11-25"];
const metadataPath = "/.well-known/oauth-protected-resource/mcp";
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", {fatal: true});
const headers = {"cache-control": "no-store"};
const rsa = {name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"};

function auth0Issuer(value) {
  return typeof value === "string" && /^https:\/\/[a-z0-9-]+\.[a-z]{2}\.auth0\.com\/$/.test(value);
}

function importKey(value) {
  return crypto.subtle.importKey("jwk",value,rsa,false,["verify"]);
}

function decode(part) {
  if (!/^[A-Za-z0-9_-]+$/.test(part)) throw new TypeError("Invalid token encoding");
  return Uint8Array.from(atob(part.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
}

export function createHandler(fixtures, clock = () => Date.now(), compute = calculate, requestJwks = fetch,
                              liveCompute = createLiveProvider()) {
  const stagingTools = fixtures.tools.map(tool => tool.name === "get_health_history" ? {...tool,
    inputSchema:{...tool.inputSchema,properties:{...tool.inputSchema.properties,
      response_format:{type:"string",enum:["compatible","structured_only"],
        description:"Use structured_only to omit the duplicate text representation."}}}} : tool);
  const schemaByTool = tools => new Map(tools.map(tool=>[tool.name,tool.inputSchema]));
  const schemas=schemaByTool(fixtures.tools), stagingSchemas=schemaByTool(stagingTools);
  const liveTools=stagingTools.map(tool=>{
    if (tool.name!=="get_activity_details") return tool;
    const properties={...tool.inputSchema.properties,compare_activity_id:{type:"string",pattern:"^[1-9][0-9]{0,18}$"}};
    return {...tool,description:"Read location-free detail for a recorded activity.",
      inputSchema:{...tool.inputSchema,properties}};
  });
  const liveSchemas=schemaByTool(liveTools);
  let cachedKey;
  let signingCache;
  async function stagingKey(issuer, kid, now) {
    if (!signingCache || signingCache.issuer !== issuer || signingCache.expires <= now) {
      const response = await requestJwks(issuer+".well-known/jwks.json",{redirect:"error"});
      if (!response.ok) return null;
      const raw=await response.text();
      if (raw.length>65536) return null;
      const {keys}=JSON.parse(raw);
      if (!Array.isArray(keys)||keys.length>32) return null;
      signingCache={issuer,expires:now+300,keys:new Map(keys.filter(key => key?.kty==="RSA"
        && (!key.use||key.use==="sig") && (!key.alg||key.alg==="RS256")
        && typeof key.kid==="string").map(key=>[key.kid,{jwk:key}]))};
    }
    const entry=signingCache.keys.get(kid);
    return entry ? (entry.imported ??= importKey(entry.jwk)) : null;
  }
  async function authorized(header, env, resource, oauth) {
    if (!header?.startsWith("Bearer ") || header.length > 8192) return false;
    try {
      const parts = header.slice(7).split(".");
      if (parts.length !== 3) return false;
      const [head, body, signature] = parts;
      const jwt = JSON.parse(decoder.decode(decode(head)));
      const claims = JSON.parse(decoder.decode(decode(body)));
      const now = clock() / 1000;
      if (jwt.alg !== "RS256" || !["at+jwt", "application/at+jwt"].includes(jwt.typ)
          || typeof jwt.kid !== "string" || !jwt.kid.length || jwt.kid.length>128
          || claims.iss !== (oauth?env.AUTH0_ISSUER:env.FIXTURE_ISSUER)
          || claims.client_id !== (oauth?env.OAUTH_CLIENT_ID:env.FIXTURE_CLIENT)
          || typeof claims.sub !== "string"
          || !(claims.aud === resource || Array.isArray(claims.aud)
            && claims.aud.length === 1 && claims.aud[0] === resource)
          || !Number.isSafeInteger(claims.exp) || claims.exp <= now
          || !Number.isSafeInteger(claims.nbf ?? 0) || (claims.nbf ?? 0) > now
          || typeof claims.scope !== "string" || !claims.scope.split(/\s+/).includes(scope)) return false;
      let key;
      if (oauth) {
        const digest = new Uint8Array(await crypto.subtle.digest("SHA-256",encoder.encode(claims.sub)));
        const hex=Array.from(digest,b=>b.toString(16).padStart(2,"0")).join("");
        if(hex!==env.OWNER_SUB_SHA256)return false;
        key=await stagingKey(env.AUTH0_ISSUER,jwt.kid,now);
      } else {
        if(jwt.kid!==env.FIXTURE_KID||claims.sub!==env.FIXTURE_USER)return false;
        key=await (cachedKey ??= importKey(JSON.parse(env.FIXTURE_PUBLIC_JWK)));
      }
      return key !== null && await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, decode(signature),
        encoder.encode(head + "." + body));
    } catch {
      return false;
    }
  }

  return async function fetch(request, env) {
    const url = new URL(request.url);
    const resource = url.origin + "/mcp";
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
      && env.FIXTURE_BENCHMARK === "true";
    const isolated = url.protocol === "https:" && env.FIXTURE_BENCHMARK === "isolated"
      && url.origin === env.FIXTURE_ORIGIN && url.hostname.startsWith("garmin-native-isolated-");
    const staging=env.AUTH0_STAGING==="true" && url.protocol==="https:" &&
      /^garmin-native-isolated-chatgpt\.[a-z0-9-]+\.workers\.dev$/.test(url.hostname) &&
      url.origin===env.STAGING_ORIGIN;
    const production=url.protocol==="https:" &&
      /^garmin-synthetic-oauth\.[a-z0-9-]+\.workers\.dev$/.test(url.hostname) &&
      resource===env.MCP_RESOURCE;
    const oauth=(staging||production) && auth0Issuer(env.AUTH0_ISSUER) &&
      /^[0-9a-f]{64}$/.test(env.OWNER_SUB_SHA256??"") &&
      typeof env.OAUTH_CLIENT_ID==="string" && !!env.OAUTH_CLIENT_ID;
    const live=production && oauth && env.GARMIN_LIVE_MODE==="true";
    if (!oauth && ((!loopback && !isolated) || !env.FIXTURE_PUBLIC_JWK || !env.FIXTURE_KID
        || !env.FIXTURE_ISSUER || !env.FIXTURE_CLIENT || !env.FIXTURE_USER)) {
      return new Response(null, {status: 404});
    }
    const metadata = url.origin + metadataPath;
    if (url.pathname === metadataPath && request.method === "GET") {
      return Response.json({resource, authorization_servers: [oauth?env.AUTH0_ISSUER:env.FIXTURE_ISSUER],
        scopes_supported: [scope], bearer_methods_supported: ["header"]}, {headers});
    }
    if (url.pathname !== "/mcp") return new Response(null, {status: 404});
    const origin = request.headers.get("Origin");
    if (origin !== null && origin !== url.origin) return new Response(null, {status: 403});
    if (!await authorized(request.headers.get("Authorization"), env, resource, oauth)) {
      return new Response(null, {status: 401, headers: {...headers,
        "www-authenticate": `Bearer resource_metadata="${metadata}", scope="${scope}"`}});
    }
    if (request.method !== "POST") return new Response(null, {status: 405, headers: {allow:"POST"}});
    const version = request.headers.get("MCP-Protocol-Version");
    if (version && !versions.includes(version)) return new Response(null, {status: 400});
    const accept = request.headers.get("Accept") ?? "";
    if (!accept.includes("application/json") || !accept.includes("text/event-stream")) {
      return new Response(null, {status: 406});
    }
    const raw = await request.text();
    if (raw.length > 65536) return new Response(null, {status: 413});
    let requestBody;
    try { requestBody = JSON.parse(raw); }
    catch { return Response.json({jsonrpc:"2.0", id:null, error:{code:-32700, message:"Parse error"}}, {headers}); }
    const {id, method, params} = requestBody ?? {};
    const reply = result => Response.json({jsonrpc:"2.0", id, result}, {headers});
    if (requestBody?.jsonrpc !== "2.0" || typeof method !== "string") {
      return Response.json({jsonrpc:"2.0", id:null, error:{code:-32600, message:"Invalid request"}}, {headers});
    }
    if (id === undefined) return new Response(null, {status: 202});
    if (params !== undefined && (!params || typeof params!=="object" || Array.isArray(params))) {
      return Response.json({jsonrpc:"2.0", id, error:{code:-32602, message:"Invalid params"}}, {headers});
    }
    if (method === "initialize") {
      const requested = params?.protocolVersion;
      return reply({protocolVersion: versions.includes(requested) ? requested : versions.at(-1),
        serverInfo:{name:production?"Garmin V3 synthetic Worker":"Garmin V3 native fixture benchmark", version:"0.0.1"}, capabilities:{tools:{}}});
    }
    if (method === "tools/list") return reply({tools:live?liveTools:oauth?stagingTools:fixtures.tools});
    if (method === "ping") return reply({});
    if (method === "tools/call") {
      try {
        const args=params?.arguments ?? {}, schema=(live?liveSchemas:oauth?stagingSchemas:schemas).get(params?.name);
        if(!schema||!args||typeof args!=="object"||Array.isArray(args)
          ||Object.keys(args).some(key=>!Object.hasOwn(schema.properties,key))
          ||schema.required.some(key=>!Object.hasOwn(args,key))) throw new Error("Invalid tool arguments.");
        const {response_format, ...calcArgs}=args;
        if (Object.hasOwn(args,"response_format") && !["compatible","structured_only"].includes(response_format))
          throw new Error("Invalid response format.");
        const result = live
          ? await liveCompute(params.name,calcArgs,fixtures.data,env.GARMIN_PERSONAL_API_KEY)
          : await compute(params.name,calcArgs,fixtures.data);
        const compact=oauth?response_format==="structured_only":request.headers.get("X-Fixture-Output")==="structured-only";
        const serialized=live||!compact?JSON.stringify(result):null;
        if (live && encoder.encode(serialized).length>32*1024) {
          throw new GarminProviderError("Result exceeded the response limit. Narrow the date range.");
        }
        return reply({structuredContent:result, content:compact?[]:[{type:"text", text:serialized}]});
      } catch (error) {
        const message=live
          ? error instanceof GarminProviderError?error.message:"Invalid tool input or unavailable Garmin data."
          : "Invalid tool input or unavailable synthetic data.";
        return reply({isError:true,content:[{type:"text",text:message}]});
      }
    }
    return Response.json({jsonrpc:"2.0", id, error:{code:-32601, message:"Method not found"}}, {headers});
  };
}

