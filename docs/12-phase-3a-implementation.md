# 12 – Phase 3a implementation report

Slice 6 checks the production-tracking application that slices 1–5 put on `main`. It does not add OEE, an ETA, target learning, sensors, scrap, rework, shifts, more than one person on a job, parallel jobs, or a way to change the plan after production has started.

The browser checks ran against the Compose stack through nginx: React pages, Django, and PostgreSQL. Nothing in that suite mocks the API. Playwright is pinned at 1.57.0 in `e2e/package.json` and is started from the Compose CI job, not from `npm test` in `frontend/`.

Local run, 2026-12-10, on this branch, against a separate Compose project (`shoestring-slice6`) on `127.0.0.1:18080`. The site's own Compose project was left running and was not used.

| Check | Result |
|---|---|
| Playwright, 19 tests, one worker, Google Chrome | 19 passed (1.3 min) |
| Backend pytest | 679 passed |
| `makemigrations --check --dry-run` | No changes |
| Frontend vitest | 37 passed |
| Frontend production build | Succeeded |
| Secret scan (gitleaks 8.30.1, history at the start of this slice) | No leaks |
| `scripts/smoke-test.sh --persistence` through nginx | All checks passed, including the job flow, the runtime role, and survival of an event across restart and container recreation |
| Backup, SHA-256, full scratch restore, then `scripts/restore.sh` and a plain smoke | Passed. Scratch restore reported 51 events, 74 jobs, 4 users, 2 guard triggers. `--keep 2` left 2 dumps |
| HTTPS overlay (throwaway certificate, HSTS, HTTP redirect, secure cookies) | All smoke checks passed |
| Upgrade from Phase 2 and Phase 2.1, and the arm64 image build | Not run on this machine. CI run [48438458561](https://github.com/Shamsham01/shoestring-oee/actions/runs/48438458561) on `885e181` passed both upgrade jobs and the ARM64 QEMU build |
| A physical Raspberry Pi, a physical barcode scanner, and a clock crossing midnight | Not tested |

The walkthrough video is `phase-3a-operator-walkthrough.webm` next to this work's media store. It is the recording of the passing walkthrough (supervisor chooses the workstation, operator signs in, scan selects, start, pause with a reason, resume, add 5, total so far 12, switch, switch back, short close, history). Screenshots from that run are in [docs/images/operator/](images/operator/).

## Defect fixed

History called a suspension "Recorded". The stored event type is `SESSION_SUSPENDED`, and the plain-language list only had a word for `JOB_SUSPENDED`, so it fell back to "Recorded". The list now says "Suspended". The event type in the database is unchanged. A unit test covers the sentence.

The other changes are the checks and the guides: the login limit can be set with `DJANGO_LOGIN_THROTTLE` (still `10/min` when unset), the Compose job runs Playwright with that limit raised, and the persistence marker in the smoke test is attached to `JOB-0001`, which is the job the script already described.

## Pilot checklist

PASS is used only where this slice ran the check. Pytest names are from the 679 that passed in this run.

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Single-unit job with no quantity has plan 1; quantity 3 is accepted; a batch with no quantity is rejected; jobs have a workstation; an operator cannot create a job | PASS | Browser, through nginx: `E2E-SINGLE-DEFAULT` returned 201 and plan 1; `E2E-BATCH-NONE` returned 400; an operator POST returned 403; the operator screen has no create-job control. The seed created single-unit `E2E-UNIT` with plan 3 and the browser `+1` test ran against that plan. Pytest: `test_supervisor_creates_a_single_unit_job_and_a_replay_returns_it`, `test_batch_job_without_a_quantity_is_rejected`, `test_operator_cannot_create_a_job`, `test_single_unit_defaults_to_one_and_accepts_other_quantities` |
| 2 | After the first production event the plan cannot be changed | PASS | Browser integrity: an UPDATE of `E2E-OVER`'s plan by the runtime role was rejected and the plan stayed 5. Pytest: `test_runtime_cannot_change_a_started_jobs_plan`, `test_admin_makes_the_plan_read_only_once_production_starts`, `test_loader_never_changes_a_started_jobs_plan` |
| 3 | Touch selects and starts; a typed number or scan plus Enter selects and does not start | PASS | Walkthrough started by pressing Start. Scan test typed the number and pressed Enter and saw no start request; an unknown code showed "Unknown job."; a second pair of scans still did not start the job |
| 4 | Starting B while A is current suspends A and starts B; history shows both | PASS | Walkthrough: `E2E-WALK-C` then `E2E-WALK-D` then back. The database order includes `SESSION_SUSPENDED` then `JOB_STARTED`. History reads "Suspended by" |
| 5 | Two starts at one workstation leave one current session; a job is not current at two workstations | PASS | Browser integrity: at most one current session. Pytest: `test_concurrent_starts_leave_one_current_session`, `test_concurrent_starts_through_the_api`, `test_one_job_cannot_be_current_at_two_workstations`. This was not two browsers clicking Start at the same moment |
| 6 | Only operator-selectable reasons; a pause without a reason stays unverified; a reason is set once; a classification in the request is rejected | PASS | Browser: the picker showed "Waiting for material" and not "Planned team briefing". The pause row has `classification_status` `UNVERIFIED`. Pytest: `test_every_pause_reason_stays_unverified_without_a_calendar`, `test_reason_for_unknown_pause_or_classification_is_rejected` |
| 7 | Add 5 then total 12 stores 12, with increments 5 and 7; a total that is not higher is rejected | PASS | Walkthrough database: additional entered 5 total 5, then cumulative entered 12 total 12, and the quantity increments sum to 12. The incremental test refused an empty value, zero, and a total that was not higher, then saved a higher total. Each browser quantity event checked method, entered value and total. Pytest covers receipt time on the event row |
| 8 | The same key does not create a second event; the same key with another body is 409 | PASS | Browser: a pause aborted before the server, then sent again after refresh, stored one pause and reused the key and body. A quantity the server saved while the browser was shown 503 stayed at 1 after retry of the same key and body. A double tap stored one start. Pytest: `test_supervisor_creates_a_single_unit_job_and_a_replay_returns_it` (replay 200, different body 409 `idempotency_conflict`) |
| 9 | Short close needs a reason; over-production needs confirmation; the plan stays; an empty completion is refused; a finished job accepts nothing more | PASS | Browser: `E2E-WALK-C` completed short at 12 of 20; `E2E-SHORT` at 2 of 10; `E2E-OVER` at 6 of 5 after confirmation; `E2E-ONLY` refused an empty completion and then completed from a final quantity; `E2E-DONE` shows that it cannot be changed and offers no Start or Record quantity |
| 10 | Sign-out, a restart, or midnight does not change the job | PASS for sign-out and restart. NOT TESTED for midnight | Browser: ending every session, signing in as the same person, and sending the waiting pause did not invent a second action. Restarting the API container left the quantity and the event count unchanged. The clock was not moved across midnight |
| 11 | Rebuilding projections reproduces the same state | PASS | Browser: `rebuild_projections` printed "No incompatible history", totals matched, and `E2E-WALK-C` stayed at 12 |
| 12 | The runtime role cannot UPDATE, DELETE or TRUNCATE events | PASS | Browser integrity (UPDATE rejected) and the smoke role checks (update, delete, truncate, and the maintenance flag all `42501`). Pytest: `tests/test_db_privileges.py` |
| 13 | Events record the signed-in user and `actor_method` `SESSION_LOGIN`; a request cannot set the user or the source | PASS | Walkthrough: every event on `E2E-WALK-C` has `actor_method` `SESSION_LOGIN` and user `e2e-op`. Pytest: `test_commands_require_a_key_and_reject_client_controlled_fields` rejects `recorded_by` and `source` |
| 14 | No OEE figure, ETA, learned target, or time split on the operator screen | PASS | The walkthrough's operator panel does not contain the word OEE. The session time is labelled as not a measure of productive time. The top bar still says "Shoestring OEE"; that is the product name, not a calculated figure |
| 15 | The flow runs through nginx in Compose, by touch and by keyboard-wedge scan, with a video; CI is green including upgrade and arm64 | PASS | 19 browser tests through nginx, video recorded. CI run [48438458561](https://github.com/Shamsham01/shoestring-oee/actions/runs/48438458561) on `885e181` was 7/7, including the Compose job (browser walkthrough), both upgrade jobs, and the ARM64 QEMU build |

## Also checked, and not claimed

| Item | Result |
|---|---|
| Keyboard-wedge behaviour (type the number, press Enter), including a fast second scan | PASS in the browser. A physical scanner was not attached |
| Search past 50 (`E2E-PAGE-001` … `E2E-PAGE-055`) and page 2 of the API | PASS |
| Workstation kept across refresh and the next sign-in; an operator cannot change it; clearing storage and a private window ask for a supervisor | PASS |
| How an administrator resets the workstation | Documented in [08 §2.5](08-admin-configuration-guide.md#25-raspberry-pi-5-on-the-site-network--implemented) and [13](13-operator-guide.md). It is the browser's saved choice (`shoestring.workstation`), changed with **Change workstation** or by clearing the site's saved data. There is no device table |
| A command that fails before the server sees it | PASS. It stays queued and is sent once, with the original key and body |
| A 429 and a different person | PASS for the screen rule. The browser was shown a 429 without the server storing the quantity; the other person's sign-in dropped the unsent action and said so. The server's own limit is pytest `test_command_throttle_is_per_user` |
| Raspberry Pi 5, 64-bit Pi OS Lite, Ethernet, Docker Engine and Compose, Postgres not published, nginx only, HTTPS kept | Written in [08 §2.5](08-admin-configuration-guide.md#25-raspberry-pi-5-on-the-site-network--implemented). Not run on a Pi. The arm64 CI job is emulation |
| Operator guide | [13-operator-guide.md](13-operator-guide.md), with the screenshots from the passing walkthrough |

## Not in this release

OEE, ETA, target learning, automatic downtime, scrap and rework recording, shifts, several people on one job, two jobs running at once, and changing the plan during production. Scan does not start a job.
