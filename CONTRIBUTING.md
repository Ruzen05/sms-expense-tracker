# Contributing to SMS Expense Tracker

Thank you for contributing!

## Development Setup

1. Install [uv](https://docs.astral.sh/uv/) and Python 3.11+.
2. Clone the repository and install dependencies:

   ```bash
   uv sync --python 3.12
   ```

3. Run checks before opening a pull request:

   ```bash
   uv run ruff format .
   uv run ruff check .
   uv run ruff format --check .
   uv run pytest -v
   ```

## Guidelines

- Keep SMS parser patterns deterministic and backed by unit tests in `tests/test_sms_parser.py`.
- Store monetary amounts as exact integer cents (`amount_cents`) converted via `Decimal`, never floats.
- Ensure all Matplotlib figures are closed (`plt.close(fig)`) and rendered with the `Agg` backend.
- Add or update tests for every bug fix or new feature.
