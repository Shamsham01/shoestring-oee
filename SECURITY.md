# Security policy

Shoestring OEE is a community project for small manufacturers. Please report
security problems privately so they can be fixed before details are public.
Community conduct is covered in [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
Contribution rules are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Reporting a vulnerability

Use GitHub's private vulnerability reporting (**Security → Report a
vulnerability**) if it is enabled on this repository; otherwise contact the
repository owner privately through GitHub before disclosing anything. Include what you found, how to
reproduce it and which version or commit you tested. Please do not open a
public issue for security problems, and never include real credentials or
production data in a report.

## Accidentally exposed secrets

If a credential was committed or posted publicly, rotate it first, then follow
[CONTRIBUTING.md](CONTRIBUTING.md#secret-scanning-and-accidental-exposure). For a
running installation, change the value in `.env` and run `docker compose up -d`;
see [docs/10 §1.4](docs/10-phase-2-1-security.md#14-rotating-passwords).

## Deployment hardening

The security design, the database role model, HTTPS options, backup guidance and
known remaining risks are in
[docs/10-phase-2-1-security.md](docs/10-phase-2-1-security.md).
