"""Tests for layered categorization, SQLite deduplication, rules, and monthly budgets."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from expense_tracker.config import AppConfig
from expense_tracker.db import Database
from expense_tracker.services.categorizer import Categorizer
from expense_tracker.services.pipeline import ingest_raw_text
from expense_tracker.services.sms_parser import parse_alert


@pytest.mark.asyncio
async def test_custom_rule_priority_and_regex_override(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    cfg = AppConfig(database_path=db_path, llm_provider="rules")

    async with Database(db_path) as db:
        await db.upsert_rule("SWIGGY", "Office Meals", match_type="substring", priority=50)
        await db.upsert_rule(r"^LOCAL\s+CAFE", "Coffee", match_type="regex", priority=10)

        rules = await db.list_rules()
        cat = Categorizer(cfg)

        # Custom substring rule overrides built-in Food & Dining
        assert (
            await cat.categorize(
                merchant="SWIGGY",
                raw_message="INR 450 spent at SWIGGY",
                tx_type="debit",
                rules=rules,
            )
            == "Office Meals"
        )
        # Regex rule matches
        assert (
            await cat.categorize(
                merchant="LOCAL CAFE",
                raw_message="INR 180 spent at LOCAL CAFE",
                tx_type="debit",
                rules=rules,
            )
            == "Coffee"
        )
        # Built-in dictionary handles standard merchants
        assert (
            await cat.categorize(
                merchant="WHOLE FOODS",
                raw_message="Charged $42.80 at WHOLE FOODS",
                tx_type="debit",
                rules=rules,
            )
            == "Groceries"
        )
        # Unknown merchant stays Uncategorized when llm_provider=rules
        assert (
            await cat.categorize(
                merchant="ACME MYSTERY CO",
                raw_message="INR 99.00 spent at ACME MYSTERY CO",
                tx_type="debit",
                rules=rules,
            )
            == "Uncategorized"
        )


@pytest.mark.asyncio
async def test_database_dedup_and_monthly_budgets(tmp_path: Path) -> None:
    db_path = tmp_path / "expenses.db"
    cfg = AppConfig(database_path=db_path, llm_provider="rules")

    sample_batch = "\n".join(
        [
            "Credited INR 85,000.00 Salary on 01-Dec-2026",
            "INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026",
            "INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026",
            "Rs 320.00 paid to ZOMATO via PhonePe UPI Ref No 432198 on 06-Dec-2026",
            "Refund of INR 200.00 from SWIGGY credited to HDFC Card xx4821 on 07-Dec-2026",
            "INR 2,000.00 spent on SBI Card **8812 at BIGBASKET on 08-Dec-2026",
        ]
    )

    async with Database(db_path) as db:
        await db.set_budget("2026-12", "Food & Dining", 150000)  # INR 1,500.00
        await db.set_budget("2026-12", "Groceries", 500000)  # INR 5,000.00

        ingest_res = await ingest_raw_text(
            db=db,
            config=cfg,
            raw_text=sample_batch,
            reference_date=date(2026, 12, 5),
        )
        assert ingest_res.total == 6
        assert ingest_res.inserted == 5
        assert ingest_res.duplicates == 1
        assert ingest_res.failed == 0

        summary = await db.get_monthly_summary("2026-12")
        assert summary.total_debit_cents == 124950 + 32000 + 200000
        assert summary.total_credit_cents == 8500000
        assert summary.total_refund_cents == 20000
        assert summary.net_spend_cents == (124950 + 32000 + 200000) - 20000
        assert summary.category_totals["Food & Dining"] == 156950
        assert summary.category_totals["Groceries"] == 200000

        budget_by_cat = {b.category: b for b in summary.budgets}
        food_budget = budget_by_cat["Food & Dining"]
        assert food_budget.spent_cents == 156950
        assert food_budget.remaining_cents == -6950
        assert food_budget.utilization_pct > 100.0

        groceries_budget = budget_by_cat["Groceries"]
        assert groceries_budget.spent_cents == 200000
        assert groceries_budget.utilization_pct == 40.0

        # Direct duplicate insert via Database.insert_transaction returns (False, existing)
        dup_alert = parse_alert("INR 2,000.00 spent on SBI Card **8812 at BIGBASKET on 08-Dec-2026")
        inserted, existing = await db.insert_transaction(dup_alert, category="Groceries")
        assert inserted is False
        assert existing.merchant == "BIGBASKET"
