# Garmin Personal Connect

The Cloudflare Worker in `cloud/src` is synthetic-only. It serves five read-only MCP tools, validates the Auth0 issuer, audience, client, user, scope, expiration and signature, and contains no Garmin credentials or real data. The separate `windows/server` code is the existing local fallback.

## Development

Use Python 3.12 and Node.js 22 or later. From the repository root run:

```sh
python -m pip install -r windows/server/requirements.txt
python -m unittest discover -s windows/server -p 'test_*.py'
cd cloud
npm ci
npm exec -- wrangler deploy --dry-run --config wrangler.toml
```

For the loopback smoke test, start `npm exec -- wrangler dev --local --config wrangler.portable.toml`, then run `python verify.py` in `cloud`. This uses a public synthetic fixture marker and the production configuration must never point at that adapter.

For hosted release checks from your phone, use the authenticated synthetic MCP connection and record the sleep score for November 3, 2026 before promotion, after promotion, and after rollback.

## Production approval and rollback

GitHub Actions only tests and validates the bundle. It has no deployment credentials. The Cloudflare account owner reviews a specific passing commit from their phone before approving production in Cloudflare. Keep preview URLs and automatic production promotion off. Do not enable a Cloudflare Git integration until its production build is configured to upload a version without assigning traffic and this behavior is verified. Confirm the uploaded version retains all existing OAuth bindings before promotion. GitHub Free does not supply protected private deployment environments with required reviewers.

Record the last verified version in Cloudflare before any deployment. To roll back, select that version in the Worker's Deployments panel and use Rollback. The existing authenticated route, issuer and single-user policy are production settings. The checked-in Wrangler file deliberately omits their values and preserves existing variables. Keep live Garmin cloud access disabled pending written Garmin clarification and explicit owner approval.

