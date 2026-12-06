"""Unit tests for SMS, bank, UPI, and card alert parsing."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from expense_tracker.services.sms_parser import (
    AlertParseError,
    compute_alert_hash,
    parse_alert,
    split_alert_lines,
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026",
            {
                "tx_type": "debit",
                "amount_cents": 124950,
                "currency": "INR",
                "merchant": "SWIGGY",
                "account_last4": "4821",
                "occurred_at": "2026-12-05",
                "month_key": "2026-12",
            },
        ),
        (
            "Debited Rs.450.00 from A/c XX9012 to VPA amazon@apl Ref 6341",
            {
                "tx_type": "debit",
                "amount_cents": 45000,
                "currency": "INR",
                "merchant": "amazon@apl",
                "account_last4": "9012",
                "reference_id": "6341",
            },
        ),
        (
            "Your Chase Visa ending 1122 was charged $42.80 at WHOLE FOODS",
            {
                "tx_type": "debit",
                "amount_cents": 4280,
                "currency": "USD",
                "merchant": "WHOLE FOODS",
                "account_last4": "1122",
            },
        ),
        (
            "Credited INR 85,000.00 Salary",
            {
                "tx_type": "credit",
                "amount_cents": 8500000,
                "currency": "INR",
                "merchant": "Salary",
            },
        ),
        (
            "Rs 320.00 paid to ZOMATO via PhonePe UPI Ref No 432198765432 on 02/12/2026",
            {
                "tx_type": "debit",
                "amount_cents": 32000,
                "currency": "INR",
                "merchant": "ZOMATO",
                "reference_id": "432198765432",
                "occurred_at": "2026-12-02",
            },
        ),
        (
            "ICICI Bank Acct XX1234 debited for Rs 1,899.00 on 03-12-2026; "
            "BLINKIT credited. UPI:432100998877.",
            {
                "tx_type": "debit",
                "amount_cents": 189900,
                "currency": "INR",
                "merchant": "BLINKIT",
                "account_last4": "1234",
                "reference_id": "432100998877",
                "occurred_at": "2026-12-03",
            },
        ),
        (
            "Sent Rs.680.00 from Kotak Bank AC X5678 to VPA uberindia@hdfcbank "
            "on 04-12-2026. UPI Ref 433912341234.",
            {
                "tx_type": "debit",
                "amount_cents": 68000,
                "currency": "INR",
                "merchant": "uberindia@hdfcbank",
                "account_last4": "5678",
                "reference_id": "433912341234",
                "occurred_at": "2026-12-04",
            },
        ),
        (
            "Paid ₹285.00 to STARBUCKS INDIA via Google Pay UPI Ref 433811223344 on 06-Dec-2026",
            {
                "tx_type": "debit",
                "amount_cents": 28500,
                "currency": "INR",
                "merchant": "STARBUCKS INDIA",
                "reference_id": "433811223344",
                "occurred_at": "2026-12-06",
            },
        ),
        (
            "Rs 1,499.00 debited from Axis Bank A/c XX3310 for AIRTEL FIBER BROADBAND "
            "on 07-Dec-2026 Ref 88120045",
            {
                "tx_type": "debit",
                "amount_cents": 149900,
                "currency": "INR",
                "merchant": "AIRTEL FIBER BROADBAND",
                "account_last4": "3310",
                "reference_id": "88120045",
                "occurred_at": "2026-12-07",
            },
        ),
        (
            "Refund of INR 599.00 from FLIPKART credited to HDFC Card xx4821 on 11-Dec-2026",
            {
                "tx_type": "refund",
                "amount_cents": 59900,
                "currency": "INR",
                "merchant": "FLIPKART",
                "account_last4": "4821",
                "occurred_at": "2026-12-11",
            },
        ),
        (
            "EUR 19.99 refunded by SPOTIFY to Revolut card ending 7744 on 2026-12-12",
            {
                "tx_type": "refund",
                "amount_cents": 1999,
                "currency": "EUR",
                "merchant": "SPOTIFY",
                "account_last4": "7744",
                "occurred_at": "2026-12-12",
            },
        ),
        (
            "Reversal of Rs 240.00 for ZOMATO Ref 8821 on 13-Dec-2026",
            {
                "tx_type": "refund",
                "amount_cents": 24000,
                "currency": "INR",
                "merchant": "ZOMATO",
                "reference_id": "8821",
                "occurred_at": "2026-12-13",
            },
        ),
        (
            "Spent USD 15.99 on Amex Card ending 3001 at NETFLIX.COM on Dec 15, 2026",
            {
                "tx_type": "debit",
                "amount_cents": 1599,
                "currency": "USD",
                "merchant": "NETFLIX.COM",
                "account_last4": "3001",
                "occurred_at": "2026-12-15",
            },
        ),
        (
            "EUR 68.40 debited from Revolut account ending 4455 at CARREFOUR PARIS on 2026-12-16",
            {
                "tx_type": "debit",
                "amount_cents": 6840,
                "currency": "EUR",
                "merchant": "CARREFOUR PARIS",
                "account_last4": "4455",
                "occurred_at": "2026-12-16",
            },
        ),
        (
            "GBP 34.50 spent at TESCO STORES with Monzo card **9910 on 2026-12-17",
            {
                "tx_type": "debit",
                "amount_cents": 3450,
                "currency": "GBP",
                "merchant": "TESCO STORES",
                "account_last4": "9910",
                "occurred_at": "2026-12-17",
            },
        ),
        (
            "Your SBI A/c XX7890 credited by Rs.12,500.00 on 01Dec26 "
            "transfer from ACME PAYROLL Ref NEFT99812",
            {
                "tx_type": "credit",
                "amount_cents": 1250000,
                "currency": "INR",
                "merchant": "ACME PAYROLL",
                "account_last4": "7890",
                "reference_id": "NEFT99812",
                "occurred_at": "2026-12-01",
            },
        ),
    ],
)
def test_parse_diverse_bank_upi_and_card_alerts(message: str, expected: dict[str, object]) -> None:
    parsed = parse_alert(message, reference_date=date(2026, 12, 5))
    for field, value in expected.items():
        assert getattr(parsed, field) == value
    assert parsed.amount == Decimal(parsed.amount_cents) / Decimal(100)
    assert len(parsed.alert_hash) == 64


def test_dedup_hash_normalizes_whitespace() -> None:
    a = "INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026"
    b = "  INR 1,249.50   spent on HDFC Card **4821\n at SWIGGY on 05-Dec-2026  "
    assert compute_alert_hash(a) == compute_alert_hash(b)
    assert parse_alert(a).alert_hash == parse_alert(b).alert_hash


def test_parse_alert_errors_on_empty_or_amountless_message() -> None:
    with pytest.raises(AlertParseError):
        parse_alert("   ")
    with pytest.raises(AlertParseError):
        parse_alert("OTP for your HDFC transaction is 491202. Do not share.")


def test_split_alert_lines_skips_comments_and_blanks() -> None:
    batch = """
    # Header comment

    INR 100.00 spent at SWIGGY
      # Indented comment
    $12.50 charged at UBER
    """
    assert split_alert_lines(batch) == [
        "INR 100.00 spent at SWIGGY",
        "$12.50 charged at UBER",
    ]
