# Security Policy

## Security Model & Boundaries (`v0.1.0` MVP)

- **No AI database write access:** The AI planner operates on schema metadata and bounded aggregate profiles only; it never executes SQL or connects directly to databases.
- **Least-privilege database roles:** `scripts/configure_roles.py` provisions a read-only source role (`migrato_reader`) and a scoped destination writer role (`migrato_writer`).
- **Isolated empty-destination & one-time approval:** Physical PostgreSQL writes require a fresh preflight, an empty destination guard, and an explicit one-time approval bound to the exact plan and destination digests.
- **Credential handling:** Never commit `.env` or API keys. Offline planning replay, conventional planning, unit tests, and frontend tests run with zero `OPENAI_API_KEY` or database credentials.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories on `sapan-khadka/migrato` rather than opening a public issue with exploit details.
