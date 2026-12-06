"""Tests for dark-mode headless Matplotlib PNG chart generation."""

from __future__ import annotations

from pathlib import Path

from expense_tracker.models import BudgetStatus
from expense_tracker.services.charts import (
    render_budget_vs_actual,
    render_category_donut,
    render_daily_spend_bar,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_charts_produce_valid_png_for_populated_month(tmp_path: Path) -> None:
    totals = {"Food & Dining": 156950, "Groceries": 240000, "Subscriptions": 64900}
    daily = [
        ("2026-12-01", 64900),
        ("2026-12-05", 124950),
        ("2026-12-06", 32000),
        ("2026-12-08", 240000),
    ]
    budgets = [
        BudgetStatus(
            month_key="2026-12", category="Food & Dining", limit_cents=150000, spent_cents=156950
        ),
        BudgetStatus(
            month_key="2026-12", category="Groceries", limit_cents=500000, spent_cents=240000
        ),
        BudgetStatus(
            month_key="2026-12", category="Subscriptions", limit_cents=80000, spent_cents=64900
        ),
    ]

    donut_path = tmp_path / "donut.png"
    daily_path = tmp_path / "daily.png"
    budget_path = tmp_path / "budgets.png"

    donut_bytes = render_category_donut(totals, "2026-12", "INR", out_path=donut_path)
    daily_bytes = render_daily_spend_bar(daily, "2026-12", "INR", out_path=daily_path)
    budget_bytes = render_budget_vs_actual(budgets, "2026-12", "INR", out_path=budget_path)

    for payload, file_path in (
        (donut_bytes, donut_path),
        (daily_bytes, daily_path),
        (budget_bytes, budget_path),
    ):
        assert payload.startswith(PNG_MAGIC)
        assert len(payload) > 5_000
        assert file_path.is_file()
        assert file_path.read_bytes() == payload


def test_charts_produce_valid_png_for_empty_month() -> None:
    donut_bytes = render_category_donut({}, "2026-11", "INR")
    daily_bytes = render_daily_spend_bar([], "2026-11", "INR")
    budget_bytes = render_budget_vs_actual([], "2026-11", "INR")

    for payload in (donut_bytes, daily_bytes, budget_bytes):
        assert payload.startswith(PNG_MAGIC)
        assert len(payload) > 2_000
