"""Typed domain models used across parser, database, charts, CLI, and web API."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

TxType = Literal["debit", "credit", "refund"]
MatchType = Literal["substring", "regex"]


@dataclass(frozen=True, slots=True)
class ParsedAlert:
    """Structured transaction data extracted from a single SMS or bank alert."""

    alert_hash: str
    tx_type: TxType
    amount_cents: int
    currency: str
    merchant: str
    account_last4: str | None
    reference_id: str | None
    occurred_at: str
    month_key: str
    raw_message: str

    @property
    def amount(self) -> Decimal:
        """Exact decimal amount derived from `amount_cents`."""
        return Decimal(self.amount_cents) / Decimal(100)


@dataclass(frozen=True, slots=True)
class TransactionRecord:
    """Persisted transaction row from SQLite."""

    id: int
    alert_hash: str
    tx_type: TxType
    amount_cents: int
    currency: str
    merchant: str
    category: str
    account_last4: str | None
    reference_id: str | None
    occurred_at: str
    month_key: str
    raw_message: str
    created_at: str

    @property
    def amount(self) -> Decimal:
        """Exact decimal amount derived from `amount_cents`."""
        return Decimal(self.amount_cents) / Decimal(100)


@dataclass(frozen=True, slots=True)
class MerchantRule:
    """Custom merchant categorization rule stored in SQLite."""

    pattern: str
    category: str
    match_type: MatchType
    priority: int


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    """Budget utilization metrics for a category in a specific month."""

    month_key: str
    category: str
    limit_cents: int
    spent_cents: int

    @property
    def remaining_cents(self) -> int:
        return self.limit_cents - self.spent_cents

    @property
    def utilization_pct(self) -> float:
        if self.limit_cents <= 0:
            return 0.0
        return round((self.spent_cents / self.limit_cents) * 100.0, 2)


@dataclass(frozen=True, slots=True)
class MonthlySummary:
    """Aggregated analytics for a `YYYY-MM` period."""

    month_key: str
    currency: str
    total_debit_cents: int
    total_credit_cents: int
    total_refund_cents: int
    net_spend_cents: int
    transaction_count: int
    category_totals: dict[str, int]
    daily_spend: list[tuple[str, int]]
    budgets: list[BudgetStatus]
    transactions: list[TransactionRecord]


@dataclass(frozen=True, slots=True)
class IngestItemResult:
    """Outcome for a single alert line during ingestion."""

    raw_message: str
    status: Literal["inserted", "duplicate", "failed"]
    transaction: TransactionRecord | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class IngestSummary:
    """Batch ingestion counters and item-level details."""

    total: int
    inserted: int
    duplicates: int
    failed: int
    items: list[IngestItemResult]
