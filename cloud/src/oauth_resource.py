"""Verify one approved user against a fixed Auth0 issuer."""
import base64
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit
from js import Date, JSON, Uint8Array, crypto, fetch
from pyodide.ffi import to_js

METADATA = "/.well-known/oauth-protected-resource/mcp"
SCOPE = "garmin:read"
SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
_cache = {}


def decode(part):
    if not SEGMENT.fullmatch(part):
        raise ValueError("Invalid token encoding")
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def configuration(env):
    resource = getattr(env, "MCP_RESOURCE", None)
    issuer = getattr(env, "AUTH0_ISSUER", None)
    owner = getattr(env, "OWNER_SUB_SHA256", None)
    client = getattr(env, "OAUTH_CLIENT_ID", None)
    if not all(isinstance(x, str) and x for x in (resource, issuer, owner, client)):
        return None
    dest, identity = urlsplit(resource), urlsplit(issuer)
    if (dest.scheme != "https" or dest.path != "/mcp" or not dest.hostname
            or dest.username or dest.password or dest.query or dest.fragment
            or identity.scheme != "https" or identity.path != "/" or not identity.hostname
            or not identity.hostname.endswith(".auth0.com") or identity.username or identity.password
            or identity.query or identity.fragment or identity.port is not None
            or not re.fullmatch(r"[0-9a-f]{64}", owner)):
        return None
    return resource, issuer, owner, client


async def signing_key(issuer, kid, now):
    cached = _cache.get(issuer)
    if cached is None or cached[0] <= now:
        options = JSON.parse('{"redirect":"error"}')
        response = await fetch(issuer + ".well-known/jwks.json", options)
        if not response.ok:
            return None
        body = await response.text()
        if len(body) > 65536:
            return None
        keys = json.loads(body).get("keys")
        if not isinstance(keys, list) or len(keys) > 32:
            return None
        cached = (now + 300, {
            key["kid"]: key for key in keys if isinstance(key, dict)
            and isinstance(key.get("kid"), str) and key.get("kty") == "RSA"
            and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"
        }, {})
        _cache.clear()
        _cache[issuer] = cached
    raw = cached[1].get(kid)
    if raw is None:
        return None
    if kid not in cached[2]:
        cached[2][kid] = await crypto.subtle.importKey("jwk", JSON.parse(json.dumps(raw)),
            JSON.parse('{"name":"RSASSA-PKCS1-v1_5","hash":"SHA-256"}'), False, to_js(["verify"]))
    return cached[2][kid]


async def authorized(header, config):
    if len(header) > 8192 or not header.startswith("Bearer "):
        return False
    resource, issuer, owner, client = config
    try:
        head, body, signature = header[7:].split(".")
        metadata, claims = json.loads(decode(head)), json.loads(decode(body))
        kid = metadata.get("kid")
        now = Date.now() / 1000
        scope = claims.get("scope")
        subject = claims.get("sub")
        exp, nbf = claims.get("exp"), claims.get("nbf", 0)
        if (metadata.get("alg") != "RS256" or metadata.get("typ") not in ("at+jwt", "application/at+jwt")
                or not isinstance(kid, str) or not 1 <= len(kid) <= 128
                or claims.get("iss") != issuer or claims.get("client_id") != client
                or not isinstance(subject, str) or sha256(subject.encode()).hexdigest() != owner
                or claims.get("aud") not in (resource, [resource])
                or type(scope) is not str or SCOPE not in scope.split()
                or type(exp) is not int or exp <= now or type(nbf) is not int or nbf > now):
            return False
        key = await signing_key(issuer, kid, now)
        return key is not None and bool(await crypto.subtle.verify(
            "RSASSA-PKCS1-v1_5", key,
            Uint8Array.new(to_js(list(decode(signature)))),
            Uint8Array.new(to_js(list(f"{head}.{body}".encode("ascii")))),
        ))
    except Exception:
        return False
