-- Initial schema for SMS Expense Tracker
-- Applied automatically by expense_tracker.db.Database.initialize()

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_hash TEXT NOT NULL UNIQUE,
    tx_type TEXT NOT NULL CHECK (tx_type IN ('debit', 'credit', 'refund')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    currency TEXT NOT NULL,
    merchant TEXT NOT NULL,
    category TEXT NOT NULL,
    account_last4 TEXT,
    reference_id TEXT,
    occurred_at TEXT NOT NULL,
    month_key TEXT NOT NULL,
    raw_message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_transactions_month_key
    ON transactions (month_key);

CREATE INDEX IF NOT EXISTS idx_transactions_category
    ON transactions (category);

CREATE INDEX IF NOT EXISTS idx_transactions_occurred_at
    ON transactions (occurred_at);

CREATE TABLE IF NOT EXISTS merchant_rules (
    pattern TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    match_type TEXT NOT NULL CHECK (match_type IN ('substring', 'regex')),
    priority INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS monthly_budgets (
    month_key TEXT NOT NULL,
    category TEXT NOT NULL,
    limit_cents INTEGER NOT NULL CHECK (limit_cents > 0),
    PRIMARY KEY (month_key, category)
);
