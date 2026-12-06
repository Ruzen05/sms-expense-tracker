"""Async SQLite persistence layer with WAL mode, migrations, and serialized writes."""

from __future__ import annotations

import asyncio
import csv
import io
import re
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import aiosqlite

from expense_tracker.models import (
    BudgetStatus,
    MatchType,
    MerchantRule,
    MonthlySummary,
    ParsedAlert,
    TransactionRecord,
)

_MIGRATION_PATTERN = re.compile(r"^(\d+)_(.+)\.sql$")


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _row_to_transaction(row: aiosqlite.Row) -> TransactionRecord:
    return TransactionRecord(
        id=int(row["id"]),
        alert_hash=str(row["alert_hash"]),
        tx_type=row["tx_type"],
        amount_cents=int(row["amount_cents"]),
        currency=str(row["currency"]),
        merchant=str(row["merchant"]),
        category=str(row["category"]),
        account_last4=row["account_last4"],
        reference_id=row["reference_id"],
        occurred_at=str(row["occurred_at"]),
        month_key=str(row["month_key"]),
        raw_message=str(row["raw_message"]),
        created_at=str(row["created_at"]),
    )


class Database:
    """Async SQLite repository with WAL mode and serialized write locking."""

    def __init__(self, db_path: Path | str, default_currency: str = "INR") -> None:
        self.db_path = Path(db_path)
        self.default_currency = default_currency
        self._conn: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()

    async def __aenter__(self) -> Database:
        await self.initialize()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not initialized. Call initialize() first.")
        return self._conn

    async def initialize(self) -> None:
        """Open the SQLite connection, configure pragmas, and apply pending migrations."""
        if self._conn is not None:
            return
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self.db_path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA foreign_keys=ON;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        self._conn = conn
        await self._apply_migrations()

    async def close(self) -> None:
        """Close the active SQLite connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def _load_migration_files(self) -> list[tuple[int, str, str]]:
        migrations: list[tuple[int, str, str]] = []
        package_dir = resources.files("expense_tracker").joinpath("migrations")
        for entry in package_dir.iterdir():
            match = _MIGRATION_PATTERN.match(entry.name)
            if match:
                version = int(match.group(1))
                sql_text = entry.read_text(encoding="utf-8")
                migrations.append((version, entry.name, sql_text))
        migrations.sort(key=lambda item: item[0])
        return migrations

    async def _apply_migrations(self) -> None:
        async with self._write_lock:
            conn = self.connection
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                """
            )
            await conn.commit()

            cursor = await conn.execute("SELECT version FROM schema_migrations")
            applied_versions = {int(row["version"]) for row in await cursor.fetchall()}

            for version, name, sql_text in self._load_migration_files():
                if version in applied_versions:
                    continue
                await conn.executescript(sql_text)
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO schema_migrations (version, name, applied_at)
                    VALUES (?, ?, ?)
                    """,
                    (version, name, _utc_now_iso()),
                )
                await conn.commit()

    async def insert_transaction(
        self, alert: ParsedAlert, category: str
    ) -> tuple[bool, TransactionRecord]:
        """Insert a parsed alert idempotently using `alert_hash` deduplication.

        Returns `(True, record)` when inserted, or `(False, existing_record)` on duplicate.
        """
        async with self._write_lock:
            conn = self.connection
            now_iso = _utc_now_iso()
            cursor = await conn.execute(
                """
                INSERT INTO transactions (
                    alert_hash, tx_type, amount_cents, currency, merchant,
                    category, account_last4, reference_id, occurred_at,
                    month_key, raw_message, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(alert_hash) DO NOTHING
                """,
                (
                    alert.alert_hash,
                    alert.tx_type,
                    alert.amount_cents,
                    alert.currency,
                    alert.merchant,
                    category,
                    alert.account_last4,
                    alert.reference_id,
                    alert.occurred_at,
                    alert.month_key,
                    alert.raw_message,
                    now_iso,
                ),
            )
            await conn.commit()
            inserted = cursor.rowcount > 0

            select_cur = await conn.execute(
                "SELECT * FROM transactions WHERE alert_hash = ?",
                (alert.alert_hash,),
            )
            row = await select_cur.fetchone()
            if row is None:
                raise RuntimeError("Transaction lookup failed immediately after insert.")
            return inserted, _row_to_transaction(row)

    async def list_transactions(
        self,
        month_key: str | None = None,
        category: str | None = None,
        limit: int = 500,
    ) -> list[TransactionRecord]:
        """Return transactions ordered newest-first, optionally filtered by month or category."""
        clauses: list[str] = []
        params: list[object] = []
        if month_key is not None:
            clauses.append("month_key = ?")
            params.append(month_key)
        if category is not None:
            clauses.append("category = ?")
            params.append(category)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        sql = f"""
            SELECT * FROM transactions
            {where_sql}
            ORDER BY occurred_at DESC, id DESC
            LIMIT ?
        """
        cursor = await self.connection.execute(sql, params)
        rows = await cursor.fetchall()
        return [_row_to_transaction(row) for row in rows]

    async def list_months(self) -> list[str]:
        """Return distinct `YYYY-MM` months present in transactions or budgets, newest first."""
        cursor = await self.connection.execute(
            """
            SELECT month_key FROM (
                SELECT DISTINCT month_key FROM transactions
                UNION
                SELECT DISTINCT month_key FROM monthly_budgets
            )
            ORDER BY month_key DESC
            """
        )
        rows = await cursor.fetchall()
        return [str(row["month_key"]) for row in rows]

    async def upsert_rule(
        self,
        pattern: str,
        category: str,
        match_type: MatchType = "substring",
        priority: int = 100,
    ) -> MerchantRule:
        """Create or update a merchant categorization rule."""
        cleaned_pattern = pattern.strip()
        cleaned_category = category.strip()
        if not cleaned_pattern:
            raise ValueError("Rule pattern cannot be empty.")
        if not cleaned_category:
            raise ValueError("Rule category cannot be empty.")
        if match_type not in ("substring", "regex"):
            raise ValueError("match_type must be 'substring' or 'regex'.")
        if match_type == "regex":
            re.compile(cleaned_pattern)

        async with self._write_lock:
            await self.connection.execute(
                """
                INSERT INTO merchant_rules (pattern, category, match_type, priority)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(pattern) DO UPDATE SET
                    category = excluded.category,
                    match_type = excluded.match_type,
                    priority = excluded.priority
                """,
                (cleaned_pattern, cleaned_category, match_type, priority),
            )
            await self.connection.commit()

        return MerchantRule(
            pattern=cleaned_pattern,
            category=cleaned_category,
            match_type=match_type,
            priority=priority,
        )

    async def list_rules(self) -> list[MerchantRule]:
        """List all merchant rules ordered by priority (ascending) then pattern."""
        cursor = await self.connection.execute(
            """
            SELECT pattern, category, match_type, priority
            FROM merchant_rules
            ORDER BY priority ASC, pattern ASC
            """
        )
        rows = await cursor.fetchall()
        return [
            MerchantRule(
                pattern=str(row["pattern"]),
                category=str(row["category"]),
                match_type=row["match_type"],
                priority=int(row["priority"]),
            )
            for row in rows
        ]

    async def delete_rule(self, pattern: str) -> bool:
        """Delete a rule by pattern, returning True if a row was removed."""
        async with self._write_lock:
            cursor = await self.connection.execute(
                "DELETE FROM merchant_rules WHERE pattern = ?",
                (pattern,),
            )
            await self.connection.commit()
            return cursor.rowcount > 0

    async def set_budget(self, month_key: str, category: str, limit_cents: int) -> None:
        """Create or update a monthly budget limit in cents."""
        if limit_cents <= 0:
            raise ValueError("Budget limit must be greater than zero.")
        cleaned_category = category.strip()
        if not cleaned_category:
            raise ValueError("Budget category cannot be empty.")

        async with self._write_lock:
            await self.connection.execute(
                """
                INSERT INTO monthly_budgets (month_key, category, limit_cents)
                VALUES (?, ?, ?)
                ON CONFLICT(month_key, category) DO UPDATE SET
                    limit_cents = excluded.limit_cents
                """,
                (month_key, cleaned_category, limit_cents),
            )
            await self.connection.commit()

    async def list_budgets(self, month_key: str) -> dict[str, int]:
        """Return `{category: limit_cents}` for `month_key`."""
        cursor = await self.connection.execute(
            """
            SELECT category, limit_cents
            FROM monthly_budgets
            WHERE month_key = ?
            ORDER BY category ASC
            """,
            (month_key,),
        )
        rows = await cursor.fetchall()
        return {str(row["category"]): int(row["limit_cents"]) for row in rows}

    async def get_monthly_summary(self, month_key: str) -> MonthlySummary:
        """Compute monthly totals, category breakdown, daily series, and budget utilization."""
        transactions = await self.list_transactions(month_key=month_key, limit=5000)

        total_debit = 0
        total_credit = 0
        total_refund = 0
        category_totals: dict[str, int] = {}
        daily_totals: dict[str, int] = {}
        currency_counts: dict[str, int] = {}

        for tx in transactions:
            currency_counts[tx.currency] = currency_counts.get(tx.currency, 0) + 1
            if tx.tx_type == "debit":
                total_debit += tx.amount_cents
                category_totals[tx.category] = category_totals.get(tx.category, 0) + tx.amount_cents
                day = tx.occurred_at[:10]
                daily_totals[day] = daily_totals.get(day, 0) + tx.amount_cents
            elif tx.tx_type == "credit":
                total_credit += tx.amount_cents
            elif tx.tx_type == "refund":
                total_refund += tx.amount_cents

        sorted_categories = dict(
            sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
        )
        daily_spend = sorted(daily_totals.items(), key=lambda item: item[0])

        budgets_map = await self.list_budgets(month_key)
        budget_rows = [
            BudgetStatus(
                month_key=month_key,
                category=cat,
                limit_cents=limit_cents,
                spent_cents=category_totals.get(cat, 0),
            )
            for cat, limit_cents in budgets_map.items()
        ]
        budget_rows.sort(key=lambda row: row.utilization_pct, reverse=True)

        primary_currency = (
            max(currency_counts.items(), key=lambda item: item[1])[0]
            if currency_counts
            else self.default_currency
        )

        return MonthlySummary(
            month_key=month_key,
            currency=primary_currency,
            total_debit_cents=total_debit,
            total_credit_cents=total_credit,
            total_refund_cents=total_refund,
            net_spend_cents=max(total_debit - total_refund, 0),
            transaction_count=len(transactions),
            category_totals=sorted_categories,
            daily_spend=daily_spend,
            budgets=budget_rows,
            transactions=transactions,
        )

    async def export_transactions_csv(self, month_key: str | None = None) -> str:
        """Render transactions (optionally filtered by month) as RFC 4180 CSV text."""
        transactions = await self.list_transactions(month_key=month_key, limit=10000)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "id",
                "occurred_at",
                "month_key",
                "tx_type",
                "amount",
                "amount_cents",
                "currency",
                "merchant",
                "category",
                "account_last4",
                "reference_id",
                "alert_hash",
                "raw_message",
            ]
        )
        for tx in transactions:
            writer.writerow(
                [
                    tx.id,
                    tx.occurred_at,
                    tx.month_key,
                    tx.tx_type,
                    f"{tx.amount:.2f}",
                    tx.amount_cents,
                    tx.currency,
                    tx.merchant,
                    tx.category,
                    tx.account_last4 or "",
                    tx.reference_id or "",
                    tx.alert_hash,
                    tx.raw_message,
                ]
            )
        return buffer.getvalue()
