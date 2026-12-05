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
