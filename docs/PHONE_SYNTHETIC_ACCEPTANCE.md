# Synthetic release approval from a phone

1. Shut down the Windows PC. On the phone, confirm GitHub Actions run 47200523386 passed for commit 1e846982ab2f0189a812dcd02bc0c40b64fdc426. Record that this test is for the score fixture only. Draft PR #2 is a separate change.
2. In ChatGPT, select Garmin Hosted Demo. Call get_health_history with kind sleep and both dates set to 2026-11-03. Expect a synthetic sleepScore of 82.
3. In the Cloudflare dashboard, open Workers & Pages, garmin-synthetic-oauth, then Deployments. Verify current version 12c66b94-1470-4d28-9527-997eb59102d2 serves 100%. If the active version differs, stop and review before using this rollback target.
4. The owner selects candidate a5d1b5d5-94ba-4881-8cc1-72d146b04ef3 and approves promotion to 100%. Stop if the UI offers a billing change or the version is missing.
5. In one ChatGPT request, select Garmin Hosted Demo and actually call list_activities (limit 1), get_activity_details (ID 1), get_health_history (sleep), get_training_summary (week) and get_daily_snapshot (compact). Use 2026-11-03 for each date or range boundary. Require five synthetic results and sleepScore 83 from get_health_history. Record pass/fail only.
6. In Cloudflare Deployments, roll back to 12c66b94-1470-4d28-9527-997eb59102d2 and confirm 100% traffic. Repeat only the sleep-history read. Require synthetic sleepScore 82.

## Deployment credentials

Cloudflare's dashboard offers an external CI/CD token restricted to this Worker. Its documented purpose is deployment. I found no verification that it can be constrained to version upload while denying promotion. The managed Builds setup previously offered a broader account token. Keep either out of the general Codex environment. Continue dashboard promotion and rollback. A recurring uploader needs a supported authorization boundary that separately denies promotion, verified before any token is installed. See [Cloudflare Builds configuration](https://developers.cloudflare.com/workers/ci-cd/builds/configuration/) and [version management](https://developers.cloudflare.com/workers/versions-and-deployments/).

## Offline analysis

The offline analysis_tools directory is tested on generated FIT bytes and synthetic provider records. No Worker imports it. From the repository root, install analysis_tools/requirements.txt and run python -m unittest discover -s analysis_tools. Original FIT integrity is checked using the official Garmin SDK. The parser accepts raw FIT bytes only and projects permitted numeric fields, avoiding location and device identifiers. Heart-rate zones are recalculated from supplied boundaries. Drift is a calculated comparison of speed/heart-rate efficiency in two halves with at least 20 minutes total and 80% paired coverage in each half. It assumes a comparable steady effort and excludes long gaps. Uploads, fetching real FIT files, automatic workout matching and official Garmin training-load reconstruction are outside this draft.
