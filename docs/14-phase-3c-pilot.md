# Phase 3c pilot readiness

Checked on 2026-12-10 against an isolated Docker Compose stack, not the running site and not a Raspberry Pi. Playwright ran 28 browser tests through nginx. Frontend unit tests: 47 passed. The backend quality API was not changed in this pass.

Quality records cannot be edited or deleted. There is no correction workflow. Completing a job does not turn unclassified units into good units and does not resolve rework. A quality record does not increase processed quantity. OEE is not calculated. Target Learning is not part of this check. The Raspberry Pi row below is the result of this check. A later operator report is recorded in [15](15-remaining-development-roadmap.md) and does not change this table.

| Check | Result | What was actually run |
| --- | --- | --- |
| Production tracking | PASS | `e2e/tests/quantity.spec.js` and `e2e/tests/walkthrough.spec.js` on the isolated stack |
| Downtime | PASS | `e2e/tests/downtime.spec.js` |
| Scrap | PASS | Batch scrap with a reason and confirmation, single-unit scrap, a quantity above the waiting units refused on the screen, and a lost scrap response retried with the same key |
| Rework | PASS | Rework required, rework accepted, and rework scrap. Completing a short job left the remaining units unclassified |
| Raspberry Pi deployment | NOT TESTED | No physical Raspberry Pi was used |
| Barcode scanner | NOT TESTED | `e2e/tests/scan-search.spec.js` types a job number and presses Enter. A physical scanner was not plugged in |
| Data persistence | PASS | `e2e/tests/network.spec.js` restarts the API and the recorded quantity is still there. `e2e/tests/rules.spec.js` checks the event log stays append-only |
| Backup and restore | NOT RUN | `scripts/backup.sh` and `scripts/restore.sh` were not run in this session. The Compose CI job runs that round trip |

Supervisor quality totals use only `GET /api/v1/quality/summary/`. Filters exercised in the browser were the job number. The screen also offers workstation, product, operation, reason, from, and to, which are the filters that endpoint accepts. An operator sign-in receives 403 from that summary and cannot open the dashboard.
