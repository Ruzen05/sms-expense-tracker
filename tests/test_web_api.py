"""Integration tests for the FastAPI web dashboard and REST endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from expense_tracker.config import AppConfig
from expense_tracker.web import create_app

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_web_api_ingest_monthly_charts_and_export(tmp_path: Path) -> None:
    cfg = AppConfig(
        database_path=tmp_path / "web_test.db",
        charts_dir=tmp_path / "charts",
        llm_provider="rules",
    )
    app = create_app(cfg)

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        html = client.get("/")
        assert html.status_code == 200
        assert "SMS Expense Tracker" in html.text

        payload = {
            "text": "\n".join(
                [
                    "INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026",
                    "INR 1,249.50 spent on HDFC Card **4821 at SWIGGY on 05-Dec-2026",
                    "Your Chase Visa ending 1122 was charged $42.80 at WHOLE FOODS on 2026-12-06",
                    "Credited INR 85,000.00 Salary on 01-Dec-2026",
                ]
            )
        }
        ingest_resp = client.post("/api/ingest", json=payload)
        assert ingest_resp.status_code == 200
        ingest_data = ingest_resp.json()
        assert ingest_data["total"] == 4
        assert ingest_data["inserted"] == 3
        assert ingest_data["duplicates"] == 1
        assert ingest_data["failed"] == 0

        monthly_resp = client.get("/api/monthly/2026-12")
        assert monthly_resp.status_code == 200
        monthly = monthly_resp.json()
        assert monthly["month_key"] == "2026-12"
        assert monthly["transaction_count"] == 3
        assert monthly["total_credit_cents"] == 8500000
        assert monthly["category_totals"]["Food & Dining"] == 124950
        assert monthly["category_totals"]["Groceries"] == 4280

        for kind in ("donut", "daily", "budgets"):
            chart_resp = client.get(f"/api/monthly/2026-12/chart/{kind}.png")
            assert chart_resp.status_code == 200
            assert chart_resp.headers["content-type"] == "image/png"
            assert chart_resp.content.startswith(PNG_MAGIC)

        bad_chart = client.get("/api/monthly/2026-12/chart/unknown.png")
        assert bad_chart.status_code == 404

        bad_month = client.get("/api/monthly/2026-999")
        assert bad_month.status_code == 400

        csv_resp = client.get("/api/export.csv?month=2026-12")
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers["content-type"]
        assert "SWIGGY" in csv_resp.text
        assert "WHOLE FOODS" in csv_resp.text
