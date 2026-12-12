## Summary

What does this change do, and why?

## Requirements

- [ ] Behaviour matches [docs/07 – Manufacturing requirements](docs/07-manufacturing-requirements.md) or documents a **planned** gap clearly.
- [ ] No real plant data, company branding, or secrets in code, tests, docs, or screenshots.
- [ ] Follows [CONTRIBUTING.md](CONTRIBUTING.md) (sign-off, engines stay Django-free, append-only events).

## Tests

- [ ] `ruff check .` (backend)
- [ ] `pytest` (backend, with PostgreSQL as in CONTRIBUTING)
- [ ] `npm test` and `npm run build` (frontend)
- [ ] Other (E2E, smoke): 

## Security

- [ ] No credentials in the diff. If a secret was ever committed, see [SECURITY.md](SECURITY.md).

## Docs

- [ ] User-facing behaviour changes are reflected in README or `docs/` where appropriate.