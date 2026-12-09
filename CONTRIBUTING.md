# Contributing

Thank you for helping. Shoestring OEE is GPL-3.0-only (provisional); by
contributing you agree that your contribution is licensed the same way. Please
sign off your commits (`git commit -s`, Developer Certificate of Origin).

## Ground rules

- No company names, real product data, internal URLs or credentials in code,
  fixtures, screenshots or issues. Example data must be clearly fictional.
- Never commit `.env` or backups. Secrets come only from environment variables.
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

CI (`.github/workflows/ci.yml`) runs all of the above, plus an arm64 image build
under QEMU, on every pull request.
