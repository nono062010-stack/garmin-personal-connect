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

function fixtureKey(name, args) {
  const serialize = (item) => item && typeof item === "object" && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(key => [key, serialize(item[key])]))
    : item;
  return JSON.stringify([name, serialize(args)]);
}

export function createHandler(fixtures, clock = () => Date.now()) {
  const cases = new Map(fixtures.cases.map(({name, arguments: args, expected}) =>
    [fixtureKey(name, args), expected]));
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
    // This is a loopback fixture benchmark. It cannot serve a workers.dev or custom-domain route.
    if (!["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
        || env.FIXTURE_BENCHMARK !== "true") return new Response(null, {status: 404});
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
      const result = cases.get(fixtureKey(params?.name, params?.arguments ?? {}));
      if (result === undefined) return reply({isError:true, content:[{type:"text", text:"No matching synthetic benchmark case."}]});
      return reply({structuredContent:result, content:[{type:"text", text:JSON.stringify(result)}]});
    }
    return Response.json({jsonrpc:"2.0", id, error:{code:-32601, message:"Method not found"}}, {headers});
  };
}
