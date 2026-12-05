const scope = "garmin:read";
const versions = ["2025-03-26", "2025-06-18", "2025-11-25"];
const metadataPath = "/.well-known/oauth-protected-resource/mcp";
const encoder = new TextEncoder();
const decoder = new TextDecoder("utf-8", {fatal: true});
const headers = {"cache-control": "no-store"};

function decode(part) {
  if (!/^[A-Za-z0-9_-]+$/.test(part)) throw new TypeError("Invalid token encoding");
  return Uint8Array.from(atob(part.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
}

export function createHandler(fixtures, clock = () => Date.now(), compute = calculate) {
  const schemas = new Map(fixtures.tools.map(tool=>[tool.name,tool.inputSchema]));
  let cachedKey;
  async function authorized(header, env, resource) {
    if (!header?.startsWith("Bearer ") || header.length > 8192) return false;
    try {
      const parts = header.slice(7).split(".");
      if (parts.length !== 3) return false;
      const [head, body, signature] = parts;
      const jwt = JSON.parse(decoder.decode(decode(head)));
      const claims = JSON.parse(decoder.decode(decode(body)));
      const now = clock() / 1000;
      if (jwt.alg !== "RS256" || !["at+jwt", "application/at+jwt"].includes(jwt.typ)
          || jwt.kid !== env.FIXTURE_KID || claims.iss !== env.FIXTURE_ISSUER
          || claims.client_id !== env.FIXTURE_CLIENT || claims.sub !== env.FIXTURE_USER
          || !(claims.aud === resource || Array.isArray(claims.aud)
            && claims.aud.length === 1 && claims.aud[0] === resource)
          || !Number.isSafeInteger(claims.exp) || claims.exp <= now
          || !Number.isSafeInteger(claims.nbf ?? 0) || (claims.nbf ?? 0) > now
          || typeof claims.scope !== "string" || !claims.scope.split(/\s+/).includes(scope)) return false;
      const key = await (cachedKey ??= crypto.subtle.importKey("jwk", JSON.parse(env.FIXTURE_PUBLIC_JWK),
        {name:"RSASSA-PKCS1-v1_5", hash:"SHA-256"}, false, ["verify"]));
      return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, decode(signature),
        encoder.encode(head + "." + body));
    } catch {
      return false;
    }
  }

  return async function fetch(request, env) {
    const url = new URL(request.url);
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
      && env.FIXTURE_BENCHMARK === "true";
    const isolated = url.protocol === "https:" && env.FIXTURE_BENCHMARK === "isolated"
      && url.origin === env.FIXTURE_ORIGIN && url.hostname.startsWith("garmin-native-isolated-");
    if ((!loopback && !isolated) || !env.FIXTURE_PUBLIC_JWK || !env.FIXTURE_KID
        || !env.FIXTURE_ISSUER || !env.FIXTURE_CLIENT || !env.FIXTURE_USER) {
      return new Response(null, {status: 404});
    }
    const resource = url.origin + "/mcp";
    const metadata = url.origin + metadataPath;
    if (url.pathname === metadataPath && request.method === "GET") {
      return Response.json({resource, authorization_servers: [env.FIXTURE_ISSUER],
        scopes_supported: [scope], bearer_methods_supported: ["header"]}, {headers});
    }
    if (url.pathname !== "/mcp") return new Response(null, {status: 404});
    const origin = request.headers.get("Origin");
    if (origin && origin !== url.origin) return new Response(null, {status: 403});
    if (!await authorized(request.headers.get("Authorization"), env, resource)) {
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
    if (method === "initialize") {
      const requested = params?.protocolVersion;
      return reply({protocolVersion: versions.includes(requested) ? requested : versions.at(-1),
        serverInfo:{name:"Garmin V3 native fixture benchmark", version:"0.0.1"}, capabilities:{tools:{}}});
    }
    if (method === "tools/list") return reply({tools:fixtures.tools});
    if (method === "ping") return reply({});
    if (method === "tools/call") {
      try {
        const args=params?.arguments ?? {}, schema=schemas.get(params?.name);
        if(!schema||!args||typeof args!=="object"||Array.isArray(args)
          ||Object.keys(args).some(key=>!Object.hasOwn(schema.properties,key))
          ||schema.required.some(key=>!Object.hasOwn(args,key))) throw new Error("Invalid tool arguments.");
        const result = await compute(params.name,args,fixtures.data);
        const compact=request.headers.get("X-Fixture-Output")==="structured-only";
        return reply({structuredContent:result, content:compact?[]:[{type:"text", text:JSON.stringify(result)}]});
      } catch {
        return reply({isError:true,content:[{type:"text",text:"Invalid tool input or unavailable synthetic data."}]});
      }
    }
    return Response.json({jsonrpc:"2.0", id, error:{code:-32601, message:"Method not found"}}, {headers});
  };
}
import {calculate} from "./calculate.mjs";

