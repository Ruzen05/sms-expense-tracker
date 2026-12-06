"""Deterministic SMS, UPI, bank, and card alert parser."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from expense_tracker.models import ParsedAlert, TxType

_CURRENCY_MAP: dict[str, str] = {
    "INR": "INR",
    "RS": "INR",
    "RS.": "INR",
    "₹": "INR",
    "USD": "USD",
    "$": "USD",
    "EUR": "EUR",
    "€": "EUR",
    "GBP": "GBP",
    "£": "GBP",
}

_AMOUNT_PREFIX_RE = re.compile(
    r"(?P<currency>INR|Rs\.?|₹|USD|\$|EUR|€|GBP|£)\s*(?P<amount>\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)

_AMOUNT_SUFFIX_RE = re.compile(
    r"(?P<amount>\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(?P<currency>INR|Rs\.?|USD|EUR|GBP)\b",
    re.IGNORECASE,
)

_ACCOUNT_LAST4_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:a/c|acct|account|ac|card|visa|mastercard|amex|rupay)\s*(?:no\.?|number)?\s*(?:ending(?:\s+in)?\s*)?(?:xx+|\*+|x+)?\s*(?P<last4>\d{4})\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:\*\*|xx|XX|\bending(?:\s+in)?\s+)(?P<last4>\d{4})\b", re.IGNORECASE),
)

_REF_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:upi\s*ref(?:\s*no\.?)?|ref(?:\s*no\.?)?|utr|txn\s*id|transaction\s*id)\s*[:#-]?\s*(?P<ref>[A-Za-z0-9]{4,32})\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bUPI[:/](?P<ref>[A-Za-z0-9]{6,32})\b", re.IGNORECASE),
)

_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2}-[A-Za-z]{3}-\d{4})\b"), "%d-%b-%Y"),
    (re.compile(r"\b(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})\b"), "%d %b %Y"),
    (re.compile(r"\b(\d{1,2}-[A-Za-z]{3}-\d{2})\b"), "%d-%b-%y"),
    (re.compile(r"\b(\d{2}[A-Za-z]{3}\d{2})\b"), "%d%b%y"),
    (re.compile(r"\b([A-Za-z]{3}\s+\d{1,2},\s*\d{4})\b"), "%b %d, %Y"),
    (re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4})\b"), "%d/%m/%Y"),
    (re.compile(r"\b(\d{1,2}-\d{1,2}-\d{4})\b"), "%d-%m-%Y"),
    (re.compile(r"\b(\d{1,2}/\d{1,2}/\d{2})\b"), "%d/%m/%y"),
    (re.compile(r"\b(\d{1,2}-\d{1,2}-\d{2})\b"), "%d-%m-%y"),
)

_REFUND_RE = re.compile(r"\b(refund|refunded|reversal|reversed|chargeback)\b", re.IGNORECASE)
_DEBIT_RE = re.compile(
    r"\b(spent|debited|charged|paid|sent|withdrawn|purchase|payment\s+of|deducted)\b",
    re.IGNORECASE,
)
_ACCOUNT_CREDITED_RE = re.compile(
    r"(?:(?:a/c|acct|account|card)\b[^.;]*\bcredited\b|\bcredited\s+(?:to\s+your|inr|rs\.?|₹|usd|\$|eur|€|gbp|£)|\b(?:salary|payroll|dividend|cashback|interest\s+credited|received|deposited)\b)",
    re.IGNORECASE,
)

_MERCHANT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bat\s+(?P<merchant>.+?)(?=\s+(?:on|via|with|ref|upi|utr|txn|for|from|ending|available|avl)\b|[.;](?:\s|$)|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bto\s+(?:vpa\s+)?(?!a/c|acct|account|your|hdfc|icici|sbi|axis|kotak|chase|amex|citi|revolut|monzo|card)(?P<merchant>.+?)(?=\s+(?:on|via|with|ref|upi|utr|txn|for|from|ending)\b|[.;](?:\s|$)|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bby\s+(?!rs\.?|inr|usd|eur|gbp|\d)(?P<merchant>[A-Za-z0-9@._&\-\s]{2,50}?)(?=\s+(?:to|on|via|with|ref|upi|for)\b|[.;](?:\s|$)|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bfrom\s+(?!a/c|acct|account|your|hdfc|icici|sbi|axis|kotak|chase|amex|citi|revolut|monzo|card)(?P<merchant>.+?)(?=\s+(?:credited|to|on|via|ref|upi|utr|for)\b|[.;](?:\s|$)|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r";\s*(?P<merchant>[A-Za-z0-9@._&\-\s]{2,45}?)\s+credited\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bfor\s+(?!rs\.?|inr|usd|eur|gbp|\d)(?P<merchant>.+?)(?=\s+(?:on|via|with|ref|upi|utr)\b|[.;](?:\s|$)|$)",
        re.IGNORECASE,
    ),
)

_CREDIT_LABEL_RE = re.compile(
    r"\b(salary|payroll|cashback|dividend|interest|reimbursement)\b", re.IGNORECASE
)


class AlertParseError(ValueError):
    """Raised when a raw SMS/alert string cannot be parsed into a transaction."""


def compute_alert_hash(raw_message: str) -> str:
    """Compute a deterministic SHA-256 hash after normalizing whitespace."""
    normalized = " ".join(raw_message.strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _extract_amount_and_currency(text: str, default_currency: str) -> tuple[int, str]:
    match = _AMOUNT_PREFIX_RE.search(text)
    if match is None:
        match = _AMOUNT_SUFFIX_RE.search(text)
    if match is None:
        raise AlertParseError("Could not find a valid transaction amount and currency.")

    raw_currency = match.group("currency").strip().upper()
    currency = _CURRENCY_MAP.get(raw_currency, default_currency.upper())
    raw_amount = match.group("amount").replace(",", "")
    try:
        dec = Decimal(raw_amount)
    except InvalidOperation as exc:
        raise AlertParseError(f"Invalid numeric amount '{raw_amount}'.") from exc

    cents = int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents <= 0:
        raise AlertParseError("Transaction amount must be greater than zero.")
    return cents, currency


def _extract_tx_type(text: str) -> TxType:
    if _REFUND_RE.search(text):
        return "refund"
    if _ACCOUNT_CREDITED_RE.search(text) and not _DEBIT_RE.search(text):
        return "credit"
    if _DEBIT_RE.search(text):
        return "debit"
    if re.search(r"\bcredited\b", text, re.IGNORECASE):
        return "credit"
    return "debit"


def _extract_account_last4(text: str) -> str | None:
    for pattern in _ACCOUNT_LAST4_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group("last4")
    return None


def _extract_reference_id(text: str) -> str | None:
    for pattern in _REF_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group("ref")
    return None


def _extract_date(text: str, reference_date: date | None = None) -> date:
    for pattern, fmt in _DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            raw_date = " ".join(match.group(1).split())
            try:
                return datetime.strptime(raw_date, fmt).date()
            except ValueError:
                continue
    return reference_date or date.today()


def _clean_merchant(raw: str) -> str:
    cleaned = re.sub(r"^(?:vpa\s+|merchant\s+)", "", raw.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,:;-")
    return cleaned


def _extract_merchant(text: str, tx_type: TxType) -> str:
    for pattern in _MERCHANT_PATTERNS:
        match = pattern.search(text)
        if match:
            candidate = _clean_merchant(match.group("merchant"))
            if candidate and not candidate.isdigit():
                return candidate

    if tx_type == "credit":
        credit_match = _CREDIT_LABEL_RE.search(text)
        if credit_match:
            return credit_match.group(1).title()

    return "Unknown Merchant"


def parse_alert(
    raw_message: str,
    default_currency: str = "INR",
    reference_date: date | None = None,
) -> ParsedAlert:
    """Parse a single bank, card, or UPI alert message into a `ParsedAlert`."""
    cleaned = " ".join(raw_message.strip().split())
    if not cleaned:
        raise AlertParseError("Alert message is empty.")

    amount_cents, currency = _extract_amount_and_currency(cleaned, default_currency)
    tx_type = _extract_tx_type(cleaned)
    account_last4 = _extract_account_last4(cleaned)
    reference_id = _extract_reference_id(cleaned)
    tx_date = _extract_date(cleaned, reference_date=reference_date)
    merchant = _extract_merchant(cleaned, tx_type=tx_type)

    return ParsedAlert(
        alert_hash=compute_alert_hash(cleaned),
        tx_type=tx_type,
        amount_cents=amount_cents,
        currency=currency,
        merchant=merchant,
        account_last4=account_last4,
        reference_id=reference_id,
        occurred_at=tx_date.isoformat(),
        month_key=tx_date.strftime("%Y-%m"),
        raw_message=cleaned,
    )


def split_alert_lines(text: str) -> list[str]:
    """Split multi-line SMS batch text into non-empty, non-comment alert messages."""
    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(stripped)
    return lines
