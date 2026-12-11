# Garmin Personal API cloud activation

## Authorization gate

Keep the published Worker synthetic until Garmin's written response explicitly covers Personal API key storage and token exchange in Cloudflare, processing the selected activity and health data there, disclosure to OpenAI through the private ChatGPT integration, and the account's eligibility and any guardian requirements. Record the scope and applicable conditions privately. Confirm they match the planned field set and infrastructure before uploading a key or activating real reads. Restrict any fields, retention or geography as required before proceeding.

The native Worker enters live mode only on the existing production resource with valid OAuth bindings and an explicit `GARMIN_LIVE_MODE=true`. It uses `GARMIN_PERSONAL_API_KEY` as an encrypted Worker secret. Missing credentials cause a fixed error. Synthetic mode remains the default and issues no Garmin requests. Live errors are surfaced without substituting fixture values.

## Build and verify with fixtures

Use the existing repository and cloud development environment. From `cloud/` run:

```sh
python native-bench/fixtures.py > native-bench/fixtures.generated.json
python native-bench/fixtures.py --runtime > native-bench/runtime.generated.json
node --test native-bench/live-provider.test.mjs
node native-bench/bench.mjs --workerd --verify-only
npx wrangler versions upload --dry-run --config native-bench/wrangler.production.toml
```

The provider returns the five existing MCP tools. Live projections include activity summaries and splits, recorded workout steps, same-sport comparisons, health trends by metric and VO₂ max sport, and equal-length training-period comparisons. The response supplies the Garmin source and retrieval time. It does not infer the upstream sync time. Original FIT analysis remains offline. Live heart-rate samples, zones and drift require an authorized telemetry source. Session-RPE load requires recorded RPE, and cross-provider comparison requires a second authorized provider. These cases return explicit availability rather than estimates from unrelated records. Synthetic analytics remain available in synthetic mode.

## Stage and activate after written clearance

1. Confirm the currently deployed version, the rollback version's availability, and the original four OAuth bindings. The last verified synthetic baseline is `6f10b586-39cb-4d2a-917e-cdc68a7c3c88`. Use the currently verified synthetic version if that baseline has changed. Keep the existing Auth0 issuer, audience, user digest, client and `garmin:read` scope. Confirm the rollback version serves fixture data before a live promotion.
2. Upload an inactive version using `npx wrangler versions upload --keep-vars --var GARMIN_LIVE_MODE:true --config native-bench/wrangler.production.toml`. Capture the returned version ID and confirm it is the newest upload for this Worker. This step should not shift traffic. Protect the Worker from concurrent uploads during secret entry.
3. From a trusted interactive terminal, run `npx wrangler versions secret put GARMIN_PERSONAL_API_KEY --config native-bench/wrangler.production.toml`. Enter the key only at Wrangler's hidden prompt. The command patches the latest uploaded version and returns a new inactive version ID. Keep the key out of terminal arguments, shell history, files, chat, GitHub and CI. The Worker sends the key only to Garmin's token endpoint and retains the resulting bearer in memory. Keep request-body and authorization-header logging disabled.
4. Inspect only the resulting version's binding names and types, plus equality checks for the existing OAuth bindings. Confirm the key is a secret binding, the mode flag is enabled, the endpoint is unchanged, and production still serves the synthetic baseline. Promote the reviewed version using `npx wrangler versions deploy VERSION_ID@100% --config native-bench/wrangler.production.toml`.

## Verify and roll back

1. Confirm protected-resource discovery and anonymous HTTP 401. Use the working private Garmin Hosted Demo connection or reauthenticate the intended connection if needed. Refresh tool discovery if the client still shows the older optional inputs.
2. Pick one owner-approved date with known activity and wellness records. Call `list_activities` with limit 1, `get_activity_details` for that returned ID, `get_health_history` for one metric and one day, `get_training_summary` for the same date, and `get_daily_snapshot` in compact mode. Stop on 403 or 429 and respect Retry-After. Compare the selected recorded values and dates with Garmin Connect privately. Compare matching records across outputs, record only pass/fail and technical telemetry, and label calculated results separately.
3. Capture Cloudflare's per-invocation CPU time from a sanitized tail. Check representative and bounded workloads against Workers Free's 10 ms CPU limit before treating live mode as verified. The provider caps each Garmin JSON read at 128 KiB, the serialized result at 32 KiB, and training history at four 25-record pages per period. A two-period request uses at most eight Garmin data reads plus a token exchange and possible Auth0 JWKS lookup. Network time and CPU time are separate.
4. With the Windows PC completely off, repeat one approved read from the private ChatGPT connection on the phone. Check one date and provider attribution. The live path is Cloudflare → Garmin with Auth0 protecting the MCP endpoint. It does not use the Windows credential store, local MCP server, or tunnel.
5. If a check fails, return all traffic to the pinned synthetic version with `npx wrangler versions deploy ROLLBACK_VERSION@100% --config native-bench/wrangler.production.toml`. Verify one synthetic response and anonymous 401. Preserve the local Windows fallback. If the rollback version has aged out, rebuild the known synthetic configuration without the live mode flag or Garmin secret and verify before routing traffic. For permanent retirement, arrange authorized revocation of the Garmin key and remove the cloud secret from future versions.

[Garmin Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/) · [Cloudflare Workers Secrets](https://developers.cloudflare.com/workers/configuration/secrets/) · [Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
