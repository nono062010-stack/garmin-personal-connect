# Native loopback benchmark

This JavaScript Worker is a release experiment, not a production adapter. It only accepts loopback requests when fixture mode is enabled. Authentication uses an ephemeral 2048-bit RSA test key and enforces issuer, audience, client, subject, expiry, not-before, scope and signature checks. Signed negative fixtures verify wrong user/client, invalid audience/issuer, time and scope cases. It never receives Auth0 credentials or contacts a provider. Current production OAuth, FIT decoding, Python, and the staged score-83 version are unchanged.

Run from cloud after npm ci:

    python native-bench/fixtures.py > native-bench/fixtures.generated.json
    node native-bench/bench.mjs --workerd
    python native-bench/fixtures.py --benchmark

The Python generator shares the analytical code and creates 14 finite fixtures spanning all five tools. Workerd verifies the actual MCP results with real HTTP requests, including large sleep history, full FIT sample pagination, trends, training load and provider normalization. Missing and malformed grants are rejected. The fixture response uses an exact argument match and refuses other inputs; numerical parity for this set is by construction and confirmed over the wire. This does not establish parity for a general JavaScript port. Never deploy the benchmark as the hosted MCP server.

The native timings are Node process CPU distributions of 60-request batch means and per-call wall times. Each fresh-handler call rebuilds the fixture map and imports its verification key when needed. This is not a fresh Cloudflare isolate. On Windows, zero batch readings mean the process CPU increment was below the sampling resolution. The Python metric covers CPython fixture calculation and response serialization, without a transport or OAuth layer. The workerd run exercises protocol and security, but does not report Cloudflare-billed per-invocation CPU. A comparison to the earlier deployed Python tail values would mix incompatible measures.

December 5 local results for the 90-day sleep case: native warm wall median/p95/max 0.269/0.582/5.373 ms; 77,714 bytes including both MCP representations. CPU batch median/p95/max was 0/0.250/0.267 ms per request on Node and 0/0.521/0.521 ms for the CPython calculation/serialization baseline. Do not treat zeros as zero actual CPU, or batch-mean tails as per-request CPU tails. No native migration was approved by these measurements. Before a migration, compare equivalent dynamic implementations and obtain cold/warm CPU telemetry under Cloudflare Free on an authorized isolated endpoint.
