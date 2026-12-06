# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-05

### Added
- Typed `AppConfig` loaded from `.env` and environment variables (`config.py`).
- Async SQLite repository (`db.py`) with `WAL` mode, `foreign_keys=ON`, serialized write lock, and `migrations/001_initial.sql`.
- Deterministic SMS, bank, UPI, and card alert parser (`services/sms_parser.py`) with `Decimal` cents conversion and SHA-256 deduplication.
- Layered expense categorizer (`services/categorizer.py`) combining SQLite rules, built-in merchant dictionaries, and optional Ollama/Gemini/OpenAI fallback.
- Headless dark-mode Matplotlib PNG chart generators (`services/charts.py`) for category donut, daily spend + 7-day rolling average, and budget utilization.
- Typer + Rich CLI (`cli.py`) and FastAPI dark-mode web dashboard (`web.py`).
- Sample multi-bank alerts (`samples/bank_alerts.txt`), Dockerfile, Docker Compose, GitHub Actions CI, and pytest suite.
