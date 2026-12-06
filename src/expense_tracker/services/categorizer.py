"""Layered expense categorizer: custom SQLite rules -> built-in dictionary -> optional LLM."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

import httpx

from expense_tracker.config import AppConfig
from expense_tracker.models import MerchantRule, TxType

logger = logging.getLogger(__name__)

CATEGORIES: tuple[str, ...] = (
    "Food & Dining",
    "Groceries",
    "Transport",
    "Utilities",
    "Shopping",
    "Subscriptions",
    "Healthcare",
    "Entertainment",
    "Transfers",
    "Income",
)
UNCATEGORIZED = "Uncategorized"

_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Food & Dining",
        (
            "swiggy",
            "zomato",
            "starbucks",
            "mcdonald",
            "domino",
            "pizza",
            "kfc",
            "burger king",
            "subway",
            "dunkin",
            "cafe",
            "coffee",
            "bakery",
            "restaurant",
            "biryani",
            "chaayos",
            "third wave",
            "blue tokai",
            "eats",
        ),
    ),
    (
        "Groceries",
        (
            "bigbasket",
            "blinkit",
            "zepto",
            "instamart",
            "dmart",
            "reliance fresh",
            "whole foods",
            "trader joe",
            "walmart",
            "tesco",
            "carrefour",
            "aldi",
            "kroger",
            "supermarket",
            "grocery",
            "grofers",
            "milk",
            "fresh",
        ),
    ),
    (
        "Transport",
        (
            "uber",
            "ola",
            "rapido",
            "lyft",
            "metro",
            "irctc",
            "indigo",
            "air india",
            "vistara",
            "shell",
            "bpcl",
            "hpcl",
            "indianoil",
            "petrol",
            "fuel",
            "parking",
            "fastag",
            "toll",
            "rail",
            "transit",
        ),
    ),
    (
        "Utilities",
        (
            "airtel",
            "jio",
            "vodafone",
            "vi ",
            "bsnl",
            "bescom",
            "tata power",
            "adani electricity",
            "electricity",
            "water bill",
            "gas bill",
            "broadband",
            "act fibernet",
            "at&t",
            "verizon",
            "t-mobile",
            "comcast",
            "utility",
            "recharge",
        ),
    ),
    (
        "Subscriptions",
        (
            "netflix",
            "spotify",
            "youtube",
            "prime video",
            "hotstar",
            "disney",
            "openai",
            "chatgpt",
            "anthropic",
            "claude",
            "adobe",
            "icloud",
            "google one",
            "apple one",
            "notion",
            "github",
            "patreon",
            "substack",
        ),
    ),
    (
        "Healthcare",
        (
            "apollo",
            "pharmeasy",
            "1mg",
            "netmeds",
            "medplus",
            "cvs",
            "walgreens",
            "pharmacy",
            "hospital",
            "clinic",
            "diagnostic",
            "dental",
            "doctor",
            "medical",
        ),
    ),
    (
        "Entertainment",
        (
            "bookmyshow",
            "pvr",
            "inox",
            "amc",
            "cinema",
            "steam",
            "playstation",
            "xbox",
            "nintendo",
            "concert",
            "ticketmaster",
            "bowling",
        ),
    ),
    (
        "Shopping",
        (
            "amazon",
            "flipkart",
            "myntra",
            "ajio",
            "nykaa",
            "meesho",
            "target",
            "ikea",
            "zara",
            "h&m",
            "uniqlo",
            "apple store",
            "decathlon",
            "croma",
            "mall",
        ),
    ),
    (
        "Income",
        (
            "salary",
            "payroll",
            "dividend",
            "interest",
            "cashback",
            "bonus",
            "stipend",
            "reimbursement",
        ),
    ),
    (
        "Transfers",
        (
            "neft",
            "imps",
            "rtgs",
            "venmo",
            "zelle",
            "transfer",
            "upi",
            "@ok",
            "@ybl",
            "@ibl",
            "@axl",
        ),
    ),
)

_CANONICAL_LOOKUP: dict[str, str] = {cat.lower(): cat for cat in CATEGORIES}


def normalize_category_label(raw_label: str) -> str:
    """Match an LLM or rule output string onto a canonical category if possible."""
    cleaned = raw_label.strip().strip(".\"'`")
    lower = cleaned.lower()
    if lower in _CANONICAL_LOOKUP:
        return _CANONICAL_LOOKUP[lower]
    for cat in CATEGORIES:
        if cat.lower() in lower:
            return cat
    return UNCATEGORIZED


def match_custom_rules(
    merchant: str,
    raw_message: str,
    rules: Sequence[MerchantRule],
) -> str | None:
    """Evaluate persisted `MerchantRule` rows in ascending priority order."""
    ordered = sorted(rules, key=lambda rule: (rule.priority, rule.pattern))
    haystack = f"{merchant} {raw_message}"
    haystack_lower = haystack.lower()

    for rule in ordered:
        if rule.match_type == "substring":
            if rule.pattern.lower() in haystack_lower:
                return rule.category
        elif rule.match_type == "regex":
            try:
                if re.search(rule.pattern, haystack, re.IGNORECASE):
                    return rule.category
            except re.error:
                logger.warning("Skipping invalid regex rule pattern: %s", rule.pattern)
    return None


def match_builtin_category(merchant: str, raw_message: str, tx_type: TxType = "debit") -> str:
    """Match merchant and message text against built-in keyword dictionaries."""
    merchant_lower = merchant.lower()
    combined_lower = f"{merchant} {raw_message}".lower()

    if tx_type == "credit":
        for keyword in dict(_KEYWORD_RULES)["Income"]:
            if keyword in combined_lower:
                return "Income"

    # Match merchant first so e.g. "amazon@apl" maps to Shopping before UPI -> Transfers.
    for category, keywords in _KEYWORD_RULES:
        if category == "Transfers":
            continue
        if any(kw in merchant_lower for kw in keywords):
            return category

    for category, keywords in _KEYWORD_RULES:
        if category == "Transfers":
            continue
        if any(kw in combined_lower for kw in keywords):
            return category

    if tx_type == "credit":
        return "Income"

    transfers_keywords = dict(_KEYWORD_RULES)["Transfers"]
    if any(kw in combined_lower for kw in transfers_keywords):
        return "Transfers"

    return UNCATEGORIZED


class Categorizer:
    """Three-stage layered categorizer with optional LLM fallback."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    async def categorize(
        self,
        merchant: str,
        raw_message: str,
        tx_type: TxType = "debit",
        rules: Sequence[MerchantRule] = (),
    ) -> str:
        """Resolve a transaction category using rules -> dictionary -> optional LLM."""
        rule_hit = match_custom_rules(merchant=merchant, raw_message=raw_message, rules=rules)
        if rule_hit is not None:
            return rule_hit

        builtin_hit = match_builtin_category(
            merchant=merchant, raw_message=raw_message, tx_type=tx_type
        )
        if builtin_hit != UNCATEGORIZED:
            return builtin_hit

        if self.config.llm_provider != "rules":
            llm_hit = await self._classify_with_llm(merchant=merchant, raw_message=raw_message)
            if llm_hit is not None and llm_hit != UNCATEGORIZED:
                return llm_hit

        return UNCATEGORIZED

    async def _classify_with_llm(self, merchant: str, raw_message: str) -> str | None:
        provider = self.config.llm_provider
        prompt = (
            "Classify this bank/card/UPI transaction into exactly ONE of these categories: "
            f"{', '.join(CATEGORIES)}.\n"
            f"Merchant: {merchant}\n"
            f"Message: {raw_message}\n"
            "Reply with only the category name."
        )

        candidates: list[str]
        if provider == "auto":
            candidates = []
            if self.config.gemini_api_key:
                candidates.append("gemini")
            if self.config.openai_api_key:
                candidates.append("openai")
            candidates.append("ollama")
        else:
            candidates = [provider]

        for candidate in candidates:
            try:
                if candidate == "gemini" and self.config.gemini_api_key:
                    return await self._call_gemini(prompt)
                if candidate == "openai" and self.config.openai_api_key:
                    return await self._call_openai(prompt)
                if candidate == "ollama":
                    return await self._call_ollama(prompt)
            except Exception as exc:  # noqa: BLE001
                logger.debug("LLM fallback (%s) unavailable or failed: %s", candidate, exc)
                continue
        return None

    async def _call_ollama(self, prompt: str) -> str | None:
        url = f"{self.config.ollama_base_url}/api/generate"
        payload = {"model": self.config.ollama_model, "prompt": prompt, "stream": False}
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return normalize_category_label(str(data.get("response", "")))

    async def _call_gemini(self, prompt: str) -> str | None:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.config.gemini_model}:generateContent"
        )
        params = {"key": self.config.gemini_api_key or ""}
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(url, params=params, json=payload)
            resp.raise_for_status()
            data = resp.json()
        candidates = data.get("candidates", [])
        if not candidates:
            return None
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(str(p.get("text", "")) for p in parts)
        return normalize_category_label(text)

    async def _call_openai(self, prompt: str) -> str | None:
        url = f"{self.config.openai_base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self.config.openai_api_key}"}
        payload = {
            "model": self.config.openai_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 20,
        }
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        choices = data.get("choices", [])
        if not choices:
            return None
        text = str(choices[0].get("message", {}).get("content", ""))
        return normalize_category_label(text)
