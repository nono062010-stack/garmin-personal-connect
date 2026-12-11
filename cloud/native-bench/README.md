# Dynamic native Worker benchmark

The native candidate computes all five tools from the Python-generated schemas and raw synthetic constants. Expected results are generated separately and never bundled in the runtime. Parity uses the original 14 requests plus 30 previously unseen deterministic date, pagination, trend and comparison combinations. Offline FIT decoding remains Python-only. The Worker consumes the resulting bounded projection and calculates its analytics at request time.

From cloud after npm ci:

    python native-bench/fixtures.py > native-bench/fixtures.generated.json
    python native-bench/fixtures.py --runtime > native-bench/runtime.generated.json
    node native-bench/bench.mjs --workerd --compare-python --verify-only

Workerd tests the full response and authentication over HTTP. In the side-by-side Node harness, both implementations share the same RSA verification, request/response path, and JSON encoding. Python calculation runs via local IPC, which adds overhead and does not model Pyodide. No production performance comparison should be inferred from the IPC timing. To run the full fresh-handler and warm measurements, omit --verify-only. Fresh handler means a new key cache, not a new hosted isolate. CPU numbers are distributions of batch means and Windows timing can quantize their values to zero.

For the 90-day history case, native local median/p95/max wall time was 0.460/0.927/1.852 ms and the Python IPC reference was 1.571/2.642/5.019 ms in one run. Both produced 77,714-byte legacy MCP responses. The laboratory X-Fixture-Output: structured-only option omits the duplicated JSON text while retaining structuredContent and an empty content list. The default preserves the text copy recommended for backward compatibility. No claim of ChatGPT support for compact mode is made.

## Isolated candidate and owner approval

wrangler.candidate.toml contains no production identifiers, no credentials, no active route or previews, and no logging. Dry-run only until the owner explicitly approves upload and HTTPS activation of the separate garmin-native-isolated-benchmark Worker on Workers Free. Its handler must be supplied FIXTURE_BENCHMARK=isolated, the exact HTTPS candidate origin (with a hostname beginning garmin-native-isolated-), a dedicated issuer, client ID, subject, key ID and public test JWK. Generate a separate ephemeral RSA pair in the benchmark client and retain its private key only there. The test public key is not a secret. Do not copy the existing Auth0 bindings, change production OAuth or install any recurring CI credentials. This candidate is for per-invocation Cloudflare profiling only. It cannot establish production Auth0 discovery and ChatGPT compatibility until a separate authorized Auth0 staging integration is verified.

After authorized activation, run single-request cold probes after fresh isolate startup where observable and repeated warm workloads, collecting CPU and wall time separately from Cloudflare telemetry. Verify denied alternate-user and alternate-client tokens signed by the fixture key without broadening the subject/client checks. Keep production and the staged score-83 candidate independent.

The authorized hosted benchmark runner is run-hosted.mjs. It deploys only the dedicated isolated Worker, keeps the ephemeral private key in memory, and reports status, latency, byte counts and sanitized tail timings. Set GARMIN_FIXTURE_ORIGIN to the approved isolated workers.dev origin. Run it only with owner permission for this resource. The runner makes representative and maximum requests for all tools, compares responses to the Python oracle, exercises legacy and compact responses, and checks rejection of missing, malformed and signed-but-unauthorized credentials.

## ChatGPT OAuth staging

Use wrangler.staging.toml for the separate garmin-native-isolated-chatgpt Worker. This manifest defaults to no route. Before activation bind AUTH0_STAGING=true, STAGING_ORIGIN set to the exact HTTPS workers.dev origin for this Worker, AUTH0_ISSUER set to the exact regional Auth0 tenant issuer with trailing slash, OAUTH_CLIENT_ID set to the dedicated public client, and OWNER_SUB_SHA256 set to the designated test user's SHA-256 digest. Keep these tenant-specific values out of Git. OAuth and ephemeral benchmark modes are separate.

Create a staging API whose audience is the exact staging MCP URL. Use RS256 and RFC 9068 access tokens. Expose garmin:read only. Create a dedicated public PKCE client, configure the exact ChatGPT callback and approved database connection, and grant only delegated garmin:read on the staging API. Preserve existing signup restrictions and production grants. Register a private ChatGPT connector with OAuth-only, the predefined client ID, token endpoint auth none, garmin:read, and OIDC disabled. Have the designated user sign in through Auth0 when prompted. Verify tool discovery, run the five tools including the expanded options, and compare get_health_history using response_format=structured_only versus its default compatible response. Keep the compatible response as default.

The staging release review and the phone-only score-83 acceptance are separate. Reuse the existing phone checklist. Any production promotion or merge requires explicit owner approval.

## Synthetic fixture consistency

The older native fixture used an unrelated generic activity summary alongside the FIT workout, a separate placeholder sleep payload, and snapshot HRV independent of the query-relative trend. The native candidate now uses dated activity summaries derived from the two FIT/reference workouts. History, snapshot and sampled trends share date-based health records. Sleep duration is the sum of its stages in seconds. Nightly HRV and its rolling seven-night mean are separate values in milliseconds. Recovery trends summarize up to three dates. Session load uses the fixture's recorded duration and logged RPE.

Native staging and the existing score-83 candidate are separate releases. For a phone-only native rollout, first confirm that the approved commit passed CI and record the active production version from Cloudflare. Complete the score-83 drill independently using the existing phone checklist. After explicit owner approval, validate the production candidate's version and OAuth bindings in Cloudflare before promoting it. Run the five-tool synthetic smoke test in ChatGPT, including a compact HRV request and same-day history/snapshot comparison. If any check fails, use Cloudflare Deployments to roll back to the recorded active version and recheck one synthetic tool. Keep approval in the dashboard and keep deployment credentials out of the general development environment.

See [the synthetic coaching workflow](../../docs/SYNTHETIC_COACHING.md).

## Production synthetic candidate

The production entry point uses the current `garmin-synthetic-oauth` Worker and its existing `MCP_RESOURCE`, `AUTH0_ISSUER`, `OAUTH_CLIENT_ID`, and `OWNER_SUB_SHA256` bindings. The existing MCP resource must be the exact HTTPS Worker URL ending in `/mcp`. The production bundle only serves generated synthetic data and does not enable the benchmark authentication modes.

From `cloud`, with the dependencies already installed:

    python native-bench/fixtures.py --runtime > native-bench/runtime.generated.json
    WRANGLER_SEND_METRICS=false npm exec -- wrangler deploy --dry-run --config native-bench/wrangler.production.toml --outdir native-build

Use the resulting `production.js` module for the existing Worker. Before saving or uploading a version, record the live version and confirm it serves 100% of traffic. Keep all four OAuth bindings, the existing route, Auth0 registrations, and the free plan. Where the dashboard offers a separate version save, review the candidate and bindings before promoting it to 100%. If the dashboard lacks a usable upload or editor, use the account's approved upload channel with the production Wrangler config. Keep credentials out of the source tree and the general development environment.

After promotion, refresh the private ChatGPT connector's tool discovery if it still presents the previous schemas. In one authenticated synthetic smoke test, check:

- Activity 1 distance agrees across the list, detail, and daily snapshot. Request activity analysis with reference 2 and no sample rows to verify laps, heart-rate zones, drift, and comparison.
- Sleep history for November 3, 2026 agrees with the snapshot score and stage durations. Check nightly HRV separately from its rolling mean by comparing the snapshot against HRV history for the same date. Request a historical trend and use the structured-only response for the compact HRV check.
- The weekly summary compares the equal-length November 3 and October 27 windows and reports an estimated session load. Ask for provider comparison in the snapshot and verify source attribution and conflict handling.

Check Cloudflare invocation CPU for the authenticated calls against the Free plan's CPU limit. Include the first request after promotion and note whether isolate state was observable. If authentication, results, or CPU checks fail, roll back to the recorded version from Deployments, confirm 100% traffic, and repeat one authenticated synthetic read.
