# Contributing

Thank you for helping. Shoestring OEE is GPL-3.0-only (provisional); by
contributing you agree that your contribution is licensed the same way. Please
sign off your commits (`git commit -s`, Developer Certificate of Origin).

Participation is governed by the [Contributor Covenant](CODE_OF_CONDUCT.md).
Report security issues privately via [SECURITY.md](SECURITY.md), not public issues.
Manufacturing behaviour should stay aligned with
[docs/07 – Manufacturing requirements](docs/07-manufacturing-requirements.md).

## Ground rules

- No company names, real product data, internal URLs or credentials in code,
  fixtures, screenshots or issues. Example data must be clearly fictional.
- Never commit `.env`, backups, certificates or keys. Secrets come only from
  environment variables. CI scans every commit for secrets (see below).
- Do not copy code from repositories without a licence. If you adapt Digital
  Shoestring code, keep its notice, add an origin header, and record it in
  [NOTICE.md](NOTICE.md).
- Production events are append-only. Fix mistakes with correcting events, not
  by editing rows.
- Calculation engines (`backend/engines/`) must not import Django.

## Backend

Tests need a PostgreSQL server, because they exercise PostgreSQL-specific
behaviour (triggers, transaction ids, concurrency).

```sh
docker run -d --name oee-devdb -e POSTGRES_USER=shoestring_oee \
  -e POSTGRES_PASSWORD=devpass -e POSTGRES_DB=shoestring_oee \
  -p 127.0.0.1:5432:5432 postgres:17.9-bookworm

cd backend
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export DJANGO_SECRET_KEY=dev-only POSTGRES_HOST=127.0.0.1 POSTGRES_PASSWORD=devpass DJANGO_DEBUG=true
python manage.py migrate
ruff check . && pytest
python manage.py runserver
```

The development database user above is a superuser, which the test suite needs
(it creates throwaway roles to test database permissions). The deployed stack
never runs the application as a superuser; see
[docs/10](docs/10-phase-2-1-security.md#1-postgresql-least-privilege-access).
That role check runs only when the backend container starts gunicorn, so
`runserver` against this development database works unchanged.

## Frontend

```sh
cd frontend
npm ci
npm test
npm run dev    # http://localhost:5173, proxies /api to http://127.0.0.1:8000
```

## Whole stack

```sh
scripts/generate-env.sh
docker compose up -d --build --wait
scripts/smoke-test.sh --persistence
```

CI (`.github/workflows/ci.yml`) runs all of the above on every pull request,
plus a secret scan, backup/restore and HTTPS checks, an in-place upgrade from the
Phase 2 release, and an arm64 image build under QEMU. Third-party actions are
pinned to commit SHAs; keep it that way when updating them.

## Secret scanning and accidental exposure

CI runs [Gitleaks](https://github.com/gitleaks/gitleaks) over the full git
history and fails on any finding. Output is redacted. Run it yourself:

```sh
scripts/secret-scan.sh            # whole history
scripts/secret-scan.sh --staged   # what you are about to commit
scripts/secret-scan.sh --self-test
```

**False positives.** First try to change the content (use an obvious placeholder
or read the value from the environment). If a finding really is not a secret,
add its `Fingerprint` to `.gitleaksignore` with a comment saying why. Do not
widen `.gitleaks.toml` allowlists without a maintainer review. Never put real
credentials in tests; generate fake ones at runtime as `--self-test` does.

**If you committed a real secret:**

1. Revoke or rotate it immediately. Deleting it from git does not make it
   secret again: it may already be in forks, caches or CI logs.
2. If the commit is only on your unmerged branch, amend or rebase it out and
   force-push the branch. If it reached `main`, do not rewrite `main`; rotate the
   credential and remove it in a normal commit.
3. Tell the maintainers privately (see [SECURITY.md](SECURITY.md)), including
   what was exposed and when, but not the secret itself.
