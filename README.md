# SMS Expense Tracker

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![SQLite WAL](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57.svg)](https://www.sqlite.org/wal.html)

A local-first **SMS, Bank, Card & UPI Alert Expense Tracker** built with Python, async SQLite (`WAL`), layered categorization (custom rules + built-in merchant dictionary + optional Ollama/Gemini/OpenAI fallback), dark-mode Matplotlib analytics charts, a Rich/Typer CLI, and a FastAPI web dashboard.

## Architecture

```mermaid
flowchart LR
    A["SMS / Bank / UPI Alerts"] --> B["SMS Parser (Decimal + SHA-256)"]
    B --> C["Layered Categorizer (Rules -> Dict -> LLM)"]
    C --> D[("SQLite WAL DB (Dedup + Budgets)")]
    D --> E["Monthly Charts (Donut / Daily / Budgets PNG)"]
    D --> F["Typer CLI & FastAPI Dashboard"]
```

## Key Features

- **Multi-Bank & Multi-Currency SMS Parser**: Extracts `tx_type` (`debit`, `credit`, `refund`), exact `Decimal` amounts stored as integer `amount_cents`, currency (`INR`, `USD`, `EUR`, `GBP`), merchant/VPA, account last 4 digits, reference/UTR IDs, ISO dates, and SHA-256 `alert_hash` for idempotent duplicate prevention.
- **Layered Categorizer**:
  1. Custom SQLite `merchant_rules` (`substring` or `regex`, priority-ordered)
  2. Built-in merchant & keyword dictionary (`Food & Dining`, `Groceries`, `Transport`, `Utilities`, `Shopping`, `Subscriptions`, `Healthcare`, `Entertainment`, `Transfers`, `Income`)
  3. Optional LLM fallback (`Ollama`, `Gemini`, or `OpenAI`) when `LLM_PROVIDER` is not `rules`
- **Async SQLite Storage (`WAL` mode)**: Serialized write locking, automatic versioned migrations (`migrations/001_initial.sql`), and monthly category budgets.
- **Dark-Mode Analytics Charts**: Headless `matplotlib` (`Agg`) PNG generators with zero figure/temp leaks:
  - Category breakdown donut chart
  - Daily spend bar chart with 7-day rolling average line
  - Horizontal budget vs. actual utilization bars
- **Typer + Rich CLI & FastAPI Web UI**: Manage ingestion, rules, budgets, CSV exports, and live charts from the terminal or browser.

## Supported Alert Examples

```text
INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026
Debited Rs.450.00 from A/c XX9012 to VPA amazon@apl Ref 6341 on 06-Dec-2026
Rs 320.00 paid to ZOMATO via PhonePe UPI Ref No 432198765432 on 02/12/2026
ICICI Bank Acct XX1234 debited for Rs 1,899.00 on 03-12-2026; BLINKIT credited. UPI:432100998877
Your Chase Visa ending 1122 was charged $42.80 at WHOLE FOODS on 2026-12-14
EUR 68.40 debited from Revolut account ending 4455 at CARREFOUR PARIS on 2026-12-16
Refund of INR 599.00 from FLIPKART credited to HDFC Card xx4821 on 11-Dec-2026
Credited INR 85,000.00 Salary to SBI A/c XX7890 on 01-Dec-2026 Ref NEFT20261201
```

## Quick Start

```bash
# Install dependencies (requires uv and Python 3.11+)
uv sync --python 3.12

# Copy environment configuration
cp .env.example .env

# Ingest the bundled realistic multi-bank sample alerts
uv run expense-tracker ingest samples/bank_alerts.txt

# Set monthly budgets and custom rules
uv run expense-tracker budget set "Food & Dining" 5000 --month 2026-12
uv run expense-tracker budget set "Groceries" 6000 --month 2026-12
uv run expense-tracker rule add "STARBUCKS" "Food & Dining" --priority 10

# View terminal report & generate PNG charts
uv run expense-tracker report --month 2026-12
uv run expense-tracker chart --month 2026-12

# Export CSV or launch the dark-mode FastAPI dashboard
uv run expense-tracker export-csv data/december_2026.csv --month 2026-12
uv run expense-tracker serve
```

You can also invoke the CLI via `python -m expense_tracker --help`.

## CLI Commands

| Command | Description |
| :--- | :--- |
| `expense-tracker ingest <file_or_text>` | Parse, categorize, and deduplicate alerts from a file or inline text |
| `expense-tracker report [--month YYYY-MM]` | Show Rich summary, category breakdown, and budget utilization |
| `expense-tracker chart [--month YYYY-MM] [--out-dir PATH]` | Render dark-mode `donut`, `daily`, and `budgets` PNG charts |
| `expense-tracker budget set <category> <amount> [--month YYYY-MM]` | Set or update a monthly category budget limit |
| `expense-tracker budget list [--month YYYY-MM]` | List configured budgets for a month |
| `expense-tracker rule add <pattern> <category> [--match-type substring\|regex] [--priority N]` | Add or update a custom categorization rule |
| `expense-tracker rule list` | List custom categorization rules |
| `expense-tracker export-csv <out> [--month YYYY-MM]` | Export transactions to CSV |
| `expense-tracker serve [--host HOST] [--port PORT]` | Start the FastAPI web dashboard & REST API |

## Web Dashboard & API

Launch with `uv run expense-tracker serve` (defaults to `http://127.0.0.1:8080`):

- `GET /` — Dark-mode Expense Analytics UI
- `POST /api/ingest` — Ingest JSON `{"text": "..."}` or `{"messages": [...]}`
- `GET /api/monthly/{month_key}` — Monthly KPIs, category totals, daily series, budgets, and transactions
- `GET /api/monthly/{month_key}/chart/{kind}.png` — `donut`, `daily`, or `budgets` PNG image
- `GET /api/export.csv?month=YYYY-MM` — Download transactions CSV
- `GET /health` — Health & database status

## Docker & Docker Compose

```bash
docker compose up --build
```

The container persists SQLite data and generated charts under `./data` and exposes the web UI on port `8080`.

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DATABASE_PATH` | `data/expenses.db` | SQLite database file path |
| `DEFAULT_CURRENCY` | `INR` | Fallback ISO currency code when omitted in alert |
| `CHARTS_DIR` | `data/charts` | Output directory for generated PNG charts |
| `LLM_PROVIDER` | `auto` | Categorizer fallback: `auto`, `ollama`, `gemini`, `openai`, or `rules` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama server base URL |
| `OLLAMA_MODEL` | `llama3.2` | Ollama model name |
| `GEMINI_API_KEY` | _(unset)_ | Optional Google Gemini API key |
| `GEMINI_MODEL` | `gemini-2.0-flash` | Gemini model name |
| `OPENAI_API_KEY` | _(unset)_ | Optional OpenAI-compatible API key |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI model name |
| `WEB_HOST` | `127.0.0.1` | FastAPI bind host |
| `WEB_PORT` | `8080` | FastAPI bind port |

## Testing & Code Quality

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest -v
```

## License

MIT License — see [LICENSE](LICENSE).
