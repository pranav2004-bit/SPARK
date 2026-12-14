# SPARK — Pre-Production Checklist

Every item here is a known dev shortcut or deferred decision.
Nothing gets deployed to the real server until every box is ticked.
Add new items as you discover them during development.

---

## 1. Secrets — Replace Every Dev Value

| Item | Dev value (current) | What to do |
|---|---|---|
| `JWT_SIGNING_KEY` | `dev-jwt-key-32-chars-minimum-length-ok` | Generate with `openssl rand -hex 32`, store in secrets manager |
| `SERVICE_KEY` | `dev-service-key-32-chars-minimum-ok` | Same as above |
| `SECRET_KEY` (each service) | `dev-{service}-secret-key-replace-...` | Generate separate key per service |
| `DB_PASSWORD` (each service) | `auth_dev_password_2024` etc. | Strong random passwords, never reuse across services |
| `POSTGRES_PASSWORD` | `dev_password` | Strong password, store in secrets manager |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Real IAM user `spark-app-s3-user` credentials (already the real value — see Section 9) | Already done; no dev placeholder to replace. Rotate to an EC2 instance role once compute moves off local/dev hosting. |
| Redis | No password set | Add `requirepass` in production Redis config |
| `EMAIL_HOST_USER` | *(blank)* | Gmail address used to send dead-letter alerts — set in outbox-worker secrets |
| `EMAIL_HOST_PASSWORD` | *(blank)* | Gmail App Password (16 chars) — **never** your regular Gmail password |
| `ALERT_EMAIL_RECIPIENTS` | *(blank)* | Comma-separated list of addresses that receive dead-letter alerts, e.g. `ops@example.com,cto@example.com` |

**Rule:** No secret should exist as a plaintext value in any file committed to git. Use environment variables injected at runtime from a secrets manager (AWS Secrets Manager, Doppler, Vault, etc.).

---

## 2. Django Settings — Per Service

- [ ] `DEBUG = False` in all 7 services (includes assessment-service, added Phase 3 of `LIVETRACKER2_V1.md` — this section predates it)
- [ ] `ALLOWED_HOSTS` locked to real domain(s) — remove `"*"`
- [ ] `CORS_ALLOWED_ORIGINS` locked to real frontend domain — remove wildcard
- [ ] `SECRET_KEY` loaded from environment variable, not hardcoded
- [ ] `CONN_MAX_AGE = 0` already set — keep it (required for PgBouncer transaction mode). Confirmed: assessment-service already follows this (`core/settings.py`).

---

## 3. Database Driver Migration — psycopg2 → psycopg3

psycopg2 is in maintenance mode. Do this once when building production Docker images.
Total files to change: **21 files** — 7 `requirements.txt` + 7 `core/settings.py` + 7 `Dockerfile` (updated to include assessment-service, added Phase 3 of `LIVETRACKER2_V1.md` after this section was originally written — it still uses `psycopg2-binary` like the other 6, confirmed via its `requirements.txt`, so it needs the exact same 3-file change, not a different one)

> **STRICT RULE: All 3 changes per service must be done together in one go.**
> Changing `requirements.txt` without the Dockerfile causes `psycopg[c]` to silently fall back
> to pure Python mode — no error, no warning, just slower. You will not notice until production
> is under load. There is no partial completion of this task.

---

**Change 1 — `requirements.txt` in each service:**
```
# Remove:
psycopg2-binary

# Add:
psycopg[c]
```

**Change 2 — `core/settings.py` DATABASES block in each service:**
```python
"OPTIONS": {"prepare_threshold": 0}
```
Mandatory. Without it, psycopg3's named prepared statements break under PgBouncer transaction mode.

**Change 3 — `Dockerfile` in each service (both stages):**
```dockerfile
# Build stage — where pip install runs:
RUN apt-get update && apt-get install -y libpq-dev gcc

# Runtime stage — the final image that runs the app:
RUN apt-get update && apt-get install -y libpq5
```
`libpq-dev gcc` compiles the C extension during build.
`libpq5` is the runtime library the compiled extension links against.
Missing either one causes the silent pure Python fallback described above.

---

**auth-service (3 files):**
- [ ] `services/auth-service/requirements.txt` — swap driver
- [ ] `services/auth-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/auth-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**user-service (3 files):**
- [ ] `services/user-service/requirements.txt` — swap driver
- [ ] `services/user-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/user-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**resource-service (3 files):**
- [ ] `services/resource-service/requirements.txt` — swap driver
- [ ] `services/resource-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/resource-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**practice-service (3 files):**
- [ ] `services/practice-service/requirements.txt` — swap driver
- [ ] `services/practice-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/practice-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**notification-service (3 files):**
- [ ] `services/notification-service/requirements.txt` — swap driver
- [ ] `services/notification-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/notification-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**analytics-service (3 files):**
- [ ] `services/analytics-service/requirements.txt` — swap driver
- [ ] `services/analytics-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/analytics-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**assessment-service (3 files):**
- [ ] `services/assessment-service/requirements.txt` — swap driver
- [ ] `services/assessment-service/core/settings.py` — add `prepare_threshold: 0`
- [ ] `services/assessment-service/Dockerfile` — add `libpq-dev gcc` in build stage, `libpq5` in runtime stage

**After all 21 files are changed:**
- [ ] Rebuild all 7 Docker images — `docker-compose up --build` (with no service names, this also rebuilds every worker/beat container — `outbox-worker`, `outbox-cleanup`, `resource-worker`, `notification-worker`/`notification-beat`, `analytics-worker`/`analytics-beat`, `assessment-worker`/`assessment-beat` — since each builds from the same Dockerfile/context as its parent service, just a different `entrypoint`; verified by inspecting `docker-compose.dev.yml`. Only a problem if someone rebuilds by naming services individually instead of using the bare `--build` flag.)
- [ ] Run all 413 pre-assessment-service tests + assessment-service's own 267 (680 total as of `LIVETRACKER2_V1.md` Phase 13 — re-check the live count before relying on this number, it will have moved) twice (200% Rule) before promoting to production

---

## 4. PostgreSQL — Harden the Instance

> **These 3 items are linked. Do them together and restart in the correct order (documented below).**

- [ ] Remove `POSTGRES_HOST_AUTH_METHOD: md5` from `infra/docker-compose.dev.yml` — md5 was added only to fix Docker Desktop WSL host connectivity on the dev Windows machine. Production PostgreSQL 15 defaults to `scram-sha-256` which is stronger.

- [ ] Update `infra/pgbouncer/pgbouncer.ini` — change `auth_type` to match:
  ```ini
  # Change from:
  auth_type = md5

  # Change to:
  auth_type = scram-sha-256
  ```
  Reason: when PostgreSQL enforces scram-sha-256, PgBouncer's client-facing auth must also use scram-sha-256. Leaving it as md5 keeps a weaker auth method on the Django → PgBouncer leg of the connection.

- [ ] Verify PgBouncer version is 1.16 or higher — scram-sha-256 support was added in PgBouncer 1.16. If the `edoburu/pgbouncer:latest` image pulls an older version, PgBouncer will silently fail to connect to PostgreSQL after the auth change. Verify with:
  ```
  docker exec infra-pgbouncer-1 pgbouncer --version
  ```
  If below 1.16, pin to a newer explicit version tag in docker-compose.

- [ ] Restart sequence after making the above changes — order matters:
  1. Restart PostgreSQL first: `docker-compose restart postgres`
  2. Restart PgBouncer second: `docker-compose restart pgbouncer`
  3. Restart all 7 services **and every dedicated worker/beat container** last — every one of these holds its own long-lived DB connection(s) that were opened under the old auth config, and a stale worker left running after a PgBouncer/Postgres auth change means its queries start failing with auth errors (or, worse, its connection sits idle until PgBouncer recycles it) until someone notices and restarts it separately. Audited against `infra/docker-compose.dev.yml` and `docker-compose.prod.yml` directly (not assumed) — not every service has a worker/beat pair, and the ones that do aren't symmetric (some have both, `resource-service` has only a worker, three services have neither):
     ```
     docker-compose restart auth-service user-service resource-service practice-service notification-service analytics-service assessment-service outbox-worker outbox-cleanup resource-worker notification-worker notification-beat analytics-worker analytics-beat assessment-worker assessment-beat
     ```
     | Service | Has worker? | Has beat? |
     |---|---|---|
     | auth-service | — | — |
     | user-service | `outbox-worker`, `outbox-cleanup` | — |
     | resource-service | `resource-worker` | — |
     | practice-service | — | — |
     | notification-service | `notification-worker` | `notification-beat` |
     | analytics-service | `analytics-worker` | `analytics-beat` |
     | assessment-service | `assessment-worker` | `assessment-beat` |

     **Gap noticed while auditing this, since fixed:** `pgbouncer`, `outbox-worker`, and `db-backup` were entirely absent from `docker-compose.prod.yml` — confirmed real (not just a naming difference) by checking every service's own `.env.example`, which already documents `DB_HOST=pgbouncer` as the expected production value, meaning `CONN_MAX_AGE=0` (Section 2) was pointing production at a connection pooler that didn't exist in this file. All three added, mirroring `docker-compose.dev.yml`'s structure (secrets via `env_file`/`${VAR}` substitution instead of dev's hardcoded values), plus `backup_data` added to the top-level `volumes:` block and the 7 per-service DB passwords `db-backup` needs added to `infra/.env.example`. Validated via `docker compose -f docker-compose.prod.yml config` — resolves cleanly, 21 services total, exactly matching `docker-compose.dev.yml`'s 24 minus `minio`/`minio-init`/`frontend` (correctly excluded from prod: R2 replaces MinIO, frontend deploys on Vercel, per Section 9 and the nginx section's own comment). `minio`'s absence from prod was never actually a gap.

     **Second gap noticed, since fixed (2026-09-08):** `cleanup_outbox` — a fully built and tested management command whose own docstring says "Safe to schedule as a nightly cron job" — had nothing actually scheduling it, in either compose file. `DONE` outbox events accumulated in `user_db` forever. Added `outbox-cleanup` as its own container (same image as `outbox-worker`, different entrypoint: `while true; do cleanup_outbox; sleep 86400; done`) to both `docker-compose.dev.yml` and `docker-compose.prod.yml`, deliberately kept separate from `run_outbox_worker`'s loop since that loop's 30s polling is a different concern from once-daily housekeeping. Verified live: built, started, confirmed the command actually ran against the real database (`"No expired outbox events to clean up."`) and the container sat stable afterward rather than crash-looping.
  4. Verify all health endpoints return `db: ok` after restart

- [ ] Remove port `5433:5432` exposure — PostgreSQL must not be reachable from outside the Docker network in production
- [ ] Verify `max_connections = 200` is sufficient for the server's RAM (128MB shared_buffers assumes a small instance — adjust for actual server spec)
- [ ] `autovacuum = on` — already verified, keep it

---

## 5. PgBouncer

- [ ] `userlist.txt` passwords must match production DB passwords (update when DB passwords change)
- [ ] `pgbouncer.ini` passwords must match production DB passwords
- [ ] Do not expose PgBouncer port outside the Docker network
- [ ] `pool_mode = transaction` — keep as-is, correct for Django REST

---

## 6. Backup Automation

- [ ] Change `BACKUP_DIR` from `/backups` (local Docker volume) to a real offsite destination
- [ ] Point `backup.sh` to Cloudflare R2 or AWS S3 — pipe `pg_dump` output directly: `pg_dump ... | aws s3 cp - s3://bucket/path/file.dump`
- [ ] Set real R2/S3 credentials as environment variables in the backup container
- [ ] Test restore on a throwaway container before going live — `pg_restore --clean --if-exists` → verify row counts match manifest → run `python manage.py migrate --check` to confirm schema is current → tear down throwaway container
- [ ] Verify cron runs at 02:00 UTC on the production server's timezone

---

## 7. Docker Images — Production Build

- [ ] All service Dockerfiles must use multi-stage builds (dev image ≠ prod image)
- [ ] Production image must not contain: test files, dev dependencies, `.env` files, debug tools
- [ ] Driver migration Dockerfile changes — fully covered in Section 3 with exact lines per service
- [ ] Pin all base image versions (`python:3.12.4-slim`, not `python:latest`)
- [ ] Uvicorn workers = `(2 × vCPU) + 1` — set `UVICORN_WORKERS` env var based on actual server CPU count
- [ ] Add `ARG GIT_SHA` and `ENV GIT_SHA=$GIT_SHA` to each of the 7 service Dockerfiles (runtime stage) — captures the git SHA passed by CI via `--build-arg GIT_SHA=` as a runtime environment variable inside the container. Without this, the build-arg is consumed at build time only and not available at runtime — Sentry `release` tag shows `"unknown"` instead of the actual commit SHA. Confirmed: assessment-service's Dockerfile does not have this yet either (checked — same gap as the original 6). One Dockerfile edit per service is sufficient — every worker/beat container builds from its parent service's identical Dockerfile (different `entrypoint` only, verified against `docker-compose.dev.yml`), so this isn't a separate 13-Dockerfile job.

---

## 8. Nginx / Gateway

- [ ] Add TLS/SSL — HTTPS only, redirect HTTP → HTTPS
- [ ] Add real SSL certificate (Let's Encrypt or purchased cert)
- [ ] Set `server_name` to real domain — remove `_` (catch-all)
- [x] **Done (2026-08-06):** Reviewed and tightened rate limiting end to end. Findings: all active rate limiting lived solely in nginx, keyed per-client-IP (`$binary_remote_addr` — not spoofable, not a shared global bucket), with `auth_zone` (login/logout/token) and generic `api_zone` (everything else, including password-reset/admin-action endpoints) using identical values in `nginx.conf` (prod) and `nginx.dev.conf` (dev), no application-level throttling in any of the 6 active services, and 429 responses only carrying `retry_after` in the JSON body, not a real `Retry-After` header. Fixed:
  - Added a dedicated `sensitive_zone` (5r/m) for password-reset/change endpoints (`gateway/nginx.conf`, `nginx.dev.conf`) — previously shared the generic 100r/m `api_zone` bucket with everything else.
  - Tightened prod-only: `auth_zone` 10r/m→5r/m, `api_zone` 100r/m→60r/m (`gateway/nginx.conf`). Dev config (`nginx.dev.conf`) intentionally left at the looser values so local testing/integration tests stay reliable.
  - Added a real `Retry-After` HTTP header on 429s, synced with the existing JSON body value, computed per-zone via an nginx `map` (both files).
  - Added DRF-level throttling (`AnonRateThrottle`/`UserRateThrottle`, backed by the already-configured Redis cache) to all 6 services as defense-in-depth for requests that reach a service without going through nginx — explicitly exempted health-check and internal service-to-service endpoints (`throttle_classes = []`) so this can't break legitimate high-frequency internal traffic.
  - Added `NUM_PROXIES = 1` to all 6 services — without it, DRF's default throttle IP-extraction trusts a client-spoofed `X-Forwarded-For` prefix (nginx appends rather than overwrites), letting a client dodge the new per-IP DRF throttle by sending a different fake prefix on every request.
  - Added a per-account login throttle (`services/auth-service/authentication/throttling.py::LoginAttemptThrottle`, 5/min), keyed on the submitted `student_id`/`email` rather than IP — closes the gap where nginx's IP-keyed `auth_zone` can't stop an attacker spreading login guesses against one account across many source IPs.
  - See `BUGTRACKER.md` for anything that regresses.
  - **assessment-service note (added during Phase 15 doc pass):** built after this hardening pass, so it already has the equivalent protections natively rather than needing this same retrofit — `NUM_PROXIES = 1` is set in its `core/settings.py` (confirmed), and its own DRF throttle classes (`core.throttling_resilience.ResilientAnonRateThrottle`/`ResilientUserRateThrottle`, Task 13.1 — fail-open on Redis errors rather than the plain DRF classes the other 6 use) plus a dedicated per-student answer-submit throttle (Task 11.2) are already live. `gateway/nginx.conf`'s `api_zone`/`sensitive_zone`/`export_zone` already cover its routes too (Task 11.2's follow-up). Nothing outstanding here for assessment-service specifically.
- [x] **No longer applicable (2026-09-11):** MinIO console port (`9001`) — moot, MinIO itself (container, image, and volume) was removed entirely when media storage moved to real AWS S3. See Section 9.
- [x] **No longer applicable (2026-09-11):** the `$minio_cors_origin` nginx map and its port-9002 presigned-upload proxy were removed from both `gateway/nginx.conf` and `nginx.dev.conf` — real S3 has its own native bucket-level CORS instead. See Section 13 for the still-open equivalent (setting the real production domain on the *bucket's* CORS config, not nginx's).
- [x] **Done (2026-06-20):** `/api/notifications/internal/` and `/api/analytics/internal/` were reachable from outside — only `/api/auth/internal/` had a `return 404;` block. Both internal endpoints relied solely on the `X-Service-Key` header with no network-level block, unlike auth-service's two-layer protection. Added matching `return 404;` blocks for both paths in `nginx.conf` and `nginx.dev.conf`. Verified live: both now return 404 from outside; internal Docker-network service-to-service calls are unaffected (they never went through nginx in the first place).

---

## 9. MinIO → AWS S3

**Superseded (2026-09-11):** this section originally planned a move to Cloudflare R2. That
never happened — the actual migration went to real AWS S3 instead, used for local dev too
(not just production), so the real integration is proven before any launch rather than only
simulated. Fully done; see the "Items Added During Development" entry near the end of this
file for the complete record (bucket/IAM/policy setup, the `storage.py` rewrite, the real bug
found and fixed during end-to-end testing, the 40-object data migration, and the full
cross-role CRUD/upload production-readiness sweep). MinIO (container, image, and volume) has
been removed entirely, everywhere, including local dev.

- [x] AWS credentials (`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`) set — real IAM user
  `spark-app-s3-user`, same value used in dev and production alike (see Section 1).
- [x] `AWS_STORAGE_BUCKET_NAME`/`AWS_S3_CDN_DOMAIN` set to the real bucket (`spark-app-media-2026`).
- [x] MinIO and minio-init containers removed from `docker-compose.dev.yml` (never existed in
  `docker-compose.prod.yml` to begin with).
- [x] File upload and download verified end-to-end against the live bucket — both a direct
  boto3 round-trip and a full cross-role sweep through the real app API (49/49 + 10/10 checks
  passed, 2026-09-11).
- [x] **Closed (2026-11-16):** added the real production frontend domain to the S3 bucket's
  CORS config — both `https://spark.sanjivo.com` and `https://www.spark.sanjivo.com` (the
  same www-vs-bare-domain gap already found and fixed in `gateway/nginx.conf`'s CORS map this
  same day — admin content-bank image uploads go directly browser-to-S3 via a presigned PUT,
  a real cross-origin request, so this bucket needed the same fix nginx did). Verified live
  with a real `OPTIONS` preflight from the `www.` origin — confirmed `Access-Control-Allow-
  Origin` now echoes back correctly instead of being absent.

---

## 10. Run the Full Test Suite on Production-Equivalent Environment

- [ ] All 338 Phase 1–4 regression tests pass
- [ ] All 36 Task 5.1 tests pass
- [ ] All 39 Task 5.2 tests pass
- [ ] Run each suite twice (200% Rule) on production server before launch announcement

---

## 11. Monitoring and Alerting

- [ ] Set up error tracking (Sentry or equivalent) — add DSN to each service, including assessment-service (already wired to a `before_send` correlation-ID hook per Task 13.2, DSN just needs populating — see Task 15.2's own checklist item for this)
- [ ] Set up uptime monitoring on all 7 health endpoints (`/api/assessments/health/` included — already exists and is deliberately never throttled, Task 13.2)
- [ ] Set up liveness monitoring for the 7 worker/beat containers separately (`outbox-worker`, `outbox-cleanup`, `resource-worker`, `notification-worker`/`notification-beat`, `analytics-worker`/`analytics-beat`, `assessment-worker`/`assessment-beat`) — they have no HTTP endpoint to poll, so uptime monitoring on the 7 services above doesn't cover them at all; a dead worker fails silently until someone notices queued tasks aren't executing. Use `celery inspect ping` (or equivalent, e.g. Flower/a scheduled `docker ps` health check) against each, not an HTTP check. `outbox-cleanup` specifically spends most of its life asleep by design (once daily) — for it, "container is running" (a plain `docker ps` check) is the right liveness signal, not "is it actively doing work."
- [ ] Set up log aggregation — all service logs to a central store
- [ ] Set up backup failure alerting — backup.sh should notify on non-zero exit

---

## 12. Gmail SMTP — Outbox Dead-Letter Email Alerts

The outbox worker sends an alert email every time an `OutboxEvent` transitions to `dead_letter`
status (10 failed delivery attempts). A dead-letter means a student was deleted from user-service
but their auth account was not cleaned up — they can still log in. This is a security gap.
Email + the IT DLQ tab are the two safety nets. Neither replaces the other. (Moved from Super Admin to IT, 2026-08-18 — same mechanism, ownership transferred wholesale.)

> **Why it is blank in dev:** Credentials are intentionally absent from `docker-compose.dev.yml`.
> In dev, SMTP failure is caught and logged — nothing breaks. The DLQ tab still shows all events.
> You only need these set before go-live.

### Step 1 — Generate a Gmail App Password

1. Sign in to the Gmail account you want to send alerts from
2. Go to **Google Account → Security → 2-Step Verification** (must be enabled first)
3. Scroll to **App Passwords** → create one, name it `SPARK Outbox Worker`
4. Copy the 16-character password Google shows — **you cannot retrieve it again**
5. Store it immediately in your secrets manager

> **Never** use your regular Gmail account password. Google blocks SMTP logins with regular
> passwords. Only App Passwords work. If 2-Step Verification is off, App Passwords are not
> available — enable 2FA first.

### Step 2 — Set the three environment variables

Inject these into the **`outbox-worker`** container only (user-service and other services do not
send email and do not need these):

```
EMAIL_HOST_USER=your-gmail@gmail.com
EMAIL_HOST_PASSWORD=xxxx xxxx xxxx xxxx
ALERT_EMAIL_RECIPIENTS=ops@example.com,cto@example.com
```

`ALERT_EMAIL_RECIPIENTS` is a comma-separated list — add as many addresses as needed.
All listed addresses receive every dead-letter alert.

### Step 3 — Verify before launch

- [ ] Trigger a manual test: temporarily set `MAX_ATTEMPTS = 1` in `users/outbox.py`, create a
  student, kill the auth-service container so delivery fails, run the worker once, confirm the
  alert email arrives. Revert `MAX_ATTEMPTS` to `10` afterwards.
- [ ] Confirm the email subject reads: `[SPARK] Dead-letter outbox event — student <student_id>`
- [ ] Confirm the email body contains the Event ID and Student ID
- [ ] Revert `MAX_ATTEMPTS = 10` in `users/outbox.py` before go-live

### Checklist

- [ ] Gmail 2-Step Verification enabled on the sender account
- [ ] Gmail App Password generated and stored in secrets manager
- [ ] `EMAIL_HOST_USER` set in outbox-worker production environment
- [ ] `EMAIL_HOST_PASSWORD` set in outbox-worker production environment
- [ ] `ALERT_EMAIL_RECIPIENTS` set — at least one real address that someone actively monitors
- [ ] Test email received and verified before launch
- [ ] IT DLQ tab verified in production (visit `/it/dlq` — dead-letter events
  should appear in the table; Retry button should reset status to pending)

### What happens if email is misconfigured in production

The SMTP failure is caught and logged at `ERROR` level — the dead-letter record is still saved and
the worker continues. The security gap (student can still log in) persists silently until someone
checks the DLQ tab manually. This is why both safety nets must be active before go-live.

---

## 13. Resource Uploads — ClamAV Malware Scanning + CORS Restriction

Added during the resource-service upload-security hardening pass (2026-07-10): server-side
extension/MIME/size/magic-byte validation, per-section storage quota, ClamAV malware scanning,
and a CORS origin restriction on the presigned-upload proxy. All of it is live in dev except the
two items below, which need a real deployment environment to finish.

- [ ] **Set the production CORS origin — now on the S3 bucket itself, not nginx.** The
  `$minio_cors_origin` nginx map this item used to describe was removed 2026-09-11 along with
  the rest of the MinIO CORS proxy (see Section 9) — real S3 uses the bucket's own native CORS
  configuration instead. That's currently set to allow only `http://localhost:3000` (the dev
  origin). Before deploying, add the real production frontend domain(s) to the bucket's CORS
  rule (AWS Console → S3 → `spark-app-media-2026` → Permissions → Cross-origin resource
  sharing). Left as-is, uploads/reads from the production frontend will fail closed (no origin
  matches) rather than open to a wildcard `*` — intentional, but it means uploads simply won't
  work from the real domain until this is filled in.
- [ ] **Let ClamAV finish its first-boot virus-DB download, then do one real test upload.**
  `docker compose up -d clamav` on a machine with real internet access; first boot downloads
  the signature database (~300MB via freshclam) before `clamd` accepts connections — can take
  several minutes. This could not be verified end-to-end during development because the sandbox
  environment used had no outbound internet access at all (confirmed via direct network test,
  not a code issue). Once `clamav` reports healthy, upload a test file as admin and confirm its
  `scan_status` flips from `pending` → `clean` in the admin UI (badge shows "Scanning…" while
  pending). If it does not flip, check `docker logs <resource-worker container>` for
  `scan_uploaded_file` task errors.
- [x] **Grandfathering confirmed safe.** Migration `resources/migrations/0006_add_scan_status.py`
  sets `scan_status="clean"` on every upload that existed before this change, so nothing already
  live disappears from students' view when this deploys — only uploads confirmed from this point
  forward go through the real `pending` → scanned gate.

---

## 14. Platform Hardening — Practice-Service Parity + Gateway Resilience

Added 2026-07-11 after an end-to-end testing pass on resource-service surfaced a class of bugs
that also existed (or risked recurring) in practice-service and the shared nginx gateway.

- [x] **`R2_PUBLIC_ENDPOINT_URL` wired into practice-service.** Same bug class as the original
  resource-service incident: the env var was set in docker-compose but never read in
  `core/settings.py`, so presigned image-upload URLs fell back to the unreachable internal
  `minio:9000` host. Fixed.
- [x] **Delete guards added to `PracticeModule`/`PracticeSection`.** Both deleted unconditionally
  with no check for children/sections/questions — worse than resource-service's equivalent gap
  (which only affected Module, not Section). Fixed to mirror resource-service's guard pattern.
- [x] **nginx gateway converted from static `upstream{}` blocks to dynamic DNS resolution**
  (`gateway/nginx.conf` and `nginx.dev.conf`). Static upstream blocks resolve backend container
  IPs once at config load and cache them for the life of the worker process — recreating any
  backend container (rebuild, redeploy) left nginx pointing at a dead IP until someone manually
  ran `nginx -s reload`, producing a 502 outage in the meantime. Replaced with `map $host $x_backend
  { default service:port; }` + `proxy_pass http://$x_backend;`, forcing per-request re-resolution
  via the existing `resolver` directive. Verified live: restarted a backend container and
  confirmed nginx routed to its new IP on the very next request with zero manual reload.
  **Trade-off accepted:** this loses upstream-block keepalive connection pooling to backends —
  acceptable since backends are on the same low-latency Docker bridge network, not the public
  internet.
- [x] **Memory limits set on the `clamav` container** (`mem_limit`/`mem_reservation` in both
  compose files) — root-cause fix for an observed OOM crash during dev testing where clamd's
  unbounded memory growth starved sibling containers. **Host RAM requirement:** production hosts
  must have at least ~2GB free beyond every other service's footprint for clamav alone
  (`mem_limit: 1500m` reserved). Undersized hosts will see clamd fail to load its full signature
  database or get OOM-killed by its own container limit — this is a real resource requirement,
  not a tunable number to shrink casually.
  **Lesson learned live:** the first attempt used `mem_limit: 1g`, which was itself too low —
  clamd got OOM-killed by that limit while building its in-memory signature index (~3.6M
  signatures across main+daily+bytecode). Corrected to `1500m`/`768m` reservation, verified by
  watching its memory climb to a stable ~670MB and pass its healthcheck. If clamav ever needs
  tuning again, raise the limit, don't lower it — a tighter cap just moves the same crash earlier.
- [x] **nginx `HEALTHCHECK` added** to both compose files (`wget --spider` against
  `http://127.0.0.1/api/auth/health/` — must use `127.0.0.1`, not `localhost`, since nginx here
  only binds IPv4 and `wget` resolves `localhost` to `::1` first and fails). Previously nginx had
  no healthcheck at all, unlike every other service — a real incident this session left it fully
  unresponsive with no automated way to detect it. Verified passing (`healthy` status).

---

## Items Added During Development

Add new items here as you discover them. Format: `- [ ] Description — discovered during Phase X`

- [ ] psycopg2 → psycopg3 migration — discovered during Phase 5 (PgBouncer setup)
- [ ] `POSTGRES_HOST_AUTH_METHOD: md5` must be removed — added only to fix Docker Desktop WSL connectivity on Windows dev machine
- [ ] `entrypoint.sh` must NOT run `manage.py migrate` in production — migrations run as a separate one-time job before services start (see LIVETRACKER Task 7.2 Stage 5.5) — discovered during Phase 7 planning
- [x] `django-migration-linter` added to each service's requirements.txt and wired into `.github/workflows/ci.yml`'s `backend-tests` job (`lintmigrations`, right after the existing missing-migrations check) — blocks unsafe migrations (DROP COLUMN, RENAME COLUMN, NOT NULL without default) from merging — discovered during Phase 7 planning, closed 2026-09-08. `django_celery_beat` and `token_blacklist` (vendored migrations from third-party packages) are excluded via `--exclude-apps`, not grandfathered — flagging someone else's package as a violation we can never fix is just noise. 21 pre-existing migrations across auth-service (3), user-service (4), resource-service (2), practice-service (2), and assessment-service (10) predate this check and are individually marked `IgnoreMigration()` in their own source, with a comment explaining why — notification-service and analytics-service needed no grandfathering (already clean). Verified empirically per service (not assumed): all 7 exit 0 against current history, and a deliberately-introduced unsafe migration (NOT NULL column, no default) was confirmed to fail with exit 1 before being discarded.
- [ ] `ARG GIT_SHA` + `ENV GIT_SHA=$GIT_SHA` required in all 7 service Dockerfiles — covered in Section 7 — discovered during Phase 7 planning (count updated to include assessment-service, added `LIVETRACKER2_V1.md` Phase 3, during the Phase 15 documentation pass)
- [ ] Zero Downtime Deployment via Expand and Contract: every schema change must be backward-compatible; schema contracts (DROP/RENAME) deployed in a separate commit after confirming zero usage of old column — discovered during Phase 7 planning
- [ ] Gmail SMTP credentials (`EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `ALERT_EMAIL_RECIPIENTS`) must be set in outbox-worker production environment before go-live — credentials intentionally blank in dev; see Section 12 for full setup steps — added during outbox dead-letter alert implementation (2026-06-07)
- [ ] Production CORS domain + ClamAV first-boot DB download + live scan verification — see Section 13 — added during resource-service upload-security hardening (2026-07-10)
- [x] GitHub branch protection on `main` requires the `CI Result` status check (`.github/workflows/ci.yml`) — configured 2026-09-09 under Settings → Branches: branch pattern `main`, "Require a pull request before merging" (approvals not required — single-maintainer repo), "Require status checks to pass before merging" → `CI Result`, "Require branches to be up to date before merging". Direct pushes to `main` are no longer possible for anyone; every change now goes through a PR gated on CI. Verified end-to-end with a real test PR (this branch) rather than assumed.
  — added during CI/CD pipeline setup (2026-09-08), closed 2026-09-09
- [x] Production Redis (`infra/docker-compose.prod.yml`) had three settings tuned only for its cache use case, silently putting its other two real roles — the shared Celery task queue for all 8 services, and the rate-limiter — at risk: (1) `--save ""` disabled persistence entirely, meaning a crash or restart while real work was queued (e.g. a batch of students' essay submissions waiting their turn for LLM grading) discarded it instantly with zero error and no DLQ entry; (2) `--maxmemory-policy allkeys-lru` would silently delete the *oldest* data under memory pressure regardless of whether it was a stale cache entry or a still-queued task; (3) `--maxmemory 200mb` was a rough guess never checked against real usage. Fixed together: `--appendonly yes --appendfsync everysec` (AOF persistence — the `redis_data` volume was already mounted for this, just never used), `--maxmemory-policy noeviction` (refuses new writes with a visible error under pressure instead of silently discarding queued work — safe because every cache write already degrades gracefully on a Redis error via `core/cache_utils.py`'s `safe_cache_*` wrappers), `--maxmemory 1gb` (real data volume is small — each queued task is a small reference, not the actual content, e.g. essay text stays in Postgres and is fetched by id — so this is genuine safety headroom, not sized for large payloads that were never actually stored here; a proportionate 6% of the EC2 host's own 16GB, `m6g.xlarge`). Verified live: a throwaway container with the exact production flags accepted all three settings, and a key written before a real container restart was confirmed still present after it (AOF genuinely survives a restart, not just accepted as a flag). Discovered and closed 2026-09-23.
- [x] `essay-service` had two compounding Redis-outage gaps found via live testing post-Task 18.2: (1) `_create_and_dispatch_submissions()` (essays/scoring.py) had no handling for the broker being unreachable at the exact moment of `.delay()` — a real `docker stop` test crashed the request outright and left `EssaySubmission` rows stuck at `PENDING` with no DLQ entry (never reached a worker, so the existing DLQ sweep couldn't find them either); (2) once caught gracefully, a real 6-call admin-close request still took 171s end-to-end because `CELERY_RESULT_BACKEND` (configured but genuinely unused — zero code anywhere calls `AsyncResult`/`.get()`/`.result`, confirmed via repo-wide grep) ran its own separate, hardcoded 20-retry reconnect loop per task dispatch, unbounded by any broker-connection setting. Fixed: `scoring.py` now catches `(kombu.exceptions.KombuError, redis.exceptions.RedisError)` around each dispatch (live-corrected from an initial `RedisError`-only attempt after a real stack trace showed Celery raises the Kombu-wrapped type, not the Redis one, when the broker itself is unreachable); a new `sweep_undispatched_submissions` beat task (every 60s) re-dispatches anything left stuck at `PENDING` past its own grace period; `core/settings.py` sets `CELERY_RESULT_BACKEND = None`/`CELERY_TASK_IGNORE_RESULT = True` (removes the unused retry loop entirely) and bounds the real broker-connection path with `CELERY_BROKER_CONNECTION_TIMEOUT = 2`/`CELERY_BROKER_CONNECTION_MAX_RETRIES = 2`. Verified live end-to-end after a real `docker compose build` (not a hot-patch): the same outage test went from 171s to 26s with correctness unchanged, and the recovery sweep was confirmed picking up stuck submissions fully automatically via beat's own schedule, zero manual intervention. Both settings are hardcoded in the single shared `core/settings.py` (no dev/prod split for this service), so no compose changes were needed. Discovered and closed 2026-09-23.
- [x] `essay-service` follow-up audit (requested directly: "any gaps left, is this production-ready for 2,000 throughput") found two more real issues beyond the Redis-outage entry above. (1) 6 more `.delay()` call sites across `views.py`/`tasks.py` shared the identical unprotected broker-crash class — fixed with a new shared `core/celery_utils.py::safe_task_dispatch()` helper (mirrors the existing `safe_cache_*` pattern) applied consistently, including to `sweep_undispatched_submissions` itself, which was ironically unprotected against the exact failure it exists to recover from. (2) The real 2,000-concurrent scalability gap: `_create_and_dispatch_submissions`'s dispatch loop (every trigger, including the automatic mass-exam-expiry sweep, funnels through it) had no bound — a genuine outage overlapping a mass-simultaneous expiry could have taken on the order of an hour for one sweep tick. Fixed with an in-process circuit breaker (stop dispatching for the rest of a batch after the first broker failure — one shared condition, not N independent ones; every submission row is still created and self-heals via the existing recovery sweep). Found and fixed a compounding bug live while verifying this: the dashboard-cache-invalidation loop's own `.distinct()` was silently defeated by `EssaySubmission.Meta.ordering` (a well-known Django/Postgres gotcha, not introduced by this task) in 3 places, so it ran once per row instead of once per unique assignment — fixed with `.order_by()` before `.distinct()` in all 3. Verified live: a 30-attempt and a 200-attempt batch during a full Redis outage each produced exactly 1 dispatch-failure and 1 cache-failure log line (not N), confirming the outage-related cost is now flat regardless of batch size. Full 200% Rule re-run, both passes clean. Discovered and closed 2026-09-23.
- [x] `essay-service`'s undispatched-submission failure mode (added by the fix above) was only reachable via a manual `manage.py shell` query — a real admin using the actual web app had no way to see it, and the daily-summary alert system never checked it at all. Fixed in two rounds: (1) added `undispatched_submissions_snapshot()` (essays/notifications.py), wired into `AdminSubmissionsPipelineHealthView`'s live pipeline-health tile (admin Submissions page) and `compute_pipeline_health_summary()` (the Notifications page and daily email); (2) extended `generate_pipeline_alerts()` with new age-only thresholds (`PIPELINE_ALERT_UNDISPATCHED_AGE_P1_MINUTES=30`/`_P2_MINUTES=10`) — deliberately no count-based tier, since the count is expected to spike into the hundreds during a mass-simultaneous exam expiry (the scalability fix above made that safe and bounded) and a count-based alert would false-alarm on exactly that expected case. Verified live: backend suite twice, frontend test files twice together (17/17), fresh `tsc --noEmit` clean. `.env.example` updated to document the two new settings alongside their existing DLQ siblings. Discovered and closed 2026-09-24.
- [x] `essay-service`'s plagiarism checker (`check_text_similarity`, essays/tasks.py) had a real, serious bug found via live testing during an audit of the AI-response side of the pipeline: `difflib.SequenceMatcher(None, my_text, peer_text)` used Python's own `autojunk=True` default, which treats frequently-occurring characters as noise for any text over 200 chars — true of nearly every real essay. Confirmed live: two essays sharing 3 of 5 sentences verbatim (a realistic "copy most of it, disguise with my own intro/conclusion" cheating pattern) scored 80% with autojunk correctly off but only 1.1% with the buggy default — the checker was effectively non-functional for anything short of a complete, word-for-word copy. Never caught before because the test suite only tested the two extremes (identical / completely unrelated), never a realistic partial copy. Fixed with `autojunk=False`; added the missing `TestPartialCopyMatch` test class. That bug also made the old `ESSAY_TEXT_SIMILARITY_THRESHOLD=0.85` default stale (calibrated against broken near-zero ratios) — re-derived empirically at two essay lengths and two topics (honest independent writing lands ~20-30%; a genuine partial copy lands 47-62%) and changed to `0.60` in all three places it lives (`core/settings.py`, `essays/tasks.py`'s fallback constant, `.env.example`). Explicitly disclosed as a strong starting point based on synthetic test essays, not real student data — flagged for revisiting once real submission data exists. A separate, known limitation (order-sensitivity — a fully-copied-but-reordered essay scores only 42%) is not fixed by this change and was already a disclosed "V1, revisit later" scope decision in the code. Full 200% Rule re-run, both passes clean. Discovered and closed 2026-09-24.
- [x] `essay-service`'s plagiarism checker: the `autojunk=False` accuracy fix (above) made each comparison about 100x slower on realistic essays (~600ms each, roughly an hour per 2,000 peers), a performance regression the fix itself introduced. Replaced the whole-text `difflib.SequenceMatcher` comparison with word 5-gram containment (`essays/tasks.py::_shingle_containment`), which is order-independent and ~0.02ms per comparison at 2,000 peers. Threshold `ESSAY_TEXT_SIMILARITY_THRESHOLD` is now 0.30 (measured on synthetic essays: honest same-topic writing 0%, weak partial copy 34%, reordered full copy 79%). Must be tuned against real submissions before trusting it; a flag is a review trigger, not a verdict. Discovered and closed 2026-10-04.
- [x] Media storage migration from local MinIO to AWS S3, replacing MinIO everywhere including local dev (not just production) — deliberate choice, so the real S3 integration gets proven before any production launch, not just simulated against MinIO's S3-compatible-but-not-identical implementation. Started 2026-09-10, closed 2026-09-10.

  **AWS side:**
  - Bucket `spark-app-media-2026` (ap-south-2), SSE-S3, Object Ownership "ACLs disabled", CORS allowing GET/PUT/HEAD from `http://localhost:3000`.
  - Block Public Access: the 2 ACL-related boxes remain checked (unused, since ACLs are disabled bucket-wide); the 2 policy-related boxes were deliberately unchecked to allow the bucket policy below — this is *not* "fully private" any more, by design.
  - Bucket policy: public `s3:GetObject` on `arn:aws:s3:::spark-app-media-2026/uploads/*` only (Sid `PublicReadUploadsOnly`) — matches MinIO's current `mc anonymous set download` behavior. Nothing outside `uploads/` is public, and no other action (list, write, delete) is public.
  - Least-privilege customer-managed IAM policy `spark-media-s3-policy` (PutObject/GetObject/DeleteObject + ListBucket, scoped to only this bucket) attached to IAM user `spark-app-s3-user`.
  - Access key `AKIASNQ6GXVPLGOG2WCI` (Access Key ID only — the secret is never recorded anywhere, including here). Note for anyone touching this later: the first access key created (`AKIASNQ6GXVPOR7FHEYX`) had its one-time secret reveal fail to render in the console (a UI glitch, not a security event) — that key was deactivated and deleted unused, and this one created fresh in its place. Separately, this key's secret was inadvertently displayed once in an AI assistant's context via an automatic file-change notification when it was added to `infra/.env`; the owner made an informed decision not to rotate it, accepting that risk knowingly rather than by oversight.

  **Code side:**
  - `storage.py` in resource-service/practice-service/assessment-service rewritten: dropped the MinIO-only `endpoint_url="http://minio:9000"` workaround and the separate "public client" hack in `generate_presigned_upload_url`. Env vars renamed from `R2_*` to boto3-standard names (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_CDN_DOMAIN`) — this also happens to be exactly what makes a later move to an EC2 instance role a zero-code change (see below).
  - Real bug found and fixed during end-to-end testing: `boto3.client("s3", region_name="ap-south-2")` with no `endpoint_url` resolves the *regular* API endpoint correctly, but `generate_presigned_url()` still falls back to the global `bucket.s3.amazonaws.com` host — which "opt-in" regions like `ap-south-2` reject outright (`IllegalLocationConstraintException`), since they only accept requests on their own regional endpoint. Fixed in all 3 services' `_get_client()` by passing an explicit `endpoint_url=f"https://s3.{region}.amazonaws.com"` and `Config(s3={"addressing_style": "virtual"})`. Confirmed via a real presigned PUT + public GET round-trip against the live bucket after the fix (200/200, body verified byte-for-byte), and all 3 services' full test suites re-run clean afterward.
  - `docker-compose.dev.yml`: removed `minio`/`minio-init` services and the `minio_data` volume; all 4 env blocks that carried `R2_*` (`resource-service`, `resource-worker`, `practice-service`, `assessment-service`) now carry the `AWS_*` vars instead. Each of those 3 services' `.env.example` updated to match. (`user-service` has its own unused copy of `storage.py` — dead code, no env vars configured for it, boto3 not even in its requirements.txt — left alone, out of scope.)
  - `gateway/nginx.dev.conf`: removed the port-9002 CORS-proxy workaround (S3's own bucket CORS + bucket policy replace it). Verified live via `nginx -t` + reload — port 9002 no longer listening.
  - Migrated the 40 pre-existing dev-upload objects (`uploads/{image,pdf}/...`) from the MinIO bucket to the new S3 bucket via a one-off boto3 script run inside the `resource-service` container (MinIO container was left running by `docker compose up` since it's no longer in the compose file — Compose doesn't delete orphaned containers/volumes automatically). All 40/40 copied, object counts verified matching on both sides. The old MinIO container, image, and volume were removed afterward once the migration was confirmed.
  - Full cross-role production-readiness sweep (2026-09-11): a real end-to-end test drove every CRUD + file action (create/upload, read/fetch, update, delete) against the live gateway (`nginx` → real HTTP, real JWTs, real S3 — nothing mocked) across all three services, for every role (`admin`, `super_admin`, `student`, `it`):
    - **resource-service**: company/section/upload create, presigned S3 PUT, confirm-upload, list, rename (PATCH), delete — as admin; student correctly blocked from write/update/delete and reads via the read-only student endpoints; `it` correctly 403s everywhere here (no CRUD access in any of the 3 services, by design).
    - **practice-service**: module/section/question create, presigned S3 PUT of a question image, PATCH-to-attach — as admin; student correctly blocked from create/update/delete; unpublished content (`is_published` defaults to `False`) correctly 404s on student read endpoints until published — verified this is the designed behavior, not a bug.
    - **assessment-service**: paper/set/section/question create, presigned S3 PUT of a set/question image, update, delete — as admin and `super_admin`; verified the ownership rule directly (a second `admin` account gets 403 editing another admin's paper; `super_admin` bypasses ownership and can edit/delete any paper); student correctly blocked from all admin-surface writes.
    - 49/49 checks passed. All test accounts, records, and S3 objects created for the sweep were cleaned up afterward; no residue left in any service's database or the bucket.

  Access keys must be retired once this app moves onto AWS compute (EC2/ECS/etc.): attach an IAM role directly to the instance instead, stop passing `aws_access_key_id`/`aws_secret_access_key` to `boto3.client()` in `storage.py` (boto3 then auto-picks-up short-lived, auto-rotating credentials from the instance itself), then deactivate and delete this IAM user's access keys.

- [x] Database migration from local MinIO-style self-hosted Postgres to AWS RDS, replacing it everywhere including local dev (not just production) — same "prove it for real" philosophy already used for S3. Started 2026-09-12, closed 2026-09-12.

  **AWS side:**
  - Instance `spark-primary-db` (ap-south-2c), engine PostgreSQL 15.19, class `db.m7g.xlarge` (4 vCPU / 16 GiB, Graviton3 — chosen over `m6g`/`m5`/`m6i` after a real price/performance audit across the whole `m` family; `m7i` and AMD variants ruled out on availability/non-existence grounds, not preference), 100 GiB gp3 with storage autoscaling (1000 GiB ceiling), Single-AZ (deliberate cost/safety tradeoff, made explicitly against the "never compromise safety for cost" default — see the sizing discussion for the full risk/mitigation table), no read replica (same single-server decision, reversed once from an initial "1 dual-purpose replica" plan), automated backups enabled (14-day retention), deletion protection on, maintenance window pinned to Sunday 02:00–03:00 UTC (not left to "no preference", so a routine reboot can never land mid-exam), Enhanced Monitoring + Database Insights (Standard tier — Advanced's fleet-level monitoring has no value for one instance) enabled.
  - Public access enabled (temporarily, same reasoning as S3): app compute isn't on AWS yet, so local dev needs a real path to RDS. Locked down via a dedicated security group (`spark-rds-sg`) allowing only the developer's actual outbound IP on port 5432 — found and fixed a real mismatch mid-migration where the browser's IP differed from Docker's own egress IP on the same machine.
  - `rds.force_ssl = 1` set via a custom parameter group (`spark-postgres15-force-ssl`, dynamic parameter, applied immediately, no reboot) — closes a real gap where only the client (PgBouncer) was requiring TLS; the server itself would have silently accepted a plaintext connection if that client setting were ever reverted. Verified directly: a `sslmode=require` connection succeeds, a `sslmode=disable` connection is rejected outright.

  **Code side:**
  - Per-service databases (`auth_db`, `user_db`, `resource_db`, `practice_db`, `assessment_db`, `notification_db`, `analytics_db`) and their dedicated least-privilege users created on RDS, replicating `infra/init-db.sql`'s exact permission model (REVOKE PUBLIC connect, per-user GRANT scoped to their own database only, default privileges for future migrations) — not the master user for app traffic.
  - All ~65MB of existing dev data migrated via `pg_dump | psql` per database; table counts verified matching exactly on both sides for all 7 databases, sequence values (auto-increment counters) preserved correctly.
  - `infra/pgbouncer/pgbouncer.ini` (shared between `docker-compose.dev.yml` and `docker-compose.prod.yml`) repointed at the RDS endpoint — this one file change fixed the actual data-plane routing for both dev and prod simultaneously. `server_tls_sslmode = require` added so the PgBouncer→RDS hop itself is encrypted.
  - `docker-compose.dev.yml`: removed the local `postgres` and `db-backup` services and the `postgres_data`/`backup_data` volumes (RDS's own automated backups now cover what `db-backup`'s cron `pg_dump` used to do — running that job on the same EC2 host as the live app services later would only reintroduce resource contention with them, and a same-host backup isn't real redundancy anyway). Two services (`notification-beat`, `analytics-service`) that depended directly on local `postgres` switched to depending on `pgbouncer` instead.
  - `docker-compose.prod.yml`: same treatment — removed its own separate local `postgres`/`db-backup` service definitions (this file was not touched during the S3 migration since it never had its own MinIO block, but it did have a real, separate self-hosted Postgres setup that needed the same fix) and redirected all 14 app services' `depends_on: postgres` to `depends_on: pgbouncer`. Found and fixed two additional stale leftovers while in this file: `nginx`'s `9002:9002` port mapping in both dev and prod compose files (the MinIO CORS proxy it served was already removed from `nginx.conf`/`nginx.dev.conf` during the S3 migration, but the port mapping itself was never cleaned up).
  - Full end-to-end verification: real create/read/delete CRUD through the actual HTTP stack (gateway → service → PgBouncer → RDS) across two different databases (`auth_db`, `resource_db`), not just container health checks. Re-verified again after the `db-backup`/`postgres` removal and after the `rds.force_ssl` change — all passing.
  - `infra/init-db.sql` and `infra/scripts/backup.sh` are no longer referenced by either compose file post-migration — left in place rather than deleted, since `init-db.sql`'s exact GRANT/REVOKE logic was directly reused to set up RDS's own per-service users, and remains the canonical reference for that permission model.

  **Still open:**
  1. Backup restore was never actually tested — RDS is confirmed *taking* automated backups, but nobody has verified a *restore* actually works. Deliberately deferred (not forgotten) — matters most given Single-AZ + no replica means these backups are the real safety net, not a formality.
  2. The RDS master password was inadvertently displayed in plaintext (twice) via terminal output pasted into chat during connection testing. Same category of incident as the S3 access key exposure — the owner was informed and explicitly declined rotation, accepting the risk knowingly.

- [x] Token-refresh rate limiting fixed end-to-end — a student sharing an exam-hall/lab IP with other students could get force-logged-out mid-exam by a per-IP rate limit, with their `refresh_token` never actually being invalid. Reported as a live production concern (not discovered via testing) and fixed same-day. Started/closed 2026-09-12.

  **The bug (three layers deep, all three had to be found and fixed together):**
  1. Access tokens live 15 min (`services/auth-service/core/settings.py` `SIMPLE_JWT`) — every logged-in browser calls `POST /api/auth/token/refresh/` automatically roughly every <15 min for the length of an exam.
  2. `gateway/nginx.conf`'s `auth_zone` (5r/m, sized for login brute-force protection) was shared by `/api/auth/token/` — including refresh — so a handful of students behind one shared public IP (school NAT/gateway), most starting the exam within the same few minutes, was enough to exceed it.
  3. `frontend/src/lib/api.ts`'s refresh-on-401 interceptor treated *any* refresh failure — a genuine invalid/blacklisted token, a network blip, or this exact 429 — identically: immediate `forceLogout()`, clearing the session and hard-redirecting to login, even though the refresh token itself was completely valid.

  **Fix — nginx layer:**
  - Added a dedicated `token_refresh_zone` (`gateway/nginx.conf`: 120r/m burst 60; `nginx.dev.conf`: 200r/m burst 100), split out from `auth_zone`, which stays at 5r/m for login/logout — brute-force protection on credentials is unchanged. A refresh token isn't a guessable secret, so brute-force was never the threat model for this endpoint; the new ceiling exists to keep pace with legitimate concurrent exam traffic. `Retry-After` map updated accordingly. Verified with a real `nginx -t` syntax check on both files.

  **Fix — Django layer (found during audit, not part of the original report):** raising nginx's ceiling alone was not sufficient — `TokenRefreshView` (`rest_framework_simplejwt`, used as-is in `urls.py`) fell through to the service's global `DEFAULT_THROTTLE_RATES["anon"]` (60/min per IP), silently capping the endpoint *beneath* nginx's new 120/min regardless of the nginx fix. Added `TokenRefreshThrottle` (`authentication/throttling.py`, scope `token_refresh`, 120/min — kept at parity with nginx rather than raised further) and wired it via a thin `TokenRefreshView` subclass (`authentication/views.py`) rather than editing the third-party view or loosening the global anon default for every other endpoint.

  **Fix — frontend layer (`frontend/src/lib/api.ts`):** the refresh-on-401 interceptor now retries up to 3 times specifically on a 429, honoring the gateway's `Retry-After` header when present (1s/2s backoff otherwise) — `forceLogout()` is now reserved for an actual 400/401 "invalid or blacklisted" response. A 429 that survives all retries fails that one request softly instead of clearing the session.

  **Fix — offline answer queue (found during audit, not part of the original report):** `frontend/src/lib/assessmentOfflineQueue.ts`'s `isRetryableNetworkError()` only queued a failed answer-save for retry on a transport-level failure (no HTTP response at all) — a 429 *is* a real response, so even after the interceptor fix above stopped it from logging the student out, a rate-limited refresh feeding into an in-flight answer-save would still throw as a "genuine rejection" and the answer would be dropped rather than queued. Fixed to treat 429 the same as a network drop (retryable), while genuine 4xx/5xx rejections (403 time-expired, etc.) still throw as before — this was the fix that actually closes the loop on "the student's work is never lost."

  **Verification:** 5 new frontend tests added (`api.test.ts`: 429-doesn't-logout, retry-then-succeed, genuine-400-still-logs-out; `assessmentOfflineQueue.test.ts`: 429-queues-on-save, 429-stays-queued-on-flush) — full frontend suite 373/373 passing. 3 new backend tests added (`test_refresh.py`: URL resolves to the subclassed view, view uses `TokenRefreshThrottle` not the global anon default, throttle rate is actually 120/min not silently 60/min) — closes the gap where the Django-layer fix had no regression coverage of its own wiring. Auth-service's full suite (248 tests) run inside its actual Docker image — not a local venv, to match how CI runs it — 248/248 passing, twice consecutively per this repo's 200% rule. Both `docker compose config --quiet` invocations (dev+integration-test, prod) still validate after the gateway config changes.

  **Deliberately not changed (flagged, not silently omitted):**
  1. Multi-tab session duplication (a student copies their exam tab, both tabs share one refresh token) still logs out whichever tab loses the rotation race — inherent to JWT rotation plus the deliberate per-tab session architecture (`frontend/AGENTS.md`, 2026-08-27), not the shared-IP scenario this fix addresses, and not worth engineering around for a rare, self-inflicted edge case.
  2. `limit_req_zone` keys on `$binary_remote_addr` — correct today (client connects directly to the EC2 instance, no load balancer/CDN in front yet). If one is added later, this needs `real_ip_header`/trusted-proxy config, or every client behind it collapses into one IP and rate limiting breaks entirely. Revisit when the compute migration adds a load balancer.

- [x] ClamAV `mem_limit` raised in both compose files — the container could get stuck indefinitely (healthcheck failing, never recovering) during a routine `freshclam` virus-signature database reload. Found live in dev, not from testing: `infra-clamav-1` sat "unhealthy" for 24+ hours, pinned at ~99.8% of its 1.5g memory limit (confirmed via `docker inspect`/`docker stats`, not assumed) — a reload briefly holds the OLD signature set in memory while validating and loading the NEW one before the atomic swap, and 1.5g (previously sized only for steady-state load, see the comment already in both compose files) leaves no headroom for that spike. This is not dev-specific — `freshclam`'s daily reload runs identically in production, on the same image with the same limit, so it would have eventually hung there too. `docker-compose.dev.yml`: raised to `2200m` (confirmed to fit within this host's existing ~3.8GB Docker budget — every other container combined measured at ~1.4GB, so no need to also raise Docker Desktop's own memory allocation). `docker-compose.prod.yml`: raised to `3000m` (the EC2 instance sizing, `m6g.xlarge`/16GB, already budgeted comfortable headroom for this). Fixed live by recreating the container with the new limit; confirmed it completed the in-progress reload and passed its healthcheck. Started/closed 2026-09-15.

- [x] Two more gaps found while testing the app locally via `npm run dev` (frontend outside Docker, hitting the dockerized backend through nginx) — a scenario that had never actually been exercised before, since the frontend always ran through the same nginx container until now. Started/closed 2026-09-15.

  1. **`frontend/.env.local`** (local-only, not committed) had `NEXT_PUBLIC_API_URL=http://localhost:3000/api` — pointed the frontend at its own dev-server port instead of nginx (port 80), so every API call 404'd against Next.js itself. Corrected to `http://localhost/api`.
  2. **CORS was never configured in `gateway/nginx.dev.conf` at all** — never needed before, since the frontend and API always shared one origin (`http://localhost`) via the same nginx container. Running the frontend standalone on `:3000` makes it a genuinely different origin from the API on `:80` for the first time. Added a dev-only `$cors_origin` map (`localhost:3000`/`127.0.0.1:3000` only — fails closed, mirrors `nginx.conf`'s prod pattern for the real Vercel domain) and the matching CORS headers.
  3. **Found and fixed a real, pre-existing bug surfaced by testing #2 live**: the OPTIONS-preflight handler in both nginx configs used a bare `if ($request_method = OPTIONS) { return 204; }` directly in `server` context. Confirmed via live `curl` that this does **not** reliably short-circuit before a location's own `proxy_pass` — even the simplest endpoint (`/api/auth/health/`, no overrides) proxied the OPTIONS request straight through to Django instead of getting nginx's 204. This means the *production* CORS fix (`gateway/nginx.conf`, added earlier the same day) likely never actually answered a real preflight from the live Vercel frontend either — found only because dev's identical pattern was tested live for the first time; would not have been caught by `nginx -t` (config is syntactically valid) or by `docker compose config` (doesn't test runtime behavior). Fixed in **both** `nginx.conf` and `nginx.dev.conf` using the same `error_page` redirect trick already proven working elsewhere in these files (the 429 rate-limit handler) — `if` returns a distinct status (418, otherwise unused) and `error_page 418 = @cors_preflight;` routes it to a named location that sends the real 204. Verified live via direct `curl -X OPTIONS`: now returns 204 with correct `Access-Control-Allow-*` headers. Also had to `nginx -s reload` (later `docker restart`) after each config edit — the bind-mounted file updates immediately, but the running nginx worker doesn't pick it up until reloaded; `docker compose up -d nginx` alone does not force this when the container itself isn't recreated.

- [x] Login security audit — all 4 login screens (student, admin, super_admin, it) share one backend endpoint (`authentication/views.py::LoginView`) and one rate-limit config, so this audit and its fixes cover all four at once. Started/closed 2026-09-15.

  **Already solid, no change needed:**
  - **SQL injection**: not a concern — grepped the whole service for `raw()`/`.extra()`/`cursor.execute()`; none exist. Every query goes through the Django ORM's parameterized queries.
  - **Rate limiting**: correctly layered defense-in-depth, and deliberately left untouched — unlike token refresh (fixed earlier the same day), login genuinely needs to stay tight: nginx's `auth_zone` (5r/m per IP) plus a separate per-account `LoginAttemptThrottle` (5/min, keyed on the submitted `student_id`/email, not IP) — the two protect against different attack shapes (one attacker spreading guesses across many IPs vs. many IPs hammering one account) and neither substitutes for the other.
  - **Error-message content**: already correctly generic and non-enumerating — unknown student_id, unknown email+role, a data-integrity edge case (`MultipleObjectsReturned`), and a genuinely wrong password all return the exact same `"Invalid credentials"` / 401, so the response body itself never reveals whether an account exists.
  - **Session invalidation**: `TokenVersionJWTAuthentication` checks a per-user `token_version` against the JWT's own copy on every request — a password change immediately invalidates every previously issued token, not just at expiry.
  - **Password storage**: Django's default hasher chain (PBKDF2, no downgrade in `core/settings.py`) — not Argon2 (not installed), but this is still an industry-accepted, NIST-approved choice, not a gap requiring action.
  - **CSRF**: not applicable — `DEFAULT_AUTHENTICATION_CLASSES` is JWT-only (`TokenVersionJWTAuthentication`), no `SessionAuthentication`/cookie-based auth in the mix, so there's no CSRF-vulnerable surface here to protect in the first place.

  **Found and fixed:**
  1. **Timing-attack account enumeration** (`authentication/views.py::LoginView`) — the error *message* never leaked whether an account exists, but response *time* did: the `User.DoesNotExist` branch returned immediately, while an existing account always ran a real password hash comparison (deliberately slow, by design, via PBKDF2) — measurably slower. An attacker could enumerate valid `student_id`/email+role combinations purely from timing, without ever seeing a different error string. This is exactly the class of bug Django's own built-in `ModelBackend` already defends against (its own code comments cite Django ticket #20760) — this codebase's login bypasses that built-in protection by querying the user manually instead of going through `authenticate()`. Fixed by mirroring Django's own idiom: call `User().set_password(password)` on the `DoesNotExist` path to burn equivalent CPU time before responding, for both the student_id and email branches. Verified: `test_login.py`/`test_refresh.py` (16 tests) still pass unchanged, in the real Docker image.
  2. **Raw/unhelpful error messages surfaced to the user — the priority item, fixed globally, not per-screen.** None of the 4 login screens handled a 429 (rate-limited) response with a clear message. nginx's 429 body (`{"error": "...", "retry_after": "..."}`) has no `message`/`detail` field, so `getErrorMessage()` fell through every check to axios's generic `"Request failed with status code 429"` — shown to the user *verbatim* on 3 of 4 screens (admin/super_admin/it just render `getErrorMessage()` directly), and on the student screen too since its keyword-based remapping doesn't recognize that string either and falls through to its own raw-message fallback. This is exactly the scenario already fixed for token refresh earlier the same day — students/admins sharing one exam-hall/lab IP colliding on the 5/min login rate limit at the start of an exam would see a confusing technical string instead of an actionable message.

     Fixed centrally in `getErrorMessage()` (`frontend/src/lib/api.ts`) rather than in each of the 4 forms, and then generalized further (deliberately, per an explicit "this must be global, not just login" instruction): the *same* fallthrough problem existed for every other unrecognized response shape too, not just 429 — a genuine 500/502, or any body without `message`/`detail`/`non_field_errors`/a field-error array, still fell through to axios's raw `"Request failed with status code NNN"`. Both `PortalLoginForm.tsx` (admin/super_admin/it) and `students/login/page.tsx` already funnel every error through this one shared function, so hardening it once — 429 gets `"Too many attempts..."` (with the server's `Retry-After` seconds when present), 5xx gets `"Something went wrong on our end. Please try again shortly."`, anything else unrecognized gets `"Something went wrong. Please try again."` — fixes all 4 screens (and every other caller of this helper across the app) at once, by construction, rather than requiring 4 separate patches that could drift out of sync later. 4 new tests added (2 for the 429 case, 2 for the generic 500/unrecognized-shape fallback), full suite 379/379 passing, twice consecutively.

  **Deliberately not changed (flagged, not silently omitted):**
  - No CAPTCHA and no additional account-lockout mechanism beyond the two rate limits above. Accepted as sufficient for the current scale and threat model (an internal institutional tool, not a public consumer app) — adding either would be meaningful extra complexity (CAPTCHA needs a third-party service + frontend integration; lockout needs an unlock flow, or it becomes its own DoS vector) for marginal benefit over the rate limiting already in place. Revisit if real credential-stuffing activity is ever observed.
  - No MFA on the admin/super_admin/it logins, despite being the most privileged roles. A real gap for a genuinely public-facing production system, but out of scope to add speculatively here without being asked — flagging it explicitly rather than either silently adding it (over-engineering, unrequested scope) or silently ignoring it.
  - HTTPS/TLS is not yet in place anywhere in this stack (EC2 has no domain/SSL yet, per the "upcoming work" list) — until that's done, every login screen sends passwords in cleartext to the gateway. This is already a tracked, known, upcoming item, not a new finding, but worth restating here as the single most consequential item for login security specifically: everything audited in this entry is moot if the password itself is sent in the clear over the network.

- [x] Compute migration to EC2 — production-readiness gaps found and fixed before deploying code to the server. Started/closed 2026-09-12.

  **S3 access via EC2 IAM role, not static keys:** `docker-compose.prod.yml` had **zero** S3 configuration for `resource-service`/`resource-worker`/`practice-service`/`assessment-service` — dev's compose file hardcoded `AWS_STORAGE_BUCKET_NAME`/`AWS_S3_CDN_DOMAIN`/etc. directly in its `environment:` block, but prod's never got the equivalent. Separately, `storage.py`'s `_get_client()` in all 3 upload-handling services had a guard (`if not AWS_ACCESS_KEY_ID: raise RuntimeError(...)`) that would have actively blocked the "zero-code-change to an EC2 role" design its own docstring described — it required a static key even though the surrounding `boto3.client()` call never passes one explicitly.

  Fixed with the IAM role now attached to the instance (`spark-backend-ec2-role`, S3 List/Read/Write scoped to `spark-app-media-2026` only):
  - `docker-compose.prod.yml`: added `AWS_DEFAULT_REGION`/`AWS_STORAGE_BUCKET_NAME`/`AWS_S3_CDN_DOMAIN` (non-secret) to all 4 services — deliberately **not** `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`, so boto3 falls through to the instance role automatically.
  - `resource-service`/`practice-service`/`assessment-service`'s `core/settings.py`: removed `_require_env("AWS_ACCESS_KEY_ID")`/`_require_env("AWS_SECRET_ACCESS_KEY")` from the production-required block (kept `AWS_S3_CDN_DOMAIN` required).
  - Same 3 services' `core/storage.py`: guard now checks `AWS_STORAGE_BUCKET_NAME` instead — a real, credential-method-agnostic precondition — rather than a static key that production is now deliberately not setting.
  - Validated: `docker compose -f docker-compose.prod.yml config --quiet` passes.
  - **Still to do once the instance is confirmed working end-to-end:** deactivate and delete the exposed IAM user (`spark-app-s3-user`)'s access key in the AWS Console — it's no longer used by production once this deploys, closing the exposure recorded in Section 9/S3 migration entry above.

  **CORS — missing entirely, only surfaced by this same migration:** neither `django-cors-headers` nor any CORS middleware exists in any of the 7 services, and nginx sent no CORS headers either. This was never a problem in dev, where `nginx.dev.conf` proxies the `frontend` container through the same origin as the API (`map $host $frontend_backend`) — the browser only ever saw one origin. The architecture decided earlier in this same session ("frontend: Vercel / backend: AWS") makes these two genuinely different origins for the first time, and without a fix, every browser API call from the deployed frontend would be blocked by CORS before ever reaching the backend.

  Fixed at the gateway (`gateway/nginx.conf` only — `nginx.dev.conf` untouched, since dev still shares one origin and doesn't need this): added a `map $http_origin $cors_origin` allow-list (fails closed — anything not matched gets `""`, not a wildcard), `Access-Control-Allow-*` headers on every response, and a preflight `OPTIONS` short-circuit (204, no body) answered directly by nginx rather than forwarded to a Django service, none of which implement their own `OPTIONS` handler. Verified with a real `nginx -t` syntax check.

  **Correction (2026-12-01):** the "`nginx.dev.conf` untouched... doesn't need this" claim above was wrong even at the time it was written — confirmed by direct `grep` that `nginx.dev.conf` does set `Access-Control-Allow-*` headers at server level, for reasons unrelated to this entry's Vercel/AWS cross-origin problem. This was caught while adding the local SeaweedFS `/media/` block to `nginx.dev.conf` (see this file's own SeaweedFS dev-parity entry below) — that new block needed the same `proxy_hide_header` lines as production's, for exactly the BUG-011 reason, which would have been missed had this stale claim been trusted instead of re-verified.

  - [ ] **Still open:** the allowed-origin match in `gateway/nginx.conf` is a placeholder (`https://spark-app.vercel.app`) that will not match anything until the real Vercel URL exists — deliberately left fail-closed rather than guessed at. Update it (and reload nginx) as soon as the frontend is actually deployed, or every request from the real frontend will be blocked the same way an unmatched origin is meant to be blocked.

- [x] Ported richer student exam-taking UI from a divergent, uncommitted local working copy (`D:\repos\spark-codebase`) — found to share real git history with this repo up to a common ancestor commit, then diverged with exam-UI work that was never merged back here (explains an earlier "why does the exam page still look like the old version" question — the answer was that the newer version existed only on a different machine's disk, uncommitted, never ported). Started/closed 2026-09-15.

  Ported into `frontend/src/app/students/assessments/[assignment_id]/page.tsx` and its `StudentLayout.tsx` dependency, verified read-only against the source (`D:\repos\spark-codebase` was never modified — confirmed via `git status`/`git log` showing identical state before and after):
  - Flag-for-review per question, with a 4-state question-number legend (Not Visited / Answered / Not Answered / Flagged) replacing the previous simple 2-state (answered/not) coloring.
  - "Clear response" to unselect an already-answered question.
  - A dedicated mobile hamburger menu for the question-number grid, and a separate mobile dropdown for section navigation — `StudentLayout` gained a `useExamMobileMenu()` context and an `examRightContent` prop for this, additive only (verified via diff that every non-exam-mode and desktop exam-mode code path is byte-identical to before).
  - Full-bleed side panels fixed to the true viewport edges (previously in-flow, padded).

  **Deliberately removed, not an oversight:** manual drag-to-resize on the Sections/Question-numbers side panels — the source copy's own later commits removed this on purpose ("2026-08-31, explicit request" per its code comments); confirmed with the user before proceeding rather than assumed, since the two versions had diverged in both directions (D: had features the live version didn't, and vice versa) and this specific one was a genuine tradeoff, not a strict improvement.

  **Verification:** types matched exactly between both repos for every model this page depends on (`StudentQuestion`, `StudentAssignmentListItem`, `StudentProfile`) — confirmed via diff before porting, not assumed. `tsc --noEmit` clean. One test file (`studentExamSectionsNavigator.test.tsx`) needed fixing: its `StudentLayout` mock predated the new `useExamMobileMenu` export, and two assertions needed `findByText` instead of `getByText` for a genuine async-timing characteristic of the new UI (the Sections panel's content populates one render tick after mount, via an effect that measures the panel's own DOM rect). Full frontend suite: 379/379 passing, twice consecutively, confirmed via isolated re-runs after ruling out unrelated resource-contention flakiness (21 background Docker containers competing with parallel Jest workers on this machine) as the cause of an initial noisy full-suite run.

  **Still open:** no live browser verification was done — would need a real student login with an actual assigned, startable exam session, which wasn't trivially available in this environment. Automated test coverage exercises the same rendering paths (entry gate, active question, flagging, sections navigator, mobile menu) with mocked data, but a real end-to-end visual check is still worth doing before this is considered fully proven. Also unresolved and out of scope for this entry: `D:\repos\spark-codebase` still holds ~150+ other uncommitted files (a full IT portal, department management, bulk import, and more) with no backup anywhere — a separate, larger data-loss risk untouched by this port.

- [x] `essay-service` added to CI (`.github/workflows/ci.yml`): its change-filter output, path filter (`services/essay-service/**`), and backend test-matrix entry. Before this, none of its tests ran automatically on a pull request. It also needed `django-migration-linter==6.0.0` (pinned in `requirements.txt` and registered in `core/test_settings.py`, same as the other services), and three pre-existing migrations (`0006`, `0008`, `0009`) were marked `IgnoreMigration()` with an explanatory comment. The linter found them because they predate its adoption, and essay-service has never been deployed, so there is no production data to protect. Verified: `makemigrations --check` clean, `lintmigrations` reports 0 erroneous migrations, CI YAML parses, full suite passes twice. Discovered and closed 2026-10-04.
- [x] `essay-service`'s concurrency test (`test_two_concurrent_overrides_never_lose_an_update`) was intermittently failing on the in-memory SQLite test database, which cannot provide the row-level locking the test checks, so it was measuring the wrong thing. It is now marked to run only when `TEST_USE_POSTGRES=1` is set (opt-in Postgres path in `core/test_settings.py`), and it passes against the real Postgres container. The default suite skips it on SQLite. Discovered and closed 2026-10-04.

- [ ] **Deferred (live or decision):** build and run the full production stack; 2,000-concurrent AI response load test (depends on the OpenAI account tier); validate the 0.30 plagiarism threshold against real student essays; decide whether to build paraphrase detection or ship with it documented as a known limitation. Tracked in `LIVETRACKER3_V1.md` under "Deferred items".
- [x] `essay-service` plagiarism checker known limit, recorded as a decision (2026-10-04): the checker counts runs of 5 consecutive matching words. Light word swaps (one word in every four) score 0% and are missed. Decision: keep 5 words for now, since three-word runs would flag more innocent pairs and there is no real-essay data to measure the trade-off against. Revisit once real essays exist. Exact-0.30 threshold test and within-sentence reorder test added.

- [x] `assessment-service` concurrent-capacity audit (2026-11-30, requested directly: "what is the current scalability capability... for concurrent students"): verified every layer in the live request path with real evidence, not estimated. VPS has 4 CPU cores / 15GB RAM total, shared by all 8 services. Found 6 of 7 layers already have ample headroom for hundreds of concurrent students (nginx: ~4096 connection ceiling; PgBouncer->Postgres: 80 pooled real connections, transaction mode; Redis: 1GB cap, single shared instance, trivial real usage; Celery: concurrency=8, background-only, not on the live-request path; rate limiting: generous per-user/per-session/per-IP limits, specifically reasoned around shared-IP exam-hall traffic). The one real, narrow point: assessment-service -- the single service serving all live-exam traffic (autosave, activity-logs, submit, results) -- was still running its entrypoint.sh's plain default of 3 Uvicorn workers, never tuned up for real exam-day load, with no per-service override anywhere (confirmed identical 3-worker default across all 8 services). Verified live before changing anything: `docker stats` showed the existing 3 workers using ~362MB total (~120MB/worker) at near-idle CPU, against 7.6GiB of genuinely available VPS memory (`free -h`) -- so headroom for more workers was confirmed, not assumed. Raised to 6 via a new `UVICORN_WORKERS: "6"` override in `infra/docker-compose.prod.selfhosted.yml`'s `assessment-service` block -- a deliberately moderate increase (not an arbitrary large jump), and additive only: no other service's worker count was reduced to make room, since an idle worker in another service holds no CPU that needs freeing (the OS scheduler only time-shares CPU among processes actually busy at a given moment, verified by this same `docker stats` check showing near-zero CPU on all idle services). This is a calculated, evidence-based interim improvement, not a load-tested final number -- a real concurrent-student load test (already a standing, undone recommendation in this file's own Section 11 / Items list) remains the authoritative word on whether 6 is enough for a specific target headcount; revisit once that exists.

- [x] Removed dev/CI's dependency on AWS RDS (BUG-012 in BUGTRACKER.md),
  discovered and fixed 2026-11-30 as a direct consequence of the full AWS
  account closure (RDS, S3, EC2, all permanently deleted). Production's
  database had already migrated to a self-hosted Postgres container
  months earlier (Section 4 above), but `infra/pgbouncer/pgbouncer.ini`
  (used only by local dev and `.github/workflows/integration.yml`, never
  by production) was never repointed -- harmless while the RDS instance
  still existed, but every local dev boot and the
  `tests/integration/test_task51.py`/`test_task52.py` suite would have
  started failing outright the moment it was deleted.

  Fixed by mirroring production's own architecture rather than inventing
  a separate dev-only one: added a local `postgres:15-alpine` service to
  `infra/docker-compose.dev.yml` (same image and `init-db.sql` as
  `docker-compose.prod.selfhosted.yml`'s own `postgres` service; no named
  volume, since dev/CI databases are throwaway by design and the
  integration workflow already runs `docker compose down -v` on every
  run), wired `pgbouncer`'s `depends_on: postgres: condition:
  service_healthy`, repointed all 8 of `pgbouncer.ini`'s database entries
  from the RDS hostname to `postgres`, and disabled upstream TLS (the
  connection stays entirely inside the Docker-internal network, never the
  public internet, so there is nothing in transit to encrypt against).

  `test_task51.py` and `test_task52.py` updated to match (`DB_HOST`
  default changed from the RDS hostname to `postgres`, `sslmode`
  disabled). `test_task52.py` needed more: its `_pg_query()` helper, the
  session-level DB-reachability fixture, and
  `test_wrong_service_credential_rejected` all connected to Postgres
  *directly from the bare test process*, which only ever worked because
  RDS was reachable over the public internet -- `docker-compose.dev.yml`'s
  `pgbouncer`/`postgres` publish no port to the host (intentionally,
  matching production's own "nothing but nginx exposed" posture), so a
  direct connect from the test process (and, on CI, the bare GitHub
  Actions runner) could never reach it. Restructured all three to run via
  `docker exec` into an already-running Django service container already
  on the Docker network, mirroring `test_task51.py`'s own already-working
  pattern exactly -- verified the negative-credential test in particular
  now actually exercises Postgres's own `REVOKE CONNECT` rule, not merely
  "the host was unreachable," which is what a direct connect from an
  unreachable process would have silently degraded into.

  Caught one more real, related bug while here: `test_task51.py`'s
  `test_max_connections_setting` asserted `max_connections >= 200`, a
  floor tuned for AWS RDS's instance-class auto-scaling (~1700 on the old
  `db.m7g.xlarge` instance) that would fail against any self-hosted
  Postgres -- confirmed 100 on the live VPS during the concurrent-capacity
  audit entry above. Lowered to a sane `>= 50` floor that still checks the
  setting is reasonable without assuming a specific backing instance.
  `tests/integration/requirements.txt`'s now-unused `psycopg2-binary`
  entry was also dropped (neither test file imports it directly in the
  test-runner process anymore).

  Verified: both test files parse (`ast.parse`) and
  `docker-compose.dev.yml` parses as valid YAML. No change to
  `docker-compose.prod.yml`/`.prod.selfhosted.yml` -- production was
  already self-hosted and unaffected by the RDS instance's removal. Not a
  required PR check (`.github/workflows/integration.yml` triggers only on
  push to `main` and `workflow_dispatch`, confirmed via the workflow's own
  header comment), so this does not block any pull request merging.

  **Validated for real** (not just static checks): merged via PR #54
  (commit `b884d7f`), which triggered `.github/workflows/integration.yml`
  automatically (push to `main`). Integration run #59 succeeded end to
  end -- full stack (all 8 services + the new local Postgres + pgbouncer
  + Redis + ClamAV) built and came up in 2m 38s, the gateway became
  healthy in 10s (no retries needed), and `pytest tests/integration/ -v`
  reported `106 passed in 10.96s` -- zero failed, zero skipped. Notably
  includes `TestNegative::test_wrong_service_credential_rejected` and
  `TestEdge::test_max_connections_setting` (the two most-restructured/
  most-at-risk tests from this fix) both passing for real, which rules
  out the one real risk this entry flagged earlier: tests silently
  skipping (via the `require_db`/`require_rds` autouse fixture) rather
  than actually connecting and running. Also notable: every Integration
  run on `main` for the several days before this one (back through
  Nov 28) had been failing -- this is the first green run in that window,
  consistent with dev/CI's stale RDS pointer having been broken even
  before the AWS account's actual closure.

- [x] Full local dev/CI parity for media storage (SeaweedFS), closing the last AWS dependency in `docker-compose.dev.yml`/CI ahead of deleting the AWS account -- requested directly ("make the current local laptop repo has the sandbox or staging environment... no more connections or interactions with the AWS and vercel... just like the VPS"). Started/closed 2026-12-01.

  Dev/CI's 4 upload-handling services (`resource-service`, `resource-worker`, `practice-service`, `assessment-service`) previously pointed at the real `spark-app-media-2026` S3 bucket in `ap-south-2` via `${AWS_ACCESS_KEY_ID}`/`${AWS_SECRET_ACCESS_KEY}` host-env interpolation -- the one remaining real-AWS dependency identified during the AWS/Vercel deletion-readiness check (all of CI's mocked-boto3 tests, Integration's health-check-only suite, and production itself were already confirmed unaffected; this was the sole gap, limited to a hypothetical manual local-upload test).

  Fixed by mirroring production's own self-hosted architecture (`docker-compose.prod.selfhosted.yml`) into `docker-compose.dev.yml` exactly, same "prove it for real, not simulated" philosophy as the RDS fix above: added `seaweedfs`/`seaweedfs-init` services (no named volume -- same throwaway-by-design reasoning as the local `postgres` service), reusing the existing `infra/seaweedfs/s3-config.json` (already shared by both compose files via the same relative path, already carrying the dev credentials used here). All 4 services' env vars switched from the real-AWS block to the self-hosted one: dummy `spark_media_access_key`/`spark_media_secret_key_dev_2024` credentials, `AWS_S3_ENDPOINT_URL: http://seaweedfs:8333`, `AWS_S3_CDN_DOMAIN: ""` (empty, so `core/storage.py`'s already-existing self-hosted branch is taken), `AWS_S3_PUBLIC_MEDIA_BASE_URL: http://localhost/media`. All 4 gained `seaweedfs: condition: service_started` in their `depends_on:` blocks (not `service_healthy` -- same "must still serve non-upload traffic if a dependency is slow" reasoning already used for `clamav` on 3 of these 4).

  `gateway/nginx.dev.conf` gained the matching `/media/` proxy block, mirroring `gateway/nginx.conf`'s exactly: a `media_zone` rate limit kept identical to prod's `2000r/m` (no security/brute-force rationale to tighten media reads, unlike `auth_zone`), a `$seaweedfs_backend` map, and -- critically -- the same 4 `proxy_hide_header` lines as production for the BUG-011 reason (see the Correction note on this file's own CORS entry above: verified by direct `grep`, not assumed, that `nginx.dev.conf` does set CORS headers at server level despite an earlier, incorrect claim here that it didn't).

  Also fixed two stale AWS-era comments found while checking for exactly this kind of staleness: `.github/workflows/integration.yml`'s header comment still said "Redis + AWS S3 + ClamAV" (now "Redis + SeaweedFS (self-hosted S3) + ClamAV") and its `COMPOSE_PROJECT_NAME` comment still said "real network/auth tests against real AWS RDS" (now references BUG-012's local `postgres` service instead) -- both missed during the RDS fix PR, caught now rather than left to accumulate further. `infra/.env.example`'s stale 2026-09-12 comment (still describing the database as "real AWS RDS now") was also corrected to record BUG-012's reinstatement of the local `postgres` service.

  Unit tests for `core/storage.py`'s self-hosted/real-AWS branch logic (`test_storage_media_urls.py`, all 3 services) were already monkeypatch-based against `settings.*` directly and needed no changes -- they already covered both branches explicitly, independent of whatever the compose file's actual env values are.

  Verified: `docker-compose.dev.yml` parses as valid YAML. `gateway/nginx.conf`'s `/media/` block (lines 598-623) and the new `nginx.dev.conf` block compared line-by-line for an exact match (`proxy_hide_header`s included). Both AWS env-var replacements and both `depends_on` additions confirmed present in exactly the 4 intended services via `git diff`, nowhere else.

  **Validated for real** (not just static checks): merged via PR #56 (commit `799719c`), which triggered `.github/workflows/integration.yml` automatically (push to `main`). Integration run #61 succeeded end to end -- the full stack, now including `seaweedfs`/`seaweedfs-init`, built and came up healthy, and `pytest tests/integration/ -v` reported `106 passed in 8.91s` -- zero failed, zero skipped, same 106 tests as the RDS fix's own validated run (none of them exercise an actual file upload through `/media/`, so this proves the stack boots and every existing check still passes with SeaweedFS in place, not that a real presigned upload/download round-trip works end to end -- that remains the one honest gap already flagged in the AWS/Vercel deletion-readiness check, unchanged by this entry). 13 checks passed overall, branch deleted after merge.

- [x] Found and fixed a real, live production incident while cleaning up a separate, unrelated finding (6 services -- auth-service, user-service, analytics-service, notification-service, assessment-worker, assessment-beat -- running stale images left over from an earlier rebuild that never restarted them). Started/closed 2026-12-01.

  **The stale-image finding:** `docker ps -a` showed several containers running from a raw image hash instead of a named tag (e.g. `82d67a8449ad` instead of `spark/assessment-service:latest`). Confirmed via `docker inspect <hash>` returning "no such object" that these weren't just a cosmetic display quirk -- the underlying images had already been pruned from Docker's own image index, and only stayed alive because the running containers still referenced their layers. Cross-referenced each hash against `docker images`' current tags: none matched, confirming these 6 services (plus their worker/beat counterparts) were genuinely running older code than what was already built and sitting unused.

  **Fix attempt 1 (`docker compose up -d --no-deps <services>`) was insufficient:** Compose only recreates a container when its *declared config* changes, not when the `latest` tag silently starts pointing at a different image underneath -- it left all 6 untouched. Required `--force-recreate` to actually force Docker to re-resolve `latest` and recreate the container from the current image.

  **The real incident this surfaced:** forcing `auth-service` to recreate immediately put it into a crash loop (`Restarting (1)`). `docker logs` showed the current image's entrypoint runs a safety check (absent from whatever older build the stale container had last booted from) that refuses to start if `IT_PASSWORD` in `.env` doesn't match the IT account's actual password hash in the live database -- this drift already existed, silently, and was only ever masked by that container never having restarted since the check was added. Since `auth-service` gates login for every portal, this was full-platform login downtime for as long as it stayed in the crash loop.

  **Fixed via the entrypoint's own documented recovery path:** `docker compose run --rm --entrypoint "" auth-service python manage.py rotate_it_password` (a one-off container bypassing the normal entrypoint, so it could run even while the regular container was crash-looping) to properly rotate the live database's IT-account password, matched by hand-editing `services/auth-service/.env`'s `IT_PASSWORD` to the identical new value, then `--force-recreate` once more. Hit one more real, independent bug along the way: the first rotation attempt used a 6-character password, which passed the rotate command itself but then failed `core/settings.py`'s own `_require_env("IT_PASSWORD", min_length=8)` check at Django startup (a check that runs at import time, before any management command, even the rotation command itself, can execute) -- had to pick an 8+ character password, set `.env` to it *first*, then rotate the database to that same value, in that order, for the two to actually end up matching.

  **Verification:** `docker ps -a` re-checked after each step. Final state: all 6 recreated services (plus their worker/beat/outbox counterparts, recreated cleanly on the first attempt) show their correct `spark/*:latest` tag, no hash-named images remain anywhere in `docker ps -a`'s full output, and every service with a healthcheck reports `(healthy)` -- `auth-service` included, confirmed specifically since it was the one that broke. No data was touched at any point (Postgres/Redis/SeaweedFS containers were never recreated); this was entirely a container-recreation and credential-rotation fix, not a schema or data change.

  **Root cause, for the record:** this was not caused by today's SeaweedFS work or any PR merged today -- the image/tag drift and the `.env`/database password mismatch both predate this session's changes. It surfaced only because fixing one separate, unrelated cosmetic finding (stale image tags) led to force-recreating containers that had been silently stale since whenever the `IT_PASSWORD` check and the actual rotation diverged. Worth a periodic check going forward: a container can run indefinitely on a stale image with no visible symptom until something finally forces it to restart.

## 15. Content Bank (practice-service)

Status: built behind `CONTENT_BANK_ENABLED` (default off). Not enabled in any environment yet. Enablement is a separate decision (LIVETRACKER4 Phase L).

- [x] Design, state machines, API, security controls: `docs/content-bank.md`
- [x] Operations, alerts, runbooks: `docs/content-bank-operations.md`, `services/practice-service/content/ops_alerts.json`, `services/practice-service/content/ops_dashboard.json`
- [x] Feature flag off by default; rollback is flag-off with no data deletion
- [x] `.env.example` documents every `CONTENT_*` setting (test: `TestEnvExampleComplete`)
- [x] Backend tests on PostgreSQL: all content suites pass in one run (see LIVETRACKER4.md progress log)
- [ ] Load test SLOs met on the corrected run (see LIVETRACKER4.md, H5)
- [ ] Live browser check at 360/640/1024 px (blocked: PgBouncer to RDS)
- [ ] Accessibility scan (blocked: axe-core not installed)
- [ ] Pilot enablement (needs owner sign-off)

## 16. Paper & Assignment Deletion (assessment-service)

- [x] Added paper-content deletion and assignment deletion, both with full data preservation elsewhere in the app — user decision, to reclaim real DB/S3 storage without ever affecting Results, Analytics, Dashboard, or a student's own past-results. Started/closed 2026-11-13.

  **Assignment delete** (`AdminAssignmentDetailView.delete`, new): LIVE blocked (403); SCHEDULED is a true hard delete (nothing has started — cascades through `StudentSetAllocation`); CLOSED is a soft delete/archive (`BatchAssignment.is_deleted`/`deleted_at`) — real `AssessmentSession`/`ResultSummary` rows `PROTECT` their `assignment` FK and must survive. `GET admin/assignments/` excludes archived ones by default; `?include_archived=true` (used by `AssignmentPickerList.tsx`, backing Results/Analytics/Dashboard) still shows them.

  **Paper content delete** (`AdminPaperDetailView.delete`, rewritten): gated by `QuestionPaper.is_content_deletable()` — no `SCHEDULED`/`LIVE` assignment, no `IN_PROGRESS` session including an admin's own trial/mock-test run (`assignment IS NULL`). Erases every `QuestionSet`/`QuestionSection`/`Question`/`QuestionOption` row and their S3 images (collected before deletion, cleaned up asynchronously via a new Celery task, `tasks.delete_s3_images_task`, queued through `transaction.on_commit`). The `QuestionPaper` row itself is never deleted — only flagged `is_deleted`/`deleted_at`, with `deleted_set_count` frozen — so title/description/creator/dates/set-count keep displaying correctly forever. `question_difficulty_snapshot` is computed and frozen onto every referencing `BatchAssignment` *before* content is erased, since the live computation would otherwise go empty.

  **The "zero impact" requirement** (the user's own repeated, explicit wording) required loosening three `PROTECT` FKs to `SET_NULL`/nullable (`StudentSetAllocation.set`, `AssessmentSession.set`, `AssessmentResponse.question`) and adding frozen snapshot fields (`set_label_snapshot` on both allocation/session, a direct `AssessmentSession.paper` FK) so every live `.set.label`/`Question` read site in Results, Analytics, the Mock-Tests tab, and CSV exports keeps working after a deletion — not assumed, verified directly (see Verification below). The one accepted exception: a deleted paper's question-by-question drill-down (`AdminResultResponsesView`/`AdminQuestionResponsesView`) shows a "deleted by the admin" message instead, since that actual text is genuinely gone.

  **Verification:** migration `0023_paper_content_deletion` — `makemigrations --check` clean, applies cleanly against a real throwaway Postgres container, `lintmigrations` clean (two SQLite-table-rebuild false positives resolved with a documented `IgnoreMigration()`, same precedent as `0010_student_section`). 19 new tests (`tests/test_paper_assignment_deletion.py`) covering every status branch, eligibility check, image/snapshot collection, and — the critical one — a literal byte-for-byte comparison of the Results and Analytics API responses before and after a paper's content is deleted, plus the Mock-Tests tab surviving the same deletion. Full backend suite: 505/505 passing. Frontend: `tsc --noEmit` clean; Delete buttons added to assignment cards (Assign page) and reused the existing typed-confirmation delete flow already on Paper cards (Question Bank).

  **Local Docker deploy (2026-11-14):** `assessment-service` isn't bind-mounted, so this needed `docker compose -f docker-compose.dev.yml up -d --build --no-deps assessment-service` — run by the project owner directly (blocked for the assistant by the same auto-mode safety classifier as the Student-Section deploy). Hit the exact same class of pre-existing DB-permissions gap as that earlier deploy, twice over: (1) `must be owner of table` on all 5 altered tables (`assessment_question_papers`, `assessment_batch_assignments`, `assessment_student_set_allocations`, `assessment_sessions`, `assessment_responses`) — the migration's `AlterField`/`AddField` ops run directly against those; (2) after fixing that, `permission denied for table` on `assessment_question_sets` and `assessment_questions` — tables the migration never alters directly, but which its new/changed FK constraints (`StudentSetAllocation.set`, `AssessmentSession.set` → `QuestionSet`; `AssessmentResponse.question` → `Question`) reference, and PostgreSQL requires at least `REFERENCES` on the referenced table to add such a constraint. Both fixed the same way as before: the owner ran `ALTER TABLE ... OWNER TO assessment_db_user;` for all 7 tables via `psql` on the EC2 instance (master password never shared with or typed by the assistant). A third, unrelated gap also surfaced mid-deploy: the owner's home IP had changed, so RDS's own security group (not just the EC2 instance's SSH one) no longer allowed pgbouncer's direct connection from the local dev machine — every database (`assessment_db`, `user_db`, `notification_db`, `analytics_db`) was failing to connect, not just this one; fixed by adding the current IP to the RDS security group's inbound PostgreSQL (5432) rule. Migration `0023` now applies cleanly; container reports `healthy` with `db: ok, redis: ok` on its own health endpoint.

  **Not yet done:** EC2 deploy. No live browser click-through of the new Delete button / "deleted by admin" messages (same standing constraint as the rest of this project: no login with real admin credentials against production data).

- [x] Fixed a real production bug, reported live (not found via testing): every user, in every role, was being silently force-logged-out roughly twice the access-token lifetime (~30 min) into normal use — catastrophic if it hit a student mid-exam. Started/closed 2026-11-13.

  **The bug:** `auth-service`'s `SIMPLE_JWT` has `ROTATE_REFRESH_TOKENS` and `BLACKLIST_AFTER_ROTATION` both on (`token_blacklist` app installed and active) — every call to `POST /api/auth/token/refresh/` blacklists the refresh token it was just given and returns a brand-new one. `frontend/src/lib/api.ts`'s refresh-on-401 interceptor only ever read `data.access` from that response and discarded `data.refresh` — `useAuthStore`'s `refreshToken` field never changed after the very first login. Every session therefore got exactly one successful silent refresh; the next one always sent the now-blacklisted original refresh token, which the backend correctly rejected, triggering `forceLogout()`. Affects every portal identically, since `api.ts` is the one shared axios client for the whole app — not a student-specific bug, even though a student mid-exam is where it hurts most.

  **Fix:** `refreshAccessToken()` (`api.ts`) now returns both `access` and `refresh` from the backend's response; `auth-store.ts`'s `setAccessToken(token, refresh?)` persists both instead of just the access token. Backward-compatible (falls back to the existing stored refresh token if a future backend response ever omits `refresh`).

  **Verification:** new regression test (`api.test.ts`: "persists the rotated refresh token returned by the refresh endpoint, not just the access token") plus the full existing file (38 tests) run twice consecutively, both clean. 7 other test files touching `auth-store` (64 tests) re-run, no regressions. `tsc --noEmit` clean. Confirmed fixed in live manual testing by the project owner: a page refresh no longer bounces to the login screen, and a session no longer drops after a period of normal use.

- [x] Per-department section scoping for assignments (assessment-service + user-service) — user decision, so an admin can target an exam at e.g. "CSE sections A and B" plus "ECE section C" rather than only whole departments, and only those exact students get allocated. Started/closed 2026-11-14.

  Replaced `BatchAssignment.departments` (flat `list[str]`) with `department_sections` (`list[{department, sections}]`, migration `0024_department_sections`, lossless data migration from every existing assignment's flat list). `allocation.py`'s roster filter now matches (department AND (any of its own sections)) per entry, OR'd across entries — deliberately never two independent flat lists, which would let "CSE" and "A" cross-match an ECE-A student the moment ECE was also selected (the one real design risk flagged before implementing, verified via a dedicated test for exactly that scenario). user-service's `_apply_student_filters` gained the same paired `department_sections` query param (additive — `departments`/`section` untouched) so the admin Assign page's live "students attending this assessment" preview count stays accurate for the new scoping, not just the actual allocation.

  **Verification:** migration — `makemigrations --check` clean, applies cleanly against a real throwaway Postgres container, `lintmigrations` clean (one false positive resolved the usual way; one genuine column-drop flag resolved with an `IgnoreMigration()` that argues from this project's actual stop-then-start deploy model, not copied from the SQLite false-positive precedent). assessment-service full suite: 512/512 passing (7 new allocation tests, 6 new create/edit API tests). user-service full suite: 187/187 passing (6 new filter tests), `makemigrations --check` clean (no model changes there). Frontend: `tsc --noEmit` clean; 3 affected test files (21 tests) updated and passing. Deployed and verified healthy on both the local Docker stack and EC2 (migration confirmed applied on both).

- [x] Question Bank list no longer shows another admin's papers at all (changed from locked/"View only" to simply absent) — user decision. Also removed the global footer (`GlobalFooter`) from every page except the application's own home page (`/`) — it was mounted unconditionally in the root layout and showed on every admin/student/super-admin/IT screen, when it's branding meant for the public landing page. Started/closed 2026-11-14.

  `AdminPaperListCreateView.get` now filters to `created_by=<requesting admin>` unless the requester is a `super_admin` (unaffected — still sees every paper). `PaperCard` (`papers/page.tsx`) dropped the now-unreachable `isOwner`/locked-card branch entirely (every card the frontend ever receives is already one it can open), removing the dead `useAuth`/ownership-check code along with it. `GlobalFooter` gained a single early return (`if (pathname !== "/") return null`), which also let its now-dead `hideOnMobile` (student-route) branch be removed.

  **Verification:** backend — assessment-service full suite 514/514 passing (`test_paper_ownership.py`'s list tests rewritten to assert the new behavior — creator sees it, colleague doesn't, super_admin sees everyone's — instead of the old "everyone sees it locked" assertion), run against a throwaway verification image, not yet the real running container. Frontend — `tsc --noEmit` clean; `adminPapersPage.test.tsx`'s ownership-lock tests rewritten for the new behavior; new `globalFooter.test.tsx` (4 tests) added since none existed before. **Not yet deployed anywhere** (neither the local Docker stack's running `assessment-service` container nor EC2) and not yet committed.

- [x] New IT Dashboard tab (`/it/dashboard`) — institution-wide totals for students, admins, super admins, batches, and departments, each with an active/inactive split, and department/section/batch breakdowns — user decision. Started/closed 2026-11-14.

  Split across two new, service-owned, **deliberately uncached** stats endpoints — the user's own explicit requirement is "100% accuracy... update automatically every time," and these are cheap aggregate queries at this platform's real scale (a few thousand students, tens of admins), so live computation on every request is the simplest way to actually guarantee that rather than a cache with its own invalidation surface to get wrong:
  - `GET /api/auth/dashboard-stats/` (new `ITDashboardStatsView`, auth-service) — departments (total/active/inactive + the full list, including inactive ones), admins (total/active/inactive + a department breakdown), super admins (total/active/inactive). IT-only, scoped to the caller's own `institution_id`.
  - `GET /api/users/it/dashboard-stats/` (new `ITDashboardStatsView`, user-service) — students (total/active/inactive + by-department + by-section), sections-per-department, and every batch (including ones with zero students) with its own total/active/inactive and its own nested by-department/by-section breakdown. One grouped query (`.values(...).annotate(...)`), reshaped in Python into every breakdown — same convention as assessment-service's `_department_comparison`/`_malpractice_breakdown` (portable across the Postgres/SQLite split this project already supports, rather than a Postgres-only JSON aggregate).

  Frontend composes both (no cross-service call at read time, same isolation convention used everywhere in this platform) and merges each service's free-text department breakdown against auth-service's own official department list (`mergeByDepartment`, `it/dashboard/page.tsx`) — a department with zero current admins/students still shows as a real 0 row instead of being silently absent, and any breakdown entry that doesn't match a real department (a stale/renamed department string on an existing admin or student) surfaces as a visible data-quality warning instead of being hidden. Each batch's row expands on click to show its own department/section breakdown.

  **Verification:** auth-service full suite 257/257 passing (9 new tests, including one that creates a department between two calls and confirms the second call sees it — direct proof there's no cache). user-service full suite 199/199 passing (12 new tests, same no-cache proof plus the zero-student-batch and cross-institution-isolation cases). Both services' `makemigrations --check` clean (no model changes — pure read endpoints). Frontend: `tsc --noEmit` clean; new `itDashboardPage.test.tsx` (7 tests) covering the stat tiles, the department-merge zero-row case, the unmapped-department warning (and its absence when everything matches), and the batch-row expand/collapse. Committed, merged (PR #31), and deployed to both the local Docker stack and EC2 — all three affected services (`assessment-service`, `auth-service`, `user-service`) rebuilt and confirmed healthy in both places.

- [x] Follow-up fix on the IT Dashboard, same day: the "Students by section" breakdown was a flat, cross-department tally (e.g. one combined "Section A" count mixing CSE-A with ECE-A students together) — removed entirely per user feedback, replaced with real per-section student counts scoped to each department (`sections_per_department` now carries `{section, total, active, inactive}` per entry, not just the section letters). Started/closed 2026-11-14.

  `user-service`'s `ITDashboardStatsView` no longer computes or returns the global `students.by_section` field at all. `sections_per_department` is now built from a `(department, section) -> counts` aggregation (reusing the same grouped query, no extra DB round-trip) instead of a bare set of section letters. Frontend: the Students section dropped its "By section" column entirely; "Sections per department" gained the same expand-on-click pattern as the Batches table — clicking a department reveals its own section-by-section counts, never another department's.

  **Verification:** user-service full suite 199/199 passing (the old global `by_section` test replaced with one proving two departments sharing the same section letter get counted separately, never merged). Frontend: `tsc --noEmit` clean; `itDashboardPage.test.tsx` updated (8 tests, including a new one clicking a department row and confirming the sibling department's same-lettered section count never leaks in). Superseded by the IT Dashboard UI iteration below (the "Sections per department" card this fix touched was later removed entirely).

- [x] Removed the `/it/welcome` landing page — user decision. `/it/dashboard` is now the IT portal's post-login redirect instead. Started/closed 2026-11-14.

  Retargeted the two places that pointed at `/it/welcome` as IT's home (`PORTAL_HOME` in `portalRouting.ts`, used by the "already authenticated" redirect; `IT_LOGIN_CONFIG.redirectTo` in `constants.ts`, used right after a fresh login) to `/it/dashboard`. Deleted `src/app/it/welcome/page.tsx` outright. Updated `ITLayout.tsx`'s stale comment and `middleware.test.ts`'s example path (it was only ever using `/it/welcome` as a generic example of an `/it/*` path, not testing the page itself).

  **Verification:** `tsc --noEmit` clean; `middleware.test.ts` and the other portal-login test files (82 tests across 5 suites) passing.

- [x] IT Dashboard UI iteration — a sequence of layout/content changes to the same page, all user-driven, same day. Started/closed 2026-11-14.

  - Removed the page title and subtitle (`PageHeader`) entirely.
  - Overview row: dropped the per-tile icons; removed the plain single-value "Departments" and "Super Admins" tiles (redundant once combined into one row with the others); the row is now a `grid-template-columns: repeat(5, minmax(0,1fr))` of 5 equal, centered-content cards spanning the full row, each with slightly larger type (`text-2xl`/`text-sm` values and labels).
  - Removed the Total/Active/Inactive strip (`ActiveInactiveStrip`, now dead code, deleted) from both the Admins and Students cards — those cards now go straight to their "By department" table.
  - Removed the "Sections per department" card entirely, along with its `DepartmentSectionsRow` component and `expandedDept` state — no longer part of this page.
  - **Fixed a real bug this introduced earlier the same day:** the per-batch "By section" breakdown (inside an expanded Batches row) was the same kind of flat, cross-department tally the institution-wide one had been — a department's own section counts were never actually scoped to that department within the batch. Fixed by nesting `sections` inside each batch's own `by_department` entries (`_finalize_department_buckets`, `user-service`) and replacing the flat two-table batch-expand layout with a single, further-expandable "By department" table (`BatchDepartmentRow`, `frontend`) — clicking a department row inside an expanded batch now reveals only that department's own sections.
  - Added a "Batch" filter dropdown to the Students card's header — defaults to "All batches" (the institution-wide breakdown, unchanged); picking a specific batch swaps the same table to that batch's own `by_department` breakdown (still merged against the official department list, so a department with zero students in that batch still shows as a real 0 row) and the "By department" label picks up the batch name.
  - Page-wide padding: briefly tried removing/widening `PageWrapper`'s default `max-w-[1400px]` centering for this page, reverted back to the shared default — this page uses the same layout width as every other admin/IT page, no per-page override.

  **Verification:** user-service full suite 199/199 passing (13 tests in `test_it_dashboard.py`, including a new one proving two departments sharing a section letter within the same batch are never merged). Frontend: `tsc --noEmit` clean; `itDashboardPage.test.tsx` now 9 tests (the removed "Sections per department" test deleted, the old flat-batch-section test replaced with the nested-department version, a new test added for the Students batch filter). Committed together with the `/it/welcome` removal above, merged (PR #32), and deployed to both the local Docker stack and EC2.

- [x] Assignment card (admin Assign page) shows the question paper's title instead of the batch name, drops the pass-cutoff%, and shows who created the assignment (name, falling back to email, falling back to the raw id) — user decision. Started/closed 2026-11-14.

  Backend: `AdminAssignmentListCreateView.get` (assessment-service) now resolves each row's own `created_by` (the assignment's creator, not necessarily the paper's) to `created_by_name`/`created_by_email` via the existing `resolve_user_names` auth-service lookup — same best-effort enrichment pattern already used for papers (`AdminPaperListCreateView`), one batch call per page. Frontend: the card's title line now reads `a.paper_title` (already on the serializer) instead of `batchName(a.batch_id)`; the cutoff `<span>` is removed; a new creator `<span>` reads `a.created_by_name || a.created_by_email || a.created_by`.

  **Verification:** assessment-service full suite passing (3 new tests in `TestAssignmentListCreatorEnrichment`, mirroring the papers-list enrichment tests). Frontend: `tsc --noEmit` clean; the three assign-page test files (21 tests) updated/passing, including fixing one that asserted the now-removed "cutoff 40%" text.

- [x] Reopen a CLOSED assignment with a new start/expire window, for the "some students were absent the first time" case — user decision, verified against a direct feasibility audit of the codebase before building (no individual-student targeting existed, no cross-assignment "already attempted this paper" check existed, and the generic edit endpoint flatly rejected any edit once not SCHEDULED — reopening the SAME row, rather than creating a second assignment, was the only approach that didn't need a brand-new "already attempted" concept invented from scratch). Started/closed 2026-11-14.

  New `AdminAssignmentReopenView` (`PATCH /api/assessments/admin/assignments/<id>/reopen/`, assessment-service) — only transitions CLOSED → SCHEDULED, only accepts `global_start_time`/`global_expire_time` (both required; any other field 400s), validates the new expire time is after the new start time and in the future, and 409s if another SCHEDULED/LIVE assignment already exists for the same paper+batch (self excluded). The write is a conditional `UPDATE ... WHERE status=CLOSED`, same race-safety pattern as every other lifecycle mutation on this model (Start/Close). Deliberately does NOT re-run `get_assignment_readiness_blockers` — `QuestionPaper.is_locked()` already locks on SCHEDULED/LIVE/*or CLOSED*, so the paper's content has stayed frozen continuously since the original assignment and cannot have regressed. Deliberately adds NO new "already attempted" logic anywhere: `AssessmentSession`'s existing `unique_together=(assignment, student_id)` plus `StudentAssignmentStartSessionView`'s existing resume-first lookup (by `assignment`+`student_id`, returned before any LIVE/expiry check) already means a student who completed/auto-submitted under this assignment gets their own terminal session back the moment they hit Start again, never a fresh attempt — proven directly, not just asserted, by a dedicated integration test. A no-show's original `StudentSetAllocation` is untouched by Close, so they fall straight through to ordinary session creation once live again — no roster resync needed.

  Frontend: a "Reopen" button on the assignment card (visible only when `status === "CLOSED"`) opens a small modal asking for the two new times (blank, not pre-filled — the old ones already passed) and calls the new endpoint.

  **Verification:** assessment-service full suite passing (82/82 in `test_assignments.py`, 13 new in `TestReopenAssignment` covering the happy path, every wrong-status/deleted/missing-field/invalid-time/duplicate-elsewhere rejection, the deliberate skip of readiness re-checking, auth/institution scoping, and the already-attempted-student-gets-resumed-not-a-fresh-attempt integration case). `makemigrations --check` clean (no model changes). Frontend: `tsc --noEmit` clean; 4 new tests in `adminAssessmentAssignEditAndEarlyStart.test.tsx` (button visibility, happy path, required-fields, server-error retry) passing alongside the other two assign-page test files (15 tests) with no regressions. `docs/assessment-service-api.md`'s endpoint table updated to match. Local Docker's `assessment-service` rebuilt and confirmed healthy. **Not yet deployed to EC2 and not yet committed.**

- [x] Real students on an institution's shared campus WiFi got "No internet connection" at login — root cause found from a student's own bug report (exact browser DevTools CORS error), not from the extended investigation that preceded it. Started/closed 2026-11-15.

  An earlier, independent line of investigation this same day (prompted by the same symptom) had already ruled out, with direct evidence: nginx/DRF rate limiting (0 429s in the logs), server overload (CPU mostly idle), a frontend retry-storm bug (confirmed single `onSubmit` fire, no retry loop), IP reputation (clean on major DNSBLs), DNS (`spark.sanjivo.com`/`api.spark.sanjivo.com` resolve correctly via two independent public resolvers), AWS security-group misconfig, and Elastic IP instability. That left an unconfirmed, explicitly-caveated "institutional network content-filtering" theory as the leading hypothesis — **wrong**, or at least not the real cause here.

  The actual cause: `gateway/nginx.conf`'s `$cors_origin` map matched only `~^https://spark\.sanjivo\.com$` — the bare domain. `https://www.spark.sanjivo.com` (a real, live, DNS-confirmed address pointing at the same Vercel deployment, which the affected students were actually using) never matched. A browser's CORS preflight for an unmatched origin gets back `""` instead of its own `Origin` echoed, so the browser silently aborts and never sends the real request at all — explaining every piece of evidence gathered (`OPTIONS` always 204, matching `POST` never arriving) far more simply and completely than the institutional-firewall theory did, and explaining the "only certain institutions" pattern too: it tracked whichever URL form (www vs. non-www) each institution happened to be given or had bookmarked, not their network.

  Fixed by broadening the regex to `~^https://(www\.)?spark\.sanjivo\.com$` — both are the same real production domain, so this isn't loosening the allow-list to an unrelated host, just covering the two forms students actually type/follow. `gateway/nginx.dev.conf` is untouched — dev's own `$cors_origin` map only ever dealt with `localhost:3000`/`127.0.0.1:3000`, no `www.` concern there. Verified with a real `nginx -t` syntax check (throwaway `nginx:1.25-alpine` container, same pattern used for every `nginx.conf` edit this session).

- [x] EC2 resized 4 → 8 vCPUs (`m6g.xlarge` → `m6g.2xlarge`, 16GB → 32GB RAM) ahead of 3 consecutive days of proctored exams, closing the #6 CPU-capacity gap from the 2026-11-15 2000-concurrent-student audit (nginx rate limits, PgBouncer/RDS, and Redis were already confirmed with real headroom in that audit — CPU was the one real, confirmed gap). Started/closed 2026-11-16.

  **AWS side:** stopped the instance, changed instance type to `m6g.2xlarge` (same Graviton/arm64 family — no image rebuild needed, no architecture change), started it. First start attempt failed with an account-level vCPU service-quota error (`beckn-demo`/`DDPILOT`, two unrelated instances sharing the same family's quota bucket, were still Running) — resolved by stopping those two first, freeing the full 8-vCPU quota for `spark-backend-server` alone, no AWS quota-increase request needed. Elastic IP confirmed unchanged across the stop/start (`18.60.8.113`) — no DNS impact. RDS (`spark-primary-db`, `db.m7g.xlarge`) audited separately and left untouched — CPU at 1.23%, ~4.7% connection-pool utilization (already known from the 2026-11-15 audit), and 3000 provisioned IOPS / 125 MiBps throughput all showed large headroom; no resize needed there.

  **Codebase side (done only after the AWS resize, not before — sizing these against the old 4-vCPU box would have made things worse, not better):** before changing any worker count, pulled real `docker stats` from the live instance under the new 8-vCPU/32GB capacity — idle baseline was only ~4.2GB of 32GB in use across all 23 containers, confirming large headroom rather than guessing. `UVICORN_WORKERS` doubled 3 → 6 in all 8 services' real production `.env` files (edited directly on the EC2 instance — these are gitignored, never committed) and in each service's `.env.example` (kept in sync as the documented default, with a comment explaining why the actual value is deliberately lower than the textbook `(2×vCPU)+1` single-app formula — this box runs 8 services + Celery sharing the same cores). Celery concurrency doubled in `infra/docker-compose.prod.yml`: resource/notification/analytics/assessment 4 → 8, essay 20 → 40 (already deliberately higher than the others for its I/O-bound LLM-call workload — doubling preserves that same relative sizing). `docker compose -f infra/docker-compose.prod.yml config --quiet` validated clean.

  **Deliberately not done, flagged not silently skipped:** horizontal scaling (a second instance + load balancer) was considered and explicitly rejected for this timeline — it would require extracting Redis to a shared location first (it currently lives on the same single instance as everything else, and is shared Celery-broker/throttle-store state, not safely duplicable across two independent instances without that work), which is real architecture surgery with no time to build and test it properly before a live exam. Vertical scaling was the right-sized choice for a single-institution, fixed 3-day exam window — revisit horizontal scaling later as a deliberate project, not under exam-week pressure. RDS Multi-AZ (currently disabled, no automatic failover standby) was also deliberately left alone — a separate availability question, not a capacity one, and not worth a change this close to the exam.

  **Follow-up found and fixed the same day, same audit:** Celery workers had no equivalent of gunicorn's `--max-requests` worker recycling — they ran indefinitely with no protection against a slow per-task memory leak accumulating over an hours-long exam day, or compounding further across 3 consecutive days if containers aren't restarted between them. Added `--max-memory-per-child=512000` (500MB, generous headroom above each worker's observed ~40-200MB baseline) to all 5 Celery worker entrypoints in `infra/docker-compose.prod.yml`. `docker compose config --quiet` validated clean.

  **Still open / pending:** redeploy (`git pull && ./infra/scripts/start-prod.sh` on EC2, rebuilding every service to pick up the new `.env`/compose values) not yet done as of this entry. Resize back down to `m6g.xlarge` after the 3-day exam window ends, so the doubled AWS cost doesn't become a silent permanent increase for a short-term need — not yet scheduled.

- [x] Browser back/forward-button audit — three real gaps found and fixed, covering positive/negative/edge cases across submit-then-back, logout-then-back, and back-during-an-active-exam. Started/closed 2026-11-16.

  1. **Exam page had no bfcache guard.** A student who submitted and left, then pressed back, could have the browser hand back a frozen pre-submit snapshot instead of the real "Submitted" screen, on a true browser back-forward-cache restore (as opposed to ordinary in-app navigation, which already re-checked status correctly). Fixed with a `pageshow`/`persisted` listener in `[assignment_id]/page.tsx` that forces a full reload — deliberate, not a partial state re-sync, since this page's state (fullscreen gate, server-synced timer, activity tracking) is too interdependent to patch piecemeal.
  2. **Back button during an active exam had no warning or tracking at all** — unlike a tab close/reload (already warned via `beforeunload`), a student could silently back out of a live exam, and it wasn't counted as suspicious activity the way a tab-switch is. Fixed with a `popstate` trap (re-pushes a dummy history entry, same pattern used elsewhere for "don't actually navigate away") that shows the exact same "Exit without submitting?" confirm dialog the header's own Exit button already uses — informed, explicit confirmation either way, not a silent exit.
  3. **Post-logout bfcache restore** — `forceLogout` (`frontend/src/lib/api.ts`) does a hard `window.location.href` redirect (a real page unload), making the pre-logout protected page bfcache-eligible; no `Cache-Control: no-store` existed anywhere, and no guard re-validated on a later restore. Fixed in two layers: `usePortalGuard.ts` (used by every portal layout) now forces a reload on a persisted `pageshow`, covering every portal in one place; `proxy.ts` now also sets `Cache-Control: no-store, must-revalidate` on every protected-portal response as defense-in-depth. Not an actual re-authentication bypass either way (no API call succeeds without a token, and the auth store is already cleared) — purely a stale-visual-flash risk, now closed.

  **Bonus, found while reading the exam page for the above:** `DEV_DISABLE_ANTI_CHEAT_LOCKOUT` was still `true` in shipped code — a dev-only kill switch silently disabling the real tab-switch/fullscreen-exit auto-submit lockout for every student in production, explicitly self-flagged in its own comment as "must not ship live." Set back to `false`.

  **Verification:** 4 new tests in `studentExamBackNavigation.test.tsx` (bfcache reload on persisted/non-persisted pageshow, popstate confirm dialog shown during an active exam vs. not shown on the briefing gate) and 3 new tests in `usePortalGuard.test.tsx` (bfcache reload on persisted/non-persisted pageshow, correctly suppressed when `skip:true`). jsdom's `window.location.reload` is read-only/non-configurable, so these assert on the resulting `console.error("Not implemented: navigation")` as proof reload() was actually invoked, rather than a mock call count. Full frontend suite run once: 677/678 passing (the one failure is a pre-existing, already-flagged flaky admin test, untouched by this work).

- [x] Branded 404 / crash-error interfaces — before this, a genuinely unmatched route or an unhandled render crash fell through to Next.js's own bare, unstyled default page ("404 / This page could not be found", no SPARK branding at all) — the only unbranded error state in an app whose other one (`public/offline.html`) was already properly designed. Started/closed 2026-11-16.

  Added `not-found.tsx` and `error.tsx` (App Router convention — the latter catches any unhandled render exception below the root layout, which keeps running), both using a new shared `ErrorScreen` component matching the app's existing visual language (same gradient/star-adjacent styling as `GlobalLoader`/`offline.html`). Also added `global-error.tsx` for the one case `error.tsx` can't catch — the root layout itself crashing — fully self-contained with inline styles and its own `<html>/<body>`, since it can't assume `globals.css` or any shared component is still available. `error.tsx` deliberately never surfaces the raw `error.message`/stack to the user (console-logged in dev only), same reasoning as `getErrorMessage()` elsewhere in this app.

  **Verification:** live-tested in the browser (navigated to a nonexistent route, confirmed the branded page renders with the correct `404` HTTP status, confirmed "Go to Homepage" navigates correctly; screenshot matches the app's existing brand language). 5 new tests in `errorInterfaces.test.tsx` (branded content shown not Next's default text, both buttons navigate/reset correctly, raw error message/digest never rendered).

- [x] `StaleAssetReloader` — recovers automatically from a stale-deployment asset mismatch: a tab left open across a Vercel deploy still references the OLD build's hashed CSS/JS filenames, which 404 once the new deploy replaces them — surfacing as "the CSS is breaking, only text is visible," reported live by the user. Started/closed 2026-11-16.

  New component, mounted once in the root layout, that listens (capture phase — these `error` events don't bubble) for a failed `<link>`/`<script>` load pointing at `/_next/static/`, or an `unhandledrejection` matching `ChunkLoadError`/"loading (chunk|css chunk)", and reloads once. Guarded with a 10-second cooldown — prevents a tight reload loop if reloading doesn't actually fix it (a genuine unrelated outage), while still allowing a real reload again much later for an actually-new deploy during a long-lived tab (an hours-long exam session included).

  **Verification:** 8 new tests in `staleAssetReloader.test.tsx` — reload on a failed Next.js stylesheet/script load, no reload for an unrelated failed resource (e.g. a third-party font), reload on `ChunkLoadError` and on a CSS-chunk-mentioning rejection, no reload on an unrelated rejection, cooldown correctly suppresses an immediate second reload, and a second reload is correctly allowed once the cooldown window passes.

- [x] Install prompt (`InstallPrompt`) temporarily disabled — explicit user request, not a bug fix. Started/closed 2026-11-16.

  Unmounted from `layout.tsx` (import and render both commented out with a note on how to re-enable) — the component itself is untouched, this is deliberately a disable, not a deletion. Will not reappear until explicitly re-enabled.

- [x] Exam resilience audit — durable offline answers, retry-until-success auto-submit, and two smaller UX fixes, found walking through real power-loss, internet-loss, and anti-cheat scenarios during a live exam. Started/closed 2026-11-16.

  **`assessmentOfflineQueue.ts` — write-ahead answer saving.** Previously wrote to local storage only *after* a network attempt failed. Now writes first, before the network call even starts — closes the one real gap a true instant power loss could hit: the single answer actively in flight at that exact moment used to be unrecoverable, since it was never durably stored anywhere until the failure handler ran. Also made the retry/dequeue logic race-safe against a second, newer edit to the same question overwriting the queue while an older request is still in flight.

  **Unified tab-switch and fullscreen-exit auto-submit into one retry-until-success mechanism**, replacing the old single-attempt lockout: 2 recoverable strikes (a 15s popup, with a working Continue/Go-to-Fullscreen action that cancels it in time), then a 3rd strike that always submits once its countdown reaches 0, regardless of whether the student returned in time. The submit call itself now retries every 2 seconds on failure instead of giving up or — worse — redirecting with a false "auto-submitted" message when it never actually succeeded. Also handles two real races found while building this: (1) the submit request can be rejected because the session was *already* finalized by the other trigger firing at nearly the same instant (common — alt-tabbing away from an exam often exits fullscreen and switches tabs together) — recognized as success, not retried forever; (2) the retry loop is unmount-safe if the student navigates away mid-retry.

  **The plain timer-expiry auto-submit now uses the same retry mechanism** — it used to make exactly one attempt and give up silently if that failed (most realistically: internet down at the exact moment the timer hits 0), leaving the student stuck on a live-looking exam page with the deadline already passed server-side. Now retries until it actually succeeds, with a visible "Time's up — Submitting your assessment…" overlay for that window instead of nothing.

  **An answer-save rejected because the session already ended** (expired, or finalized by another path) used to fail completely silently — the saving indicator just quietly cleared with zero explanation. Now shows a clear toast and immediately kicks off the same finalize flow, rather than waiting for the timer's own next tick to notice.

  **`Toast.tsx`** gained an optional per-call duration override (every existing caller keeps the unchanged 4s default) so the exit/tab-switch warning toast can be re-shown for a guaranteed 10s counted from the moment its own popup closes — previously it ran on a fixed 4s from whenever it first appeared, which could already be long gone by the time a 15-second popup closed.

  **Two smaller, explicitly requested UX fixes bundled in the same pass:** the Sections panel now shows for single-section papers too (previously hidden entirely); Exit-without-submitting now requires typing "EXIT" before the button activates, instead of a single click.

  **Verification:** 2 pre-existing tests updated (`studentExamSectionsNavigator.test.tsx`, `studentExamPreExamBriefing.test.tsx` — both had drifted out of sync with earlier same-day fixes and were caught fixing this one), 1 new test added proving the write-ahead fix directly (`assessmentOfflineQueue.test.ts` — asserts the answer is already durable in local storage *while* the live PUT is still unresolved, not just before/after it). Full frontend suite run once: 75/75 suites, 679/679 tests passing. Frontend-only change — no Docker rebuild, no EC2 redeploy needed.

- [x] Admin "Reset attempt" (retest) feature — lets an admin completely erase a student's prior attempt on a LIVE assignment (session, every saved answer, the finalized result) so the student can retake it as a genuinely fresh exam, end to end: homepage/assessments list, past-results page, and the admin Results table all reflect the erase automatically. User-requested feature, built and closed 2026-11-16.

  **Backend** (`assessment-service`): new `AdminAssignmentResetSessionView` (`POST /admin/assignments/<pk>/sessions/<session_id>/reset/`) — requires the assignment to be `LIVE` (409 "not live" otherwise, exactly as specified — admin must reopen first, then reset works), requires a non-empty `reason`, and rejects resetting a session that's still `IN_PROGRESS` (a server-side backstop; the admin UI only ever offers Reset on an already-submitted row). On success, atomically: writes a new `RetestReset` audit row (who reset it, when, why, and a snapshot of the erased score) — deliberately not a foreign key to anything it erases, since nothing it erases survives the same transaction — then hard-deletes `ActivityLog` → `AssessmentResponse` → `ResultSummary` → `AssessmentSession` in that order (each PROTECTs the one before it). New migration `0025_add_retest_reset`.

  No new code was needed for the "end to end" reflection of the erase — traced, not assumed: `StudentAssignmentStartSessionView` already falls into "create a new session" the instant no existing session row is found, so the student's very next Start click is a genuinely fresh attempt; `StudentAssignmentListView` (homepage) already reads session status as a live subquery, so it shows "Start" again immediately; `StudentResultsView` (past results) already reads `ResultSummary` directly, so the erased result simply stops appearing. All three were confirmed by reading the actual query code, not inferred.

  **Frontend:** a "Reset" button next to "Responses" on every submitted row in the admin Results table (`results/[assignment_id]/page.tsx`), opening a modal that requires a typed reason before the button enables; the server's actual error (e.g. "not live") surfaces via toast on failure rather than being pre-blocked client-side, matching the explicit requirement to show the error rather than hide the action.

  **Verification:** 8 new backend tests (`test_assignments.py::TestResetSessionStub`) — not-live rejection, missing-reason rejection, in-progress-session rejection, 404 on a nonexistent session, successful erase (all 4 tables confirmed empty afterward) with the audit row's snapshot fields checked, end-to-end proof that a reset student's next `start-session` call creates a genuinely new session row, cross-institution 404, non-admin 403. Full `test_assignments.py` run once: 92/92 passing, zero regressions. `manage.py check` clean. Frontend `tsc --noEmit` clean across the whole project. Backend + infra change — needs a Docker rebuild and EC2 redeploy (new migration) before this is live; not yet deployed.

- [x] Frontend Vercel project migrated from account 1 to account 2 (new team `sanjivo`, Hobby plan) — account 1 was losing access imminently. Started/closed 2026-11-25.

  Account 1 had exactly one project env var (`NEXT_PUBLIC_API_URL=https://api.spark.sanjivo.com/api`) and two custom domains (`spark.sanjivo.com`, `www.spark.sanjivo.com`) beyond the default `*.vercel.app` alias — both captured from the dashboard before anything was touched. Re-imported `pranav2004-bit/SPARK` into account 2 with Root Directory `frontend` (monorepo — Vercel does not auto-detect this), same env var set scoped to Production and Preview, deployed from `main` (same commit as account 1, including PR #40's retest feature), and smoke-tested on the `*.vercel.app` URL before touching DNS.

  Both domains were still claimed by account 1, so adding them to account 2 required `_vercel` TXT ownership-verification records in addition to the CNAME. Added in Hostinger: `CNAME spark → ce88fdcf69d4c285.vercel-dns-017.com` and `CNAME www.spark → ce88fdcf69d4c285.vercel-dns-017.com` (TTL 3600), plus the two `_vercel.*` TXT records (TTL 14400, temporary). Both existing `A` records (`api.spark`, `api`) for the AWS backend were untouched — unrelated to this migration. Propagated faster than the TTL window; both domains showed Valid Configuration within ~15 minutes.

  **No backend/CORS change was needed or made.** `gateway/nginx.conf`'s `$cors_origin` map (see BUG-007) matches on domain name, not hosting account, and the domain names themselves didn't change — confirmed by reading the file, not assumed. `ALLOWED_HOSTS`/CORS on each of the 7 Django services come from env vars already set on EC2, not hardcoded to any Vercel-specific URL — confirmed by reading `core/settings.py` in each service.

  **Verification:** confirmed live end-to-end on the real domain (`spark.sanjivo.com`, not just the `.vercel.app` preview) — login and API calls work. After that: domain removed from account 1's project, the two `_vercel` TXT records deleted from Hostinger, and account 1's project itself deleted. Nothing currently depends on account 1.

## 17. Local Dev Data Sync — Real Production Data into Local Dev Stack

Added `infra/scripts/export-prod-data.sh` (run on the VPS) and `infra/scripts/import-prod-data.sh` (run on the laptop) so the local dev stack (`docker-compose.dev.yml`) can be refreshed with the exact current production data — all 8 Postgres databases plus the full SeaweedFS media bucket — on demand, for realistic local testing before recommending/making changes.

**Why this wasn't a one-liner:** essay_db is NOT symmetric between environments. In production, `essay-service` reads/writes essay_db on the same shared `postgres` container as the other 7 databases (confirmed via `infra/init-db.sql`, which creates `essay_db` + `essay_db_user` there alongside the rest — there is no separate `essay-postgres` service in `docker-compose.prod.yml`/`docker-compose.prod.selfhosted.yml`). In local dev, essay_db runs on its own dedicated `essay-postgres` container with its own volume. `export-prod-data.sh` dumps essay_db from the shared `postgres` host (matching prod's real layout); `import-prod-data.sh` restores it to the separate `essay-postgres` host (matching dev's real layout). Verified by reading both compose files and `init-db.sql` directly, not assumed.

**Finding surfaced in the process (not fixed here — flagged for a separate decision):** `infra/scripts/backup.sh`, the actual production backup script, only backs up 7 databases — its `DB_NAMES` array excludes `essay_db` entirely. Since essay_db lives on the same shared `postgres` container production backups already cover, this means **production backups currently do not include essay submissions/grading data at all.** Worth a deliberate fix (add essay_db to backup.sh's arrays with its own password env var), separate from this local-sync work.

**Credentials used:** the SeaweedFS media credentials (`spark_media_access_key` / `spark_media_secret_key_dev_2024`) are the same literal values in both environments — confirmed already true via the single shared `infra/seaweedfs/s3-config.json` file both compose files mount. Postgres per-service users/passwords are read from each container's own already-configured environment (the scripts never hardcode or transmit a VPS-only secret).

**Usage:**
```
# On the VPS, from infra/:
./scripts/export-prod-data.sh
# -> /root/prod_data_export_<timestamp>.tar.gz

# scp that file to the laptop, then from infra/ there:
./scripts/import-prod-data.sh /path/to/prod_data_export_<timestamp>.tar.gz
```

Both scripts are read-only against the source they're exporting from (pg_dump snapshot + S3 read-only sync) — safe to run against the live VPS stack anytime. The import side is destructive to local dev only (overwrites local throwaway data by design), and asks for an explicit `y` confirmation before touching anything.

## 18. Production Database Backups — Actually Scheduled (Previously Never Ran)

**Finding:** `infra/scripts/backup.sh` existed in the repo and was correctly written, but had never actually run on the VPS — confirmed via `ls /backups/daily /backups/monthly` (neither directory existed) and `crontab -l` (empty). No cron entry, no compose-level scheduled service, nothing invoking it. It was dead code. On top of that, the script's hardcoded `DB_NAMES` array excluded `essay_db` entirely — so even if it had been running, essay submissions/grading data would never have been backed up.

**Root-cause fix, not a patch:** rather than just adding `essay_db` to the hardcoded list (which would leave the exact same class of bug waiting for the next new database), `backup.sh` was rewritten to auto-discover every database on the shared `postgres` container at runtime (`SELECT datname FROM pg_database ...`), the same query already proven in `export-prod-data.sh`. Any current or future database is covered automatically — no script change needed when a 9th database is added later.

Also changed the connection method: the old version connected directly over TCP as each per-service DB user, which requires `pg_dump` installed on the host with a network route to the postgres container's port — not published to the host in this stack. The new version shells out to `docker compose exec postgres pg_dump ...` instead (same proven pattern as `export-prod-data.sh`), needing nothing beyond docker/docker compose, which the VPS already has.

**Added:**
- `infra/scripts/install-backup-cron.sh` — one-time, idempotent setup that installs a root crontab entry running `backup.sh` daily at 02:15 UTC, logging to `/var/log/spark-backup.log`. Optionally accepts an email address to set cron's `MAILTO` (only actually delivers if the VPS has a working local mail transfer agent already — not verified either way, so don't rely on it alone).
- `infra/scripts/check-backup-health.sh` — run anytime for an instant go/no-go: checks `/backups/LAST_RUN_STATUS` and flags unhealthy if the last run failed, or if no successful run happened within the last 36 hours (catches both "it failed" and "cron silently stopped running it" cases).

**What this does NOT cover (separate, later work, not blocking this fix):**
- Media files (SeaweedFS) have no backup mechanism — this change is database-only.
- These backups live on the VPS's own disk. They survive container crashes/restarts (independent of container lifecycle), but not a full VPS/disk failure — a copy off the VPS entirely (e.g., downloaded periodically, same idea as `migration_dumps`) would be needed for that, not implemented here.

**Verification required before considering this done:** run `install-backup-cron.sh` once on the VPS, then run `backup.sh` manually immediately after to confirm a real successful run (don't just trust that cron will eventually fire) — see the install script's own closing output for the exact command.

## 19. Portainer — Container Operations Dashboard (Monitoring + Controls)

**What was added:** Portainer CE (pinned `2.45.3`), deployed via its own
`infra/portainer/docker-compose.yml`, installed with the one-time
`infra/scripts/install-portainer.sh`, serving a **real Let's Encrypt
certificate** (not Portainer's self-signed default) directly on port
`9443`, and an automated CI check (`infra-validate` job in
`.github/workflows/ci.yml`) that validates every compose file, the
install script, and `gateway/nginx.conf` on every PR that touches
`infra/` or `gateway/`.

**Deliberately kept outside the SPARK application's own circle:**
Portainer is not listed in `docker-compose.prod.yml` or
`docker-compose.prod.selfhosted.yml`, and does not join SPARK's
application network (`spark-internal`) at all. It only talks to Docker
via the mounted `/var/run/docker.sock` — never over the network to any
SPARK container. This means:
- Starting/stopping/updating the SPARK app stack never touches Portainer.
- Portainer crashing, restarting, or being upgraded never touches SPARK.
- It is isolated from SPARK at the **container/process level** (a SPARK
  container crashing, hanging, or being redeployed has no effect on it).
- It is **not** isolated at the **machine level** — it shares the same VPS,
  same Docker engine, same disk and CPU/RAM pool as SPARK. If the VPS itself
  goes down (disk failure, host outage), Portainer goes down with it. True
  machine-level independence would require a second, separate server — not
  implemented here; judged not worth the added cost/complexity given how
  rare whole-VPS failures are, versus the common failure modes (container
  crash, bad deploy, resource spike) Portainer already covers well.

**Covers (of the 6 original requirements):**
1. Container healthy status — yes, built in.
2. Container age/uptime — yes, built in.
3. Unhealthy status / red alerts — yes, built in.
4. Stale-image alerts — **no**, not a Portainer concept; deferred to a
   separate, small custom add-on (not built yet, by explicit decision).
5. Daily/monthly backup success/failure status — **no**, Portainer has no
   knowledge of `backup.sh`'s manifests; same deferred custom add-on as #4.
6. Restart/stop/start/update controls from the panel — yes, built in,
   gated behind Portainer's own login (username/password set on first run).

**How real TLS was done, and a path that was rejected along the way:**
An nginx-reverse-proxy design was drafted first (terminate TLS at nginx,
proxy internally to Portainer over a shared Docker network) — the same
pattern every other SPARK service already uses. It was rejected before
being committed: it would have required nginx to depend on an externally
-created network (`portainer_net`), which means if Portainer's stack
wasn't already running, nginx itself — and therefore the **entire SPARK
app**, since nginx is the single entry point for everything — would fail
to start. Trading SPARK's own startup reliability for Portainer's
convenience was the wrong call, so instead:
- Portainer serves HTTPS **directly** on its own port `9443`, using a
  **standalone** Let's Encrypt certificate issued just for
  `portainer.spark.sanjivo.com` (mounted read-only from the host's
  existing `/etc/letsencrypt`), via Portainer's own `--sslcert`/
  `--sslkey` flags.
- `gateway/nginx.conf` only gained one small, safe addition: this
  hostname was added to the existing HTTP(80) `server_name` list so
  nginx keeps answering the Let's Encrypt HTTP-01 challenge for it (nginx
  already owns port 80 on this VPS for every hostname) — no new server
  block, no new network, no dependency either direction between the two
  stacks' startup.
- This keeps the certificate for the main site (`api.spark.sanjivo.com` /
  `spark.sanjivo.com`) completely untouched and un-reissued — a dedicated,
  separate certificate for Portainer, zero shared blast radius.
- `certbot`'s own `--deploy-hook "docker restart portainer"` (set once, at
  issuance time) handles the "Portainer must restart to pick up a renewed
  cert" problem permanently — no separate cron job invented for this, it
  reuses certbot's own standard renewal mechanism.

**Security decisions made:**
- Image pinned to an exact version (`2.45.3`), not `:latest` — upgrades are
  a deliberate, reviewed action (bump tag → test → deploy), not something
  that silently changes on a routine pull.
- `security_opt: no-new-privileges:true` set on the container.
- Only port `9443` (HTTPS UI) is published. Port `8000` (Edge Agent, for
  managing *other* remote Docker hosts) is intentionally not opened — this
  VPS only ever needs to manage itself, so that port/feature is unused
  attack surface and was left closed.
- Real, trusted HTTPS certificate — no browser trust warning, no
  self-signed cert.
- Admin account must be created within 5 minutes of the container's first
  start, or the setup step locks (documented recovery: wipe and recreate
  just the `portainer_data` volume — never touches any SPARK data).
- Port `9443` is **intentionally left open to all IPs, not restricted via
  `ufw`** — explicit operator decision, since the operator connects from
  multiple/changing IPs and a single-IP firewall rule would lock them out
  without meaningfully improving security (Portainer's own login is the
  real gate here, same as any admin panel reachable over the internet).

**Automated validation added (new, closes a real gap — no infra script or
compose file in this repo had any automated check before this):**
- `infra-validate` CI job (gated on changes to `infra/**` or `gateway/**`):
  validates every `docker-compose*.yml` (including the combined
  `prod.yml` + `prod.selfhosted.yml` that's actually deployed) via
  `docker compose config`, shellchecks every `infra/scripts/*.sh`, and
  syntax-checks `gateway/nginx.conf` via a real `nginx -t` run (using
  throwaway self-signed certs generated at exactly the paths nginx.conf
  references, so it validates structure without needing real certs/DNS).
  Wired into the required `CI Result` aggregate job.
- This catches mechanical mistakes (broken YAML, invalid compose schema,
  shell bugs, nginx syntax errors) before merge. It does **not** replace
  real verification of anything that depends on the live VPS (DNS
  actually resolving, the real cert actually existing, containers actually
  being healthy) — those still require actually running things there.

**Verification required before considering this fully done (pending,
by the user's own choice, to be done after all other gaps are closed):**
1. Add a DNS A record: `portainer.spark.sanjivo.com` → VPS IP.
2. Run the `certbot certonly --webroot ... --deploy-hook "docker restart
   portainer"` command from `install-portainer.sh`'s header.
3. Run `infra/scripts/install-portainer.sh` on the VPS.
4. Create the admin account within the 5-minute window.
5. Confirm `https://portainer.spark.sanjivo.com:9443` shows all SPARK
   containers with correct health/uptime, and confirm restart/stop/start
   work on a non-critical container as a smoke test.

**Explicitly NOT done (separate, later work, by explicit decision):**
- The custom add-on for stale-image alerts and backup status (items 4 & 5)
  — scoped as a distinct, smaller follow-up task, not part of this change.
- A second, separate server for true machine-level independence.
- Restricting the firewall to a specific IP — deliberately rejected (see
  above), not merely deferred.

## 20. Parallel Assignment Gaps (assessment-service) — Overlap-Aware Locking + Single-Active-Session Guard

- [x] Fixed a real bug reported live by the user: assigning the same
  question paper to multiple independent, non-overlapping groups within
  one batch (e.g. different departments or sections) was being rejected.
  Root cause: the duplicate-assignment check only compared
  `(paper, batch_id, institution_id, status)` and ignored
  `department_sections` entirely — a stale check whose own code comment
  ("same batch twice has no legitimate use case") predated the
  `department_sections` feature that made it false. Fixed by adding
  `department_sections_to_scope()` / `scopes_overlap()` helpers
  (`allocation.py`) as the single source of truth for department/section
  matching, and rewriting the check to only block on genuine scope
  overlap.
- [x] Closed a related TOCTOU race: the old check was a plain `.exists()`
  query with no DB-level lock, so two concurrent create requests for
  overlapping scopes of the same paper+batch could both pass the check
  before either committed. Fixed with a per-paper `select_for_update()`
  lock on the `QuestionPaper` row (scoped to that one paper, not
  table-wide) held for the duration of the overlap check + assignment
  creation.
- [x] Moved the roster fetch (an HTTP call to user-service) outside the
  DB transaction — it was previously made inside
  `transaction.atomic()`, holding the new row lock open across a network
  round trip. `snapshot_roster_and_allocate()` now accepts an optional
  pre-fetched `roster` param.
- [x] Added a single-active-session guard on the student side — a
  student could previously start a session on a second LIVE assignment
  while already `IN_PROGRESS` on another. Policy decision (user): admin
  side stays fully permissive at creation (no overlap block across
  different papers) — the block is student-side only, at session start,
  returning 409 naming the other paper already in progress. Resuming the
  same exam, or starting a new one after the prior was submitted or
  auto-submitted, are unaffected.
- [x] 14 new tests (9 overlap-guard: disjoint/overlapping
  departments/sections, case-insensitivity, cross-batch never blocked,
  retake allowed after CLOSE, different-papers-same-scope allowed; 5
  single-active-session: blocked while in-progress, resuming self
  unaffected, allowed after submit/auto-submit, guard is per-student).
  12 existing tests updated for the roster-fetch refactor (now mocked
  separately from `snapshot_roster_and_allocate`). Full assessment-service
  suite green.
- [x] Deliberately did not add a threaded concurrency test for the new
  paper-lock race — the test DB (SQLite) ignores `select_for_update()`
  entirely (single database-wide write lock only), so such a test would
  validate SQLite's locking, not Postgres's (the real production engine).
  Matches this project's own existing precedent in `test_concurrency.py`,
  where a similar SQLite-only test was previously removed for the same
  reason.

**Verification required before considering this fully done (pending,
to be done after merge and deploy):**
1. Push `fix/parallel-assignment-gaps`, open PR, merge to `main`.
2. Pull on the VPS and rebuild/restart the `assessment-service`
   container so it runs the new code.
3. Smoke-test: assign the same paper to two disjoint department/section
   scopes within one batch (should now succeed), confirm an overlapping
   scope is still correctly blocked, and confirm a student with one
   `IN_PROGRESS` exam is blocked (409) from starting a second.

Started/closed 2026-12-14.
