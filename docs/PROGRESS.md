# Progress log: transit-reliability
<!-- plog:v1 -->

## Overview
Seattle (King County Metro) bus reliability analytics and arrival prediction, also a data engineering learning project. As of the last results (2026-11-01) the offline XGBoost model scored 94.0% on the WMATA window measure against 84.6% for the agency; it is not yet running live.

## Entries
<!-- Newest at the bottom. Format is read by the HTML view; see ~/.claude/rules/progress-log.md -->

### 2026-12-14 · Keepalive for scheduled workflows
- **Asked:** Stop GitHub from disabling scheduled workflows after 60 idle days
- **Decision:** Added monthly keepalive workflow that re-enables itself via the API, and pushed to main
  - Why: Last commit was 2026-11-01; cutoff would be about 2026-12-31. API call needs only actions:write
  - Rejected: Cron empty commits: pollute history and need contents:write
- **Problem:** First manual run returned 404 right after push
- **Fix:** GitHub needed a few seconds to register the file; retry worked
- **Result:** Manual run succeeded. Push resets the timer to about mid-February; whether the API call counts as activity is unverified, check after 2026-12-31

### 2026-12-27 · Service is down and left down for now
- **Asked:** Note why the service is down and what has to happen to bring it back
- **Problem:** The shared Databricks token expired on 2026-11-13. The Databricks jobs had already stopped on 2026-11-02, probably because of the free usage limit, which is not confirmed
- **Decision:** Leave it down
  - Why: The service is not needed at the moment
- **Result:** Cause and steps are in docs/status/2026-12-27-service-down.md. The dispatcher's watchdog and weather timers were removed and deployed

### 2026-12-27 · Scheduled parts switched off
- **Asked:** Take down the transit deployment, from the Workers to the rest
- **Decision:** Removed the Worker timers, disabled seven GitHub workflows and paused three Databricks jobs
  - Why: Everything can be switched on again, and nothing keeps failing in the meantime
  - Rejected: Deleting the Workers, which would also delete their secrets

### 2026-12-27 · Public page marked as paused
- **Asked:** Keep the page but mark it as paused
- **Decision:** Show a paused notice with the date of the last data, and publish with a separate workflow that reuses the data files already on the page
  - Why: The usual workflow needs Databricks, which has no token now
- **Result:** The live map still works, because the relay reads the agency's feed directly

## Known issues
- [ ] Service is down: follow docs/status/2026-12-27-service-down.md to bring it back
- [ ] Check the model-vs-agency comparison is fair: agency trip updates are pulled once a minute, vehicle positions (the model's input) every 20 s. Rescore with model inputs delayed 60 s.
<!-- - [ ] open item   - [x] closed item -->

## Restart
Read `docs/status/` (newest) and `docs/commands.md`. Local checks:

```bash
uv run --group dev python -m pytest -q
uv run --group dev python -m ruff check .
uv run --group dev python -m mypy src tests
```
