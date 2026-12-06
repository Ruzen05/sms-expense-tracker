"""FastAPI dark-mode Expense Analytics web dashboard and REST API."""

from __future__ import annotations

import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from expense_tracker import __version__
from expense_tracker.config import AppConfig, load_config
from expense_tracker.db import Database
from expense_tracker.services.pipeline import ingest_raw_text, render_chart_bytes

_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
_VALID_CHART_KINDS = frozenset({"donut", "daily", "budgets"})


class IngestRequest(BaseModel):
    """Payload for `POST /api/ingest`."""

    text: str | None = Field(default=None, description="Single or multi-line SMS alert text.")
    messages: list[str] | None = Field(
        default=None, description="Optional list of individual SMS alert messages."
    )
    default_currency: str | None = Field(
        default=None, description="Optional fallback currency code (e.g. INR, USD)."
    )


def _validate_month_key(month_key: str) -> str:
    if not _MONTH_RE.match(month_key):
        raise HTTPException(status_code=400, detail="month_key must match YYYY-MM format.")
    return month_key


def _dashboard_html(default_month: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>SMS Expense Tracker — Analytics</title>
  <style>
    :root {{
      --bg: #0d1117;
      --card: #161b22;
      --border: #30363d;
      --text: #f0f6fc;
      --muted: #8b949e;
      --accent: #58a6ff;
      --green: #3fb950;
      --red: #f85149;
      --amber: #d29922;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{ max-width: 1220px; margin: 0 auto; padding: 24px 20px 48px; }}
    header {{
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 16px; border-bottom: 1px solid var(--border); padding-bottom: 18px; margin-bottom: 24px;
    }}
    h1 {{ margin: 0; font-size: 1.45rem; letter-spacing: -0.02em; }}
    .subtitle {{ color: var(--muted); font-size: 0.9rem; margin-top: 2px; }}
    .controls {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
    input, select, textarea, button {{
      background: var(--card); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 12px; font-size: 0.92rem;
    }}
    button {{
      background: var(--accent); color: #0d1117; font-weight: 600; border: none; cursor: pointer;
    }}
    button:hover {{ filter: brightness(1.08); }}
    .btn-secondary {{
      background: var(--card); color: var(--text); border: 1px solid var(--border);
      text-decoration: none; padding: 8px 12px; border-radius: 8px; font-size: 0.9rem;
    }}
    .kpis {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px; margin-bottom: 22px;
    }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px;
    }}
    .kpi-label {{ color: var(--muted); font-size: 0.82rem; text-transform: uppercase; }}
    .kpi-value {{ font-size: 1.45rem; font-weight: 700; margin-top: 6px; }}
    .grid-2 {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
      gap: 16px; margin-bottom: 22px;
    }}
    .chart-img {{
      width: 100%; height: auto; border-radius: 8px; display: block;
      background: var(--bg); border: 1px solid var(--border);
    }}
    textarea {{ width: 100%; min-height: 92px; font-family: ui-monospace, monospace; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{
      text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border);
    }}
    th {{ color: var(--muted); font-weight: 600; }}
    .badge {{
      display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.76rem;
      font-weight: 600; border: 1px solid var(--border);
    }}
    .debit {{ color: var(--red); }}
    .credit {{ color: var(--green); }}
    .refund {{ color: var(--accent); }}
    .status-msg {{ color: var(--muted); font-size: 0.88rem; margin-top: 8px; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>SMS Expense Tracker</h1>
        <div class="subtitle">Local-first bank, card &amp; UPI expense analytics</div>
      </div>
      <div class="controls">
        <label for="monthInput" class="subtitle">Month</label>
        <input id="monthInput" type="month" value="{default_month}" />
        <button id="refreshBtn" type="button">Load</button>
        <a id="exportLink" class="btn-secondary" href="/api/export.csv">Export CSV</a>
      </div>
    </header>

    <section class="kpis">
      <div class="card">
        <div class="kpi-label">Total Debits</div>
        <div class="kpi-value debit" id="kpiDebits">-</div>
      </div>
      <div class="card">
        <div class="kpi-label">Total Credits</div>
        <div class="kpi-value credit" id="kpiCredits">-</div>
      </div>
      <div class="card">
        <div class="kpi-label">Refunds</div>
        <div class="kpi-value refund" id="kpiRefunds">-</div>
      </div>
      <div class="card">
        <div class="kpi-label">Net Spend</div>
        <div class="kpi-value" id="kpiNet">-</div>
      </div>
      <div class="card">
        <div class="kpi-label">Transactions</div>
        <div class="kpi-value" id="kpiCount">0</div>
      </div>
    </section>

    <section class="card" style="margin-bottom: 22px;">
      <div
        style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;"
      >
        <strong>Ingest SMS / Bank Alerts</strong>
        <button id="ingestBtn" type="button">Parse &amp; Ingest</button>
      </div>
      <textarea
        id="ingestInput"
        placeholder="Paste one or more bank/UPI SMS alerts (one per line)..."
      ></textarea>
      <div id="ingestStatus" class="status-msg"></div>
    </section>

    <section class="grid-2">
      <div class="card">
        <strong style="display:block; margin-bottom:10px;">Category Breakdown</strong>
        <img id="chartDonut" class="chart-img" alt="Category Breakdown Chart" />
      </div>
      <div class="card">
        <strong style="display:block; margin-bottom:10px;">
          Daily Spend &amp; 7-Day Rolling Avg
        </strong>
        <img id="chartDaily" class="chart-img" alt="Daily Spend Chart" />
      </div>
    </section>

    <section class="card" style="margin-bottom: 22px;">
      <strong style="display:block; margin-bottom:10px;">Budget Utilization</strong>
      <img id="chartBudgets" class="chart-img" alt="Budget Utilization Chart" />
    </section>

    <section class="card">
      <strong style="display:block; margin-bottom:10px;">Recent Transactions</strong>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Date</th><th>Type</th><th>Merchant</th><th>Category</th>
              <th>Account</th><th>Reference</th><th>Amount</th>
            </tr>
          </thead>
          <tbody id="txBody"></tbody>
        </table>
      </div>
    </section>
  </div>

  <script>
    const monthInput = document.getElementById("monthInput");
    const fmt = (cents, cur) => {{
      const num = (cents / 100).toLocaleString(undefined, {{
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }});
      return `${{cur}} ${{num}}`;
    }};

    async function loadMonth() {{
      const month = monthInput.value || "{default_month}";
      const encMonth = encodeURIComponent(month);
      document.getElementById("exportLink").href = `/api/export.csv?month=${{encMonth}}`;
      const ts = Date.now();
      const base = `/api/monthly/${{month}}/chart`;
      document.getElementById("chartDonut").src = `${{base}}/donut.png?t=${{ts}}`;
      document.getElementById("chartDaily").src = `${{base}}/daily.png?t=${{ts}}`;
      document.getElementById("chartBudgets").src = `${{base}}/budgets.png?t=${{ts}}`;

      const resp = await fetch(`/api/monthly/${{month}}`);
      if (!resp.ok) return;
      const data = await resp.json();
      const cur = data.currency || "INR";
      document.getElementById("kpiDebits").textContent = fmt(data.total_debit_cents, cur);
      document.getElementById("kpiCredits").textContent = fmt(data.total_credit_cents, cur);
      document.getElementById("kpiRefunds").textContent = fmt(data.total_refund_cents, cur);
      document.getElementById("kpiNet").textContent = fmt(data.net_spend_cents, cur);
      document.getElementById("kpiCount").textContent = String(data.transaction_count);

      const tbody = document.getElementById("txBody");
      tbody.innerHTML = "";
      for (const tx of data.transactions) {{
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${{tx.occurred_at}}</td>
          <td><span class="badge ${{tx.tx_type}}">${{tx.tx_type}}</span></td>
          <td>${{tx.merchant}}</td>
          <td>${{tx.category}}</td>
          <td>${{tx.account_last4 ? "••" + tx.account_last4 : "-"}}</td>
          <td>${{tx.reference_id || "-"}}</td>
          <td class="${{tx.tx_type}}">${{fmt(tx.amount_cents, tx.currency)}}</td>
        `;
        tbody.appendChild(tr);
      }}
    }}

    document.getElementById("refreshBtn").addEventListener("click", loadMonth);
    monthInput.addEventListener("change", loadMonth);
    document.getElementById("ingestBtn").addEventListener("click", async () => {{
      const text = document.getElementById("ingestInput").value.trim();
      const statusEl = document.getElementById("ingestStatus");
      if (!text) {{ statusEl.textContent = "Paste at least one alert first."; return; }}
      statusEl.textContent = "Ingesting...";
      const resp = await fetch("/api/ingest", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ text }})
      }});
      const res = await resp.json();
      if (!resp.ok) {{
        statusEl.textContent = res.detail || "Failed to ingest alerts.";
        return;
      }}
      statusEl.textContent = (
        `Inserted ${{res.inserted}}, Duplicates ${{res.duplicates}}, Failed ${{res.failed}}.`
      );
      if (res.items && res.items.length > 0 && res.items[0].transaction) {{
        monthInput.value = res.items[0].transaction.month_key;
      }}
      await loadMonth();
    }});

    loadMonth();
  </script>
</body>
</html>"""


def create_app(config: AppConfig | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_config = config or load_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database = Database(
            resolved_config.database_path,
            default_currency=resolved_config.default_currency,
        )
        await database.initialize()
        app.state.config = resolved_config
        app.state.db = database
        try:
            yield
        finally:
            await database.close()

    app = FastAPI(
        title="SMS Expense Tracker",
        version=__version__,
        description="Local-first SMS, bank, card, and UPI expense tracker API.",
        lifespan=lifespan,
    )

    @app.get("/health")
    async def health(request: Request) -> dict[str, object]:
        database: Database = request.app.state.db
        months = await database.list_months()
        return {
            "status": "ok",
            "version": __version__,
            "database": str(Path(database.db_path)),
            "months_available": len(months),
        }

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request) -> HTMLResponse:
        database: Database = request.app.state.db
        months = await database.list_months()
        default_month = months[0] if months else date.today().strftime("%Y-%m")
        return HTMLResponse(_dashboard_html(default_month))

    @app.post("/api/ingest")
    async def api_ingest(payload: IngestRequest, request: Request) -> dict[str, object]:
        database: Database = request.app.state.db
        cfg: AppConfig = request.app.state.config

        lines: list[str] = []
        if payload.text:
            lines.append(payload.text)
        if payload.messages:
            lines.extend(payload.messages)
        combined = "\n".join(lines).strip()
        if not combined:
            raise HTTPException(status_code=400, detail="Provide 'text' or 'messages' to ingest.")

        summary = await ingest_raw_text(
            db=database,
            config=cfg,
            raw_text=combined,
            default_currency=payload.default_currency,
        )
        return {
            "total": summary.total,
            "inserted": summary.inserted,
            "duplicates": summary.duplicates,
            "failed": summary.failed,
            "items": [
                {
                    "raw_message": item.raw_message,
                    "status": item.status,
                    "error": item.error,
                    "transaction": (
                        {
                            "id": item.transaction.id,
                            "alert_hash": item.transaction.alert_hash,
                            "tx_type": item.transaction.tx_type,
                            "amount": f"{item.transaction.amount:.2f}",
                            "amount_cents": item.transaction.amount_cents,
                            "currency": item.transaction.currency,
                            "merchant": item.transaction.merchant,
                            "category": item.transaction.category,
                            "account_last4": item.transaction.account_last4,
                            "reference_id": item.transaction.reference_id,
                            "occurred_at": item.transaction.occurred_at,
                            "month_key": item.transaction.month_key,
                        }
                        if item.transaction is not None
                        else None
                    ),
                }
                for item in summary.items
            ],
        }

    @app.get("/api/monthly/{month_key}")
    async def api_monthly(month_key: str, request: Request) -> dict[str, object]:
        validated = _validate_month_key(month_key)
        database: Database = request.app.state.db
        summary = await database.get_monthly_summary(validated)
        months = await database.list_months()
        return {
            "month_key": summary.month_key,
            "currency": summary.currency,
            "available_months": months,
            "total_debit_cents": summary.total_debit_cents,
            "total_credit_cents": summary.total_credit_cents,
            "total_refund_cents": summary.total_refund_cents,
            "net_spend_cents": summary.net_spend_cents,
            "transaction_count": summary.transaction_count,
            "category_totals": summary.category_totals,
            "daily_spend": [{"date": d, "amount_cents": c} for d, c in summary.daily_spend],
            "budgets": [
                {
                    "category": b.category,
                    "limit_cents": b.limit_cents,
                    "spent_cents": b.spent_cents,
                    "remaining_cents": b.remaining_cents,
                    "utilization_pct": b.utilization_pct,
                }
                for b in summary.budgets
            ],
            "transactions": [
                {
                    "id": tx.id,
                    "tx_type": tx.tx_type,
                    "amount": f"{tx.amount:.2f}",
                    "amount_cents": tx.amount_cents,
                    "currency": tx.currency,
                    "merchant": tx.merchant,
                    "category": tx.category,
                    "account_last4": tx.account_last4,
                    "reference_id": tx.reference_id,
                    "occurred_at": tx.occurred_at,
                    "month_key": tx.month_key,
                }
                for tx in summary.transactions
            ],
        }

    @app.get("/api/monthly/{month_key}/chart/{kind}.png")
    async def api_monthly_chart(month_key: str, kind: str, request: Request) -> Response:
        validated = _validate_month_key(month_key)
        normalized_kind = kind.strip().lower()
        if normalized_kind not in _VALID_CHART_KINDS:
            raise HTTPException(
                status_code=404,
                detail="Unknown chart kind. Expected one of: donut, daily, budgets.",
            )
        database: Database = request.app.state.db
        summary = await database.get_monthly_summary(validated)
        png_bytes = render_chart_bytes(summary, kind=normalized_kind)
        return Response(content=png_bytes, media_type="image/png")

    @app.get("/api/export.csv")
    async def api_export_csv(
        request: Request,
        month: str | None = Query(default=None, description="Optional YYYY-MM filter."),
    ) -> Response:
        month_key = _validate_month_key(month) if month is not None else None
        database: Database = request.app.state.db
        csv_content = await database.export_transactions_csv(month_key=month_key)
        filename = f"expenses_{month_key or 'all'}.csv"
        return Response(
            content=csv_content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app
