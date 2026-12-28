# Project status: the service is down, and how to bring it back

Date: 2026-12-27. The owner does not need the service at the moment and chose to leave it down.

## What is down

No new bus data has been saved since 2026-11-13, and the charts on the public page are from 2026-11-02. The data collected
from 2026-10-13 to 2026-11-13 is still in the landing volume.

## Why

Two separate things stopped, 11 days apart.

1. **The jobs inside Databricks last started on 2026-11-02 at 17:00 UTC.** Their schedules are still switched on and
   the last ingest run succeeded. The cause is not confirmed. The likely one is the Free Edition usage limit: job
   compute was 46.4 units on 2026-11-01, against about 36 on each of the three days before.
2. **The Databricks access token expired on 2026-11-13 at 18:39 UTC**, exactly 31 days after it was created. The
   audit log shows only this one token, so the Cloudflare collector and the GitHub workflows must have shared it,
   although `docs/runbook.md` describes two. Both lost access within seven minutes. The account has no token now.

On 2026-12-27 the SQL warehouse first refused to start ("Serverless Compute ... is disabled in global warehouse
config") and then started normally a few minutes later from the Databricks page.

The schedules came back by themselves that evening, after the owner signed in: the monitor job started at 23:12 Seattle
time, its first run since 2026-11-02, just before it was paused. It failed in `hourly_checks`; its output was not read,
but the newest data was six weeks old by then.

## What was switched off on 2026-12-27

- The timers of `transit-collector` and `transit-dispatcher`. Both Workers and their secrets are still on Cloudflare.
- The GitHub workflows `daily_gtfs_static`, `events`, `incidents`, `keepalive`, `publish_site`, `watchdog` and `weather`.
  `pr` and `deploy` are still on, because they run only for a change or by hand.
- The schedules of the three production jobs in Databricks (ingest, monitor and silver).

The relay Worker `transit-relay` and the public page stay up. The relay uses no Cloudflare timer and needs no
Databricks access, so the live map still works. The page says that the project is paused and shows its last data. To
publish a change to it during the pause, run `gh workflow run publish_paused.yml`.

## How to bring it back

1. In Databricks, start the Serverless Starter Warehouse to confirm that compute works.
2. Create two tokens under Settings, Developer, Access tokens: `github` and `collector`. Choose a long lifetime
   (the workspace allows up to 730 days) and write both expiry dates in `docs/runbook.md`.
3. Store them. Each command asks for the value, so it never appears on screen or in the repository:

   ```bash
   gh secret set DATABRICKS_TOKEN --repo enpuyou/transit-reliability
   cd workers/dispatcher && ./node_modules/.bin/wrangler secret put DATABRICKS_TOKEN --name transit-collector
   ```

   If Wrangler is signed out, a full `wrangler login` was refused twice on 2026-12-27, and this shorter one worked:
   `./node_modules/.bin/wrangler login --scopes account:read user:read workers_scripts:write`
4. Switch everything on again:
   - Put the `crons` lines back in `workers/collector/wrangler.toml` and `workers/dispatcher/wrangler.toml` (each file
     has the old line in a comment), and run `./node_modules/.bin/wrangler deploy` in both folders. The dispatcher
     used to have timers for the watchdog and weather too; commit `ca3a73e` shows them.
   - Run `gh workflow enable <name>.yml` for each workflow listed above.
   - Resume the three production jobs in Databricks, under Jobs, or deploy the bundle.
5. Check that new files arrive in `vehicle_positions` within a few minutes (`docs/commands.md`).
6. See whether the ingest job starts at the next half hour. If it does not, run it by hand and read the error.
   Consider running it every few hours instead of every 30 minutes, to stay under the usage limit
   (`resources/ingest_job.yml`).
7. Set `PAUSED` to `false` in `site/app.js`, push it, run `gh workflow run publish_site.yml`, and check that the page shows today's date.
8. Decide whether the watchdog needs its timer back, since it is what reports an outage promptly.

The bus feeds overwrite themselves, so the days after 2026-11-13 cannot be collected afterwards.
