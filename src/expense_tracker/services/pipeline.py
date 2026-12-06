"""Shared ingestion and chart-generation workflows used by CLI and Web API."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path

from expense_tracker.config import AppConfig
from expense_tracker.db import Database
from expense_tracker.models import IngestItemResult, IngestSummary, MonthlySummary
from expense_tracker.services.categorizer import Categorizer
from expense_tracker.services.charts import (
    render_budget_vs_actual,
    render_category_donut,
    render_daily_spend_bar,
)
from expense_tracker.services.sms_parser import AlertParseError, parse_alert, split_alert_lines


async def ingest_messages(
    db: Database,
    categorizer: Categorizer,
    messages: Sequence[str],
    default_currency: str,
    reference_date: date | None = None,
) -> IngestSummary:
    """Parse, categorize, and idempotently persist a sequence of raw alert lines."""
    rules = await db.list_rules()
    items: list[IngestItemResult] = []
    inserted_count = 0
    duplicate_count = 0
    failed_count = 0

    for raw in messages:
        try:
            parsed = parse_alert(
                raw,
                default_currency=default_currency,
                reference_date=reference_date,
            )
            category = await categorizer.categorize(
                merchant=parsed.merchant,
                raw_message=parsed.raw_message,
                tx_type=parsed.tx_type,
                rules=rules,
            )
            inserted, record = await db.insert_transaction(parsed, category=category)
            if inserted:
                inserted_count += 1
                items.append(
                    IngestItemResult(raw_message=raw, status="inserted", transaction=record)
                )
            else:
                duplicate_count += 1
                items.append(
                    IngestItemResult(raw_message=raw, status="duplicate", transaction=record)
                )
        except AlertParseError as exc:
            failed_count += 1
            items.append(IngestItemResult(raw_message=raw, status="failed", error=str(exc)))

    return IngestSummary(
        total=len(messages),
        inserted=inserted_count,
        duplicates=duplicate_count,
        failed=failed_count,
        items=items,
    )


async def ingest_raw_text(
    db: Database,
    config: AppConfig,
    raw_text: str,
    default_currency: str | None = None,
    reference_date: date | None = None,
) -> IngestSummary:
    """Split multi-line text and run `ingest_messages`."""
    messages = split_alert_lines(raw_text)
    categorizer = Categorizer(config)
    return await ingest_messages(
        db=db,
        categorizer=categorizer,
        messages=messages,
        default_currency=default_currency or config.default_currency,
        reference_date=reference_date,
    )


def render_chart_bytes(summary: MonthlySummary, kind: str, out_path: Path | None = None) -> bytes:
    """Render one of (`donut`, `daily`, `budgets`) charts for a `MonthlySummary`."""
    normalized = kind.strip().lower()
    if normalized == "donut":
        return render_category_donut(
            totals=summary.category_totals,
            month_key=summary.month_key,
            currency=summary.currency,
            out_path=out_path,
        )
    if normalized == "daily":
        return render_daily_spend_bar(
            daily_series=summary.daily_spend,
            month_key=summary.month_key,
            currency=summary.currency,
            out_path=out_path,
        )
    if normalized == "budgets":
        return render_budget_vs_actual(
            rows=summary.budgets,
            month_key=summary.month_key,
            currency=summary.currency,
            out_path=out_path,
        )
    raise ValueError(f"Unsupported chart kind '{kind}'. Expected: donut, daily, budgets.")
