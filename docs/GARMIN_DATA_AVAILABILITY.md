# Garmin data availability and provider integration

Reviewed December 3, 2026. The Garmin columns describe documented interfaces and verified code separately. A documented field can be absent for a device, activity, or date. No real Garmin or Fitness AI data was fetched for this review.

**Legend.** V3 = implemented in the local Personal API projection. API = publicly documented, implementation pending. FIT = available only when recorded in the original activity file. Calc = derived from recorded inputs. Import = historical export, dependent on its contents. — = no verified route for this use. The hosted demo has only synthetic fixtures. A future live hosted adapter would start with V3 coverage and requires separate written clearance.

| Metric | Official Personal API / local V3 | Fitness AI Connector | Other official route or limitation |
| --- | --- | --- | --- |
| Upcoming scheduled workouts | — | Basic can manage its own workouts. Reading the native calendar is unverified | Enterprise Training publishes partner workouts to the calendar |
| Garmin Coach plan and scheduled sessions | — | — | Garmin Connect UI. Public read API unverified |
| Planned vs. completed | V3 recorded workout steps and activity compliance score when present. Plan-wide matching unavailable | Basic workout management and completed activity records. Native plan matching unverified | A future comparison needs authorized plan records and explicit correlation |
| Training status, readiness | — | Basic import only | Native status fields depend on export and device |
| Acute and chronic load, load history | V3 per-activity load only. Historical official aggregates unverified | Basic import only | A rolling calculation needs enough history and a published formula |
| Training load focus and recovery time | — | —, including full import per FMP | Garmin Connect UI when device supports it |
| Aerobic and anaerobic Training Effect | V3 activity detail where returned | Basic FIT, device-dependent | Official values only when recorded |
| VO2 max and aerobic fitness trends | V3 dated running/general, cycling and rowing buckets where returned. Calc for trends | General trends are Basic. Specific VO2 max series unverified | Compare the same sport and units |
| Personal records | — for native records | Native records unverified | Calc best observed value only, with coverage disclosed |
| Race predictions | — | Basic import only | Distinct from calculated pace extrapolation |
| Performance comparisons across dates | Calc from V3 records. Cloud candidate adds optional equal-length comparison | Basic trends | Differences use available recorded values |
| Weekly, monthly and yearly volume | V3 Calc for counts, distance, duration and running pace | Basic historical aggregation/trends | Periods and coverage are explicit |
| Intensity trends and peak-volume periods | V3 daily moderate/vigorous minutes when returned. Calc grouping possible | Basic trends, paid recorded time in zones where supported | Peak-volume periods need comparable coverage and duration |
| HRV | V3 dated HRV, weekly/nightly values, thresholds and status where returned | Health summaries, Free retention or Basic history | No inferred HRV from missing samples |
| Resting HR and daily heart rate | V3 resting/min/max. Higher-resolution daily HR endpoint API | Health summaries, Free retention or Basic history | Distinguish resting measurement from in-activity minimum |
| Sleep duration, stages, score | V3 dated summary. Detailed sleep endpoint API | Health summaries, Free retention or Basic history | No imputation for absent stages or scores |
| Body Battery and stress history | V3 dated aggregates. Dedicated reports / stress ranges API | Health summaries, Free retention or Basic history | Raw samples are distinct from daily min/max |
| Respiration and recovery trends | V3 daily/sleep aggregates when reported. Calc historical trends | All-day/sleep health summaries. In-activity respiration is Basic FIT, sensor-dependent | A recovery trend is derived, never Garmin Training Readiness |
| Activity history | V3 paged date ranges. Device and upstream retention bound completeness | Auto-sync from connection, Free 2 days, Basic longer retention. Older records generally Basic import | Garmin activity CSV, original files and account export |
| Distance, duration, pace, speed, elevation | V3 recorded totals/speeds and Calc pace; activity ascent and descent where returned | Summary on Free; detailed telemetry on Basic | Elapsed, active and moving time are different measures |
| HR samples and zones | HR samples FIT; current boundaries API; immutable historical zone use needs recorded FIT data | Basic detailed telemetry and FIT-recorded time-in-zone for eligible recent activities | Compare recorded zone time separately from reclassified samples |
| HR drift and pace-versus-HR | Calc pending. Needs aligned FIT samples or an approved high-resolution source | Basic detail may supply inputs; derived metric/precision unverified | No HR drift from activity averages |
| Cadence and running dynamics | V3 available summary cadence, stride, oscillation and contact metrics; FIT detailed fields where recorded | Cadence in activity detail; other running dynamics unverified | Units are sport-specific |
| Lap splits and recorded workout steps | V3 bounded split summaries and recorded workout steps; FIT lap messages for true lap boundaries | Basic detailed laps; recorded steps unverified | Summary splits are distinct from raw laps and future workouts |
| Original FIT and historical import | API original download returns a ZIP; no MCP download/import is wired | Basic original FIT for eligible new files plus supported imports | Official per-activity and account export; parse privately and minimize retained fields |
| Compare two individual workouts | Calc pending. Two activity details can be read now | Basic detail provides inputs | Match sport and units; compare recorded fields only |
| Additional health and activity fields | API includes fitness age, hydration, steps, SpO2, weight, nutrition and cycle data. Only the documented V3 subset is implemented | Body composition and cycle tools; cycle requires permission | Any expansion should be opt-in, field-limited and purpose-specific |

## Provider comparison

| Provider | Coverage and freshness | Access, cost and operation |
| --- | --- | --- |
| Local V3 | Five read-only tool entry points over activity summaries/detail, workouts, HRV, VO2 max, sleep and daily wellness. Bounded pull queries read Garmin Connect when device sync has delivered data. No verified backfill completeness guarantee. | Self-generated read-only Personal API key, expiring access token, local Windows Credential Manager. No separate API subscription documented. Windows host and private tunnel must be running for remote use. This installed fallback was preserved. |
| Hosted Demo / planned live | Same five tool names. Demo outputs fixtures such as the sleep score, never personal measurements. Planned live coverage depends on an authorized portable provider. | Cloudflare Workers Free and Auth0 Free, issuer/audience/single user/client checks. Synthetic tools already verified without the PC. Mobile code review uses private GitHub/ACTIONS and Codex Cloud. Live key storage, processing and private sharing require Garmin clarification and owner authorization. |
| Fitness AI Connector | Cloud-hosted official Garmin partner feed, generally starting at connection. Free has today/yesterday. Basic adds detail, trends, supported imports and longer retention. Many telemetry values are aggregated to 60 seconds; supported FIT-based values may come directly from devices. | Garmin consent and international Garmin Connect account. Free $0; Basic $3/month plus tax as documented; custom programmatic Developer Option is a paid add-on subject to review and uses public OAuth client with PKCE and fixed callback. Verify account eligibility and consent before use. No credentials or enrollment performed. |
| Garmin exports / FIT SDK | Original activity files, split CSV and account export. Historical snapshots may provide fields unavailable to the API. Refresh depends on a new export; field support depends on device and export. | First-party account export and official format documentation. Suitable for permissioned local offline calculations. No automatic cloud import, connector or upload was added. |
| Garmin enterprise partner APIs | Enterprise Activity supports detail files and Health supports daily data. Training publishes partner workouts/plans. Public documentation does not establish a read path for native Garmin Coach. | Requires appropriate enterprise access and end-user consent. No enterprise signup or purchase. |

Counts are given as MCP entry points or named coverage in the matrix. There is no stable, comparable total of per-device numeric fields across providers.

## Unified read-only architecture

Use the currently documented Personal API adapter locally, a synthetic adapter in Cloudflare, and an independent Fitness AI adapter only if its Developer Option and terms permit this specific use. The private ChatGPT connector can stay separate in the meantime. An export adapter may run locally for selected official files. Never pass a Garmin credential to another provider. Each adapter supplies structured measurements with provider, upstream source, Garmin activity ID when available, local calendar date or UTC timestamp and zone, units, retrieval time and method. Tag methods as device recorded, vendor calculated, aggregate, estimate or synthetic.

Deduplicate on the account namespace and Garmin activity ID. Without an official ID, use a local file hash to deduplicate exact imports; otherwise flag matching sport, timestamps and distance for review instead of collapsing them. Keep both values and flag conflicts when comparable measurements disagree outside defined tolerances. Prefer device recordings to estimates where semantics and precision match. Use explicit missing values and coverage counts. Keep date buckets, sport, device, sample window and unit differences visible. Keep fixtures isolated from live data. No cross-provider data was combined.

For a future HR-drift estimate, align elapsed-time HR and speed, select a comparable steady interval, split it into equal time halves and time-weight each half. With positive speed and HR, report 100 × (1 − late speed/HR ÷ early speed/HR), including coverage, exclusions, elevation and heat limitations. It is an estimate. No Garmin Training Effect, official chronic load or readiness can be inferred from it.

## Deployment, approval and access controls

Keep GitHub Actions as the test gate. The existing candidate at zero production traffic is separate from the period-comparison PR. Promote the CI-passing fixture candidate only from Cloudflare with owner approval, then roll back to the saved baseline. The phone/PC-off test requires the account owner on the phone. Cloudflare's automatic Builds credential offered broader account permissions than this project needs. The dashboard also offers a single-Worker token for external CI, while native Builds documents user-token support. Confirm whether the scoped credential can upload versions without granting production-promotion authority before storing it in any CI environment. Keep deployment credentials out of GitHub and Codex Cloud until this is resolved. Cloudflare and Auth0 live settings were not modified.

The deployed Worker has previously rejected missing and malformed tokens. The production validation logic already rejected wrong-user and wrong-client fixtures locally. A hosted distinction using freshly issued, correctly signed alternate Auth0 tokens still requires an isolated authorized test setup. Do not widen the working Auth0 grants merely to mint negative-test tokens.

## Sources

- [Garmin Personal API Swagger](https://developer.garmin.com/gc-developer-program/personal/swagger-docs)
- [Garmin Personal API FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/)
- [Garmin developer program overview](https://developer.garmin.com/gc-developer-program/)
- [Garmin Enterprise Training API](https://developer.garmin.com/gc-developer-program/enterprise/training-api/)
- [Official Garmin data exports](https://support.garmin.com/en-US/?faq=W1TvTPW8JZ6LfJSfK512Q8)
- [Fitness AI Connector FAQ](https://fmp.it.com/en/fitness-ai/faq/)
- [Fitness AI Connector Developer Option](https://fmp.it.com/en/fitness-ai/setup/developer-option/)
- [Fitness AI Connector terms](https://fmp.it.com/en/fitness-ai/terms/)
- [Cloudflare Workers Builds configuration](https://developers.cloudflare.com/workers/ci-cd/builds/configuration/)
- [Cloudflare version management](https://developers.cloudflare.com/workers/versions-and-deployments/)

## Draft PR #2 — MCP exposure

The five names are unchanged. Synthetic-only opt-ins are verified through local Streamable HTTP in CI. Production remains on its prior version.

| Existing MCP tool | Synthetic extension |
| --- | --- |
| get_activity_details | For ID 1, include_analysis returns 121 bounded HR and speed samples projected from a synthetic original FIT fixture, calculated HR zones and drift, and lap analysis. Optionally compare_activity_id 2 compares against a separate synthetic reference. |
| get_health_history | include_trend returns a calculated summary over up to three fixture dates for VO2 max, HRV, sleep duration/stages/score, or daily stress and Body Battery. A single observation has no change. |
| get_training_summary | compare_to remains available. include_estimated_load adds historical fixture session-RPE estimates, separate from Garmin load. |
| get_daily_snapshot | include_provider_comparison returns normalized fixture observations, duplicate/conflict handling, and preferred source with provenance. |
| list_activities | Existing behavior. |

CI decodes generated original FIT bytes with Garmin's SDK and checks the parsed rows against the bounded projection used by the Worker. The MCP Worker does not accept uploaded or remote FIT files. Raw FIT decoding remains offline. All analysis inputs remain synthetic. Response sizes and local HTTP timings are diagnostic only. Production Cloudflare CPU and ChatGPT tool discovery must be checked after the score-83 acceptance test and an authorized release. The expanded release candidate is the unmerged PR commit plus its passing CI build, not a Cloudflare deployment.

## Performance review

The deployed baseline was traced without capturing payloads or credentials. Cloudflare reports per-invocation CPU time and wall time separately. Within one targeted trace, metadata returned 200 at 8 ms CPU, a missing-token request returned 401 at 344 ms CPU, ChatGPT's 2026-07-28 probe returned 400 at 194 ms CPU, the legacy setup requests used 9 and 8 ms CPU, and the 90-record history call returned 200 at 41 ms CPU and 71 ms wall time. An anonymous request cannot have spent time in RSA validation or activity aggregation. The trace has no isolate warm/cold marker or component spans, so it cannot assign precise cold-start, OAuth, or serialization costs. The observed protocol fallback is real. Supporting the newer stateless protocol requires a separate implementation and tests, not just accepting its version header.

The optimized Python draft imports analytical modules only on demand, caches only the fixed synthetic workout summary, and uses compact JSON encoding. Synthetic HR/speed telemetry now defaults to 30 samples, with sample_limit 0 for summaries and up to 121 for full details; sample_offset advances the page. Drift, zones and lap calculations use the whole fixture regardless of page. The deployment candidate must still be measured on Workers Free before promotion. Evaluate a narrow native JS transport/OAuth and fixture-serving prototype if startup overhead persists. Keep FIT decoding offline and do not commit to a full runtime rewrite before attribution.

- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
- [MCP 2026-07-28 transport changes](https://blog.modelcontextprotocol.io/posts/2026-07-28-release-candidate/)
