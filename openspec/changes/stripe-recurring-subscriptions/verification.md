# Stripe recurring subscriptions — local verification

Date: 2026-12-24. Base: `0f21091`. Proposal and implementation plan approved by the user. The local verification snapshot below preceded submission; the subsequent authorized submission and release results are recorded separately. No spec synchronization/archive, real Stripe configuration change, charge, refund or subscription cancellation was performed.

## Status

Implementation and focused regression checks are complete. **The two complete API attempts were invalidated by concurrent resets of the same disposable database; this change is not fully verified or release-ready.** Native process inspection proved that stopping the older wrapper left its Windows Python child running alongside the new runner. The first admin-audit file (11 tests) and recurring Checkout file (4 tests) passed on the separate review database. Owned process-tree cleanup is complete. The serial full run (`backend-full-serial.log`) finished with **2,697 passed, 7 failed in 1,669.75s**; all seven failures are in the legacy migration tests loaded before their correction. The corrected migration/schema group passed all 16 afterward. This is not described as a passing latest-source full suite; clean committed-source CI is the mandatory TEST deployment gate. Independent review is unavailable in this workspace; the final review was a separate author self-review.

## Environment and boundaries

- New disposable PostgreSQL 18.7 at `127.0.0.1:55461`, database `saiflow_test_recurring`; no restored, development, TEST or production database reused.
- A separate disposable `saiflow_test_recurring_review` database isolated final-review integration tests from the original full-suite runner. Integration processes using the same database ran serially.
- Python commands ran under `services/api`; `NO_PROXY=localhost,127.0.0.1` avoids the inherited malformed IPv6 proxy environment. Node commands used cached pnpm 12.11.2.
- Logs, local browser fixtures, development-server output and isolated production builds are under `temp/stripe-recurring-subscriptions/`.
- Existing unrelated tracked/untracked changes were retained, including monitoring, deployment and other OpenSpec verification work. Existing User Manual/deployment content was preserved outside billing edits.

## Submission and TEST release authorization

The user explicitly requested “提交并部署” on 2026-12-24. The submission is limited to this change; unrelated monitoring, deployment cleanup, other changes' verification and lockfile work remain unstaged. Deployment target is TEST from `develop`, through the existing GitHub Actions full CI and automatic Deploy gate; no production, real Stripe configuration/payment/refund/cancellation or predecessor archive authorization is inferred.

The serial local suite loaded pre-fix migration tests and reported seven failures in the migration group. A separate review-database run reproduced the stale `0034` head assertion and the old rollback attempting to remove `payment_orders` before dependent `0035` tables. Head expectations now use `0035`, and the legacy roundtrip downgrades/upgrades `0035` in dependency order. Migration plus recurring-schema regression: **16 passed in 20.69s**. Ruff/check-format and whitespace checks passed. No application behavior or old migration was changed for these findings. The complete local run finished with 2,697 passed and these seven failures, all corrected by the subsequent 16-pass migration/schema regression:

- `test_cancellation_migration_head_and_roundtrip`
- `test_cancellation_migration_refuses_evidence_loss[cancelled-False]`
- `test_cancellation_migration_refuses_evidence_loss[needs_attention-False]`
- `test_cancellation_migration_refuses_evidence_loss[resolved-False]`
- `test_cancellation_migration_refuses_evidence_loss[pending-True]`
- `test_stripe_migration_constraints_and_roundtrip`
- `test_sync_migration_roundtrip`

The old local full runner's outcome is not a passing latest-source result; clean committed-source CI remains the mandatory deployment gate.

## Submission results and CI correction

- Feature commit: `46e8bfb295bcccc85782b5804e7dc78dae741d49` (92 owned files). The original worktree's unrelated content was not staged.
- Remote `develop` had advanced to `5954f5f` with published OCR logging and TEST telemetry fixes. A detached release worktree under `temp/stripe-recurring-subscriptions/release-worktree` merged those changes without touching the original uncommitted content. Integrated commit `a1ec1a9262efe05e51a1d6d9b6332f93cd2c1cc0` was pushed normally.
- CI run `51543648606` stopped the backend at `ruff check .`: 11 E501 line-length violations in migration `0035`. The earlier local check covered `app tests`, not the migration directory; it was not equivalent to CI. Deployment was gated off. Contract and scripts jobs passed at the observed checkpoint.
- The migration was formatted with Ruff only; no SQL or behavior changed. Exact CI-scope `ruff check .` and `ruff format --check .` passed (499 files). Clean integrated-source unit suite: **1,277 passed in 29.50s**; migration/recurring-schema integration regression: **16 passed in 22.46s** on the separate disposable review database.
- A new correction commit and clean full CI are required before automatic TEST deployment. No gate is bypassed or manual deployment substituted.

## Tests and builds

| Verification | Result |
|---|---|
| Persistence/migration + billing schema | 12 passed |
| Initial recurring Price/Gateway/portal checks | 17 passed |
| Durable Checkout recovery/unknown attempt/concurrent create | 4 passed |
| Initial invoice period/proof/idempotency | 19 passed |
| Initial portal/query/invoice/expiry/billing regression | 88 passed |
| Revised payment regression | 103 passed |
| Final invoice/legacy webhook/customer-order regression | 66 passed |
| Final cancellation/portal/query/migration permissions regression | 20 passed |
| Final cancellation binding regression | 6 passed |
| Complete backend unit suite | 1,297 passed |
| Gateway including full invoice lines/payments/items enumeration | 15 passed |
| Complete PC suite | 391 passed, 29 files |
| Complete Mini suite | 490 passed, 40 files |
| Complete admin suite | 270 passed, 32 files |
| API client suite | 5 passed |
| Three client production builds / TypeScript | Passed, output isolated under `temp/` |
| API client lint / TypeScript | Passed |
| Backend Ruff check and format check | Passed, 464 files formatted |
| Client lint | No errors; existing unrelated hook warnings: PC 2, Mini 1, admin 0 |
| `git diff --check` | Passed; existing monitoring CRLF notices only |
| `openspec validate stripe-recurring-subscriptions --strict --no-interactive` | Valid; predecessor archive INFO retained |

Reproducible commands (repository root unless noted):

```sh
# Cached package runner; these full suites ran independently.
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/web-pc test
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/line-mini test
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/web-admin test
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/api-client test
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/web-pc build --outDir ../../temp/stripe-recurring-subscriptions/pc-build
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/line-mini build --outDir ../../temp/stripe-recurring-subscriptions/mini-build
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/web-admin build --outDir ../../temp/stripe-recurring-subscriptions/admin-build
npm exec --offline --package=pnpm@12.11.2 -- pnpm --filter @saiflow/web-pc --filter @saiflow/line-mini --filter @saiflow/web-admin lint
npm exec --offline --package=pnpm@12.11.2 -- openspec validate stripe-recurring-subscriptions --strict --no-interactive
git diff --check
bash temp/stripe-recurring-subscriptions/run-tests.sh tests --durations=10
# Within services/api; unit tests do not use the integration cluster.
NO_PROXY=localhost,127.0.0.1 ./.venv/Scripts/python.exe -m pytest -q --tb=short -p no:cacheprovider tests/unit
./.venv/Scripts/python.exe -m ruff check app tests
./.venv/Scripts/python.exe -m ruff format --check app tests
```

Final targeted logs: `review-green.log` (66), `cancel-portal-green.log` (20), `cancel-binding-green.log` (6), `gateway-final.log` (15), `backend-unit-final.log` (1,297). Client full-suite logs: `pc-full.log`, `mini-full.log`, `admin-full.log`. All are under `temp/stripe-recurring-subscriptions/`. Builds include TypeScript and retain Vite chunk-size notices; these are not build failures.

The original complete API run found `test_processing_schema_and_runtime_permissions`: it still expected Alembic head `0034`. The new migration makes the head `0035`; the assertion was corrected, and its regression passed with unchanged processing-table permissions. That original run was stopped because it had loaded pre-review code; it was not a passing full-suite result. The fresh attempt in `backend-full-final.log` was also stopped after native inspection found the older Python process still resetting the same database. Only the four verified owned Python PID/parent/creation-time/command pairs were terminated; no unrelated process was stopped. These invalidated runs remain as evidence, not passing results. The first post-cleanup main-database admin-audit run reported `test_audit_paging_newest_first` (1 failed, 10 passed): an `ops` admin remained from an interrupted fixture. The normal test teardown clears data only after each test, not before the first one. After that normal cleanup, a clean serial rerun passed all 11 in 12.33s; no application change or manual database reset was performed. The sole replacement complete run wrote `backend-full-serial.log` and finished with 2,697 passed/7 failed as recorded above. The seven corrected tests all passed in the final focused regression; latest committed-source full CI must pass before TEST deployment.

## Requirement coverage

| Requirement / acceptance group | Evidence |
|---|---|
| FR-SYS-173/174/175/176; AC for recurring interval, catalog, quantity, durable creation and eligibility | Price/Gateway tests; recurring Checkout and revised payment regression; generated client contract |
| FR-SYS-177/178/201; AC for event validation, invoice proof, exact service period, idempotency and late failure | Invoice-period/invoice integration tests; final 66-test webhook/customer/invoice regression; no rights from subscription-created |
| FR-SYS-194/195; AC for original attempt recovery, legacy non-resume and safe cancellation | Customer order regression; cancellation tests including partial close audit and final Customer binding; PC/Mini legacy cancellation RED → GREEN |
| FR-SYS-182/202/203/204/206; AC for portal config, authentication/CSRF, tenant isolation, blocking and explicit synchronization | Portal/query integration regression and isolation tests; Gateway paging coverage; browser GET-only load versus explicit POST |
| FR-SYS-012/030/205/207; AC for old coverage, no append/grace, price snapshots and paid-through/next charge | Billing/expiry/invoice regression; PC/Mini paid E versus longer L display and duplicate-purchase blocking |
| FR-SYS-183/208, FR-SYS-053/209; PC/Mini monthly/yearly confirmation, portal return and session changes | Complete PC/Mini suites; recurring-payment component tests; real local App/Shell functional acceptance |
| FR-SYS-186/210; config, admin recheck, invoice amount/period and protected local expiry | Complete admin suite; recurring admin tests and local App browser acceptance |

The complete API suite and real-Stripe/real-device acceptance remain outside the passing claims until their actual results are available.

## Final review fixes and RED → GREEN evidence

- Legacy one-time orders with `can_resume=false`, `can_cancel=true` had no cancellation button. PC and Mini tests failed on the missing button; cancellation is now independent of resume eligibility. Complete client suites passed afterward.
- Recurring refund/dispute events only searched old PaymentOrder PaymentIntents. Two tests failed because the paid invoice lacked manual attention. The handler now finds invoice PaymentIntents with mode isolation and tenant-first locking, preserves paid rights, and records invoice/relationship attention. Repeated paid events retain the evidence.
- `customer.subscription.created` was ignored. A test failed on missing external binding; the handler now synchronizes the relationship without granting rights.
- Portal readiness network outages incorrectly became HTTP 409. A test reproduced 409 instead of 503; outages now return `payments_unavailable`/503, while GET history remains readable.
- A partially closed Checkout retained its closed ID but lacked failure audit. A test failed on the missing audit; failure now preserves committed close evidence and records `payment_order.cancel_failed` without reporting cancellation success.
- The final cancellation re-read did not check Customer binding. A test reproduced success for a changed Customer; final identity/mode/reference/subscription checks now reject the unsafe result and keep the relationship blocking.
- Mini sibling component keys collided. Unique recurring-section keys removed repeated rendering; the full Mini suite passed.

## Browser functional acceptance

Real PC/admin App and Mini Shell components were served by isolated local development servers with normal main-world fixture scripts loaded before the components. API responses and portal destinations were entirely local mocks. Standard occupied PC/Mini ports were left untouched; owned servers used 5274/5273, admin 5175.

- PC and Mini: cancellation wording, paid-through `2027-01-01`, longer old coverage `2027-07-01`, no next charge, and disabled duplicate purchase were verified from the rendered DOM. Passive load produced GETs only.
- PC: explicit sync failure/retry, local portal creation and return-marker POST sync were exercised; return did not assert successful cancellation. Order history showed renewal invoice #92/$21.00/open without duplicating initial invoice #91. Portal-unavailable configuration displayed the not-ready message and disabled Manage. With no subscription, Monthly default and Yearly selection showed immediate start/old-rights/no-grace confirmation; one failed Checkout POST displayed a retryable error without an offline-application fallback.
- Mini: mocked LIFF `openWindow` received the portal URL with `external:true`; explicit sync produced a POST. With no existing subscription, yearly selection displayed immediate recurring/old-coverage/no-grace confirmation; unavailable purchase produced a readable error rather than success.
- Admin: recurring status, initial order, external IDs, scheduled cancellation, actual paid/open invoice amounts and service periods were verified. Passive load was read-only; clicking Recheck produced one explicit POST.
- PC and Mini console error checks were empty after fixture bootstrap corrections. Fixtures initially failed on CJS default-export and duplicate unversioned Router modules; only temporary harness code was corrected.
- **未验证 / not verified:** screenshot capture and 320/390px visual/layout acceptance were unavailable because the in-app Browser exposed no visible positive viewport. No screenshot was created. All language variants, every tenant/logout late-response scenario, legacy cancellation and unpriced application were not individually replayed in this browser pass; the automated client suites cover their tested cases, not a substitute visual/device acceptance. Real-device LINE behavior and real Stripe portal/payment acceptance were not performed.

## Rulings and limitations

1. Work remained in the approved develop checkout; unrelated concurrent work was preserved. Cost: owned diffs require careful selection before any future commit.
2. Temporary artifacts stayed under root `temp/`, rather than skill-default `.superpowers/sdd`. Cost: verified local ledger replaces native task-helper completion records.
3. Unrelated autogenerate schema/index/FK/drop noise was removed from the focused migration. Cost: unrelated metadata drift remains outside this change.
4. Shared-database integration runs were serialized; final-review tests used a separate database. Cost: verification takes longer but avoids fixture-reset interference.
5. Binding/amount/duplicate anomalies remain conservative manual-review cases; later reads do not silently clear them. Cost: corrected anomalies can require explicit human recovery.
6. The requested independent `general-purpose` reviewer was disabled by workspace tool configuration. No alternate tool identity/channel was attempted; self-review is weaker than an independent reviewer.
7. Wrapper cancellation was not treated as proof that the Windows Python process tree ended. Native PID/parent/creation-time/command checks identified and terminated only this session's orphaned test processes before another run. Cost: invalidated disposable test runs restart; unrelated user processes remain untouched.

OpenSpec validation reports predecessor dependencies: the main payments spec and FR-SYS-183/186 headers are not yet present. No predecessor archive or spec synchronization was performed to remove those INFO messages.

Before the authorized TEST release: review and commit only the owned diff; require clean committed-source full CI to pass and let its existing automatic TEST deployment run. Record the exact commit/run and health results afterward. Real Stripe acceptance remains pending: validate the active DEFAULT portal (period-end cancellation/proration none, invoice history and payment-method update enabled, subscription updates disabled) and webhook configuration under separate authorization. No production or real Stripe changes are authorized.

## TEST order #13 Checkout SDK regression — local only

On 2026-12-24, authorized read-only TEST logs showed that continuing order #13 received HTTP 200 from Stripe, then failed with HTTP 500 because `find_checkout_sessions` called dictionary `.get()` on a real SDK `stripe.checkout.Session`. The local correction converts the Session with `to_dict()` before filtering, preserving Customer/reference matching and automatic pagination. Scope: FR-SYS-194 / AC-FR-SYS-194-01 and FR-SYS-176 / AC-FR-SYS-176-09.

- Regression `test_checkout_search_filters_real_sdk_sessions` uses real SDK Session objects, with exact, different and absent references. Both parameter cases first failed with the same AttributeError as TEST; after the one-line correction, all 17 gateway tests passed.
- Complete backend unit suite: **1,279 passed in 35.58s**. CI-equivalent `ruff check .`, `ruff format --check .` (499 files) and `git diff --check` passed.
- Complete backend suite: **2,686 passed in 3,166.16s (52m 46s), exit 0**, serially against the existing disposable loopback database `saiflow_test_recurring`. Output: `temp/stripe-recurring-subscriptions/session-sdk-fix-backend-full.log`. The original process and a PID/creation-time-pinned monitor independently reported exit 0; the earlier 40-minute monitor timeout was not a test failure and no duplicate full suite was started.
- A separate author self-review confirmed the one-line correction preserves the original Customer query, exact reference filtering, pagination and dictionary return contract; it does not create, replace or close a Checkout. Independent review remains unavailable as noted above.
- At submission, no server configuration, TEST order, payment, subscription, refund or cancellation has been changed. The existing CI must pass before TEST deployment; release outcome will be recorded after it is verified.
- The user subsequently authorized committing and deploying this correction to TEST only after the complete test suite passes. Submission is limited to this correction and its tests/evidence, based on current `develop`, using the existing full CI and automatic TEST deployment gate. Production, real Stripe payments/refunds/cancellations and manual bypass of failing CI remain outside this authorization.

### Verified TEST release result

- Only the gateway correction, real-SDK regression and preceding verification evidence were committed as `a1bc90ae11a8ff87874d6f9a17cfb42a8b0e95ae` and pushed normally to `develop`; that was the remote head at verification time. Unrelated original-workspace changes were untouched.
- CI run [51615413872](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/51615413872) completed successfully: backend, frontend, contract, scripts, stack and TEST deploy gate all passed. Committed-source backend suite: **2,686 passed in 864.63s (14m 24s)**.
- Automatic TEST deployment job `159546353866` completed successfully. Business and sync backups `saiflow-20261224T155110Z.dump` (416,297 bytes) and `saiflow_sync-20261224T155110Z.dump` (14,877 bytes) were written and uploaded to the TEST backup bucket before migration/restart. No new migration was introduced by this correction. The CI stack backup/restore drill also passed.
- Deployment smoke checks returned page HTTP 200 and healthy database responses with version `a1bc90ae11a8ff87874d6f9a17cfb42a8b0e95ae` for `dev-saiflow-app.aibaba.asia`, `dev-saiflow-admin.aibaba.asia` and `dev-saiflow-line.aibaba.asia`. Independent post-release GET health checks confirmed the same version and database `ok` on all three sites. The outside database-port check passed.
- Interrupted `gh run watch` processes reported GitHub API TCP timeouts, not CI/deployment failures. Actual run/job status was queried before resuming observation; no second deployment, CI rerun, bypass or server hot patch was triggered.
- At this deployment-verification stage, TEST order #13 and Stripe payment/subscription/refund/cancellation data had not been modified by the agent. Real Checkout payment and automatic webhook activation remained user acceptance items; healthy deployment alone did not prove payment acceptance. The separately authorized later TEST reset is recorded below. Production remained unchanged.

### User acceptance and release authorization — 2026-12-25

- Read-only diagnosis of a paid Checkout whose local order remained pending found the Stripe test webhook endpoint pointing at the production domain instead of the TEST domain. Passive payment-result polling reads local state; Continue payment explicitly queries Stripe and reconciles. The agent did not alter webhook configuration or replay events.
- Under the user's separate explicit full-reset authorization, only TEST orders #13/#14 and their two test-mode Stripe subscriptions were reset after backing up the exact affected rows and verifying foreign-key dependencies. Both external subscriptions were canceled without final invoicing, proration or refunds before local deletion. A rollback dry-run preceded the guarded committed deletion.
- Deleted local rows: payment orders #13/#14, recurring relationships #1/#2, invoice records #1/#4 and newly granted entitlements #64/#65. Independent verification confirmed their absence and preserved historical entitlements, free quotas, reservation aggregates, applications, other orders and existing audit/event history. Reset audits #559/#560 were appended; the full audit chain remained valid. Stripe invoice/charge history, customer bindings, production and server configuration were preserved.
- The user subsequently reported functionality verification passed and explicitly requested committing/pushing the relevant work, tagging the latest `develop` as `release-20261225-01` and publishing that GitHub Release. This is user-reported acceptance, not an additional agent-operated payment or exhaustive real-device acceptance claim.
- This evidence-only submission includes no application, migration, configuration or unrelated original-workspace changes. Push to `develop` runs full CI and automatically deploys TEST after its gates pass; tag/release publication does not trigger production deployment. The release will reference the exact new `develop` commit only after its CI result is verified.
