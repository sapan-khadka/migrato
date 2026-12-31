# Contributing to Migrato

Thank you for your interest in contributing to **Migrato**.

## Engineering Standards

- **Correctness before automation:** Never bypass dry-run validation, empty-destination checks, one-time execution approval, or independent verification.
- **No arbitrary AI SQL:** AI planners must emit typed, allowlisted transformation plans only.
- **Synthetic data only:** Never commit real customer/institutional data, credentials, `.env` files, or private artifacts.

## Local Development Checks

```sh
uv sync
uv run ruff check backend examples tests scripts benchmarks
MIGRATO_RUN_INTEGRATION=0 uv run python -m pytest tests -q
uv run python -m benchmarks.compare_planning_v1
node --test benchmarks/tests/review_ui_v1.test.cjs

cd frontend
npm ci
npm run lint
npm run build
npm test
```

Open a pull request with a clear description, test output, and any scope limitations.
