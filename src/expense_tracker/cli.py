"""Typer + Rich command-line interface for SMS Expense Tracker."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from expense_tracker import __version__
from expense_tracker.config import VALID_LLM_PROVIDERS, AppConfig, load_config
from expense_tracker.db import Database
from expense_tracker.models import MatchType
from expense_tracker.services.pipeline import ingest_raw_text, render_chart_bytes

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")

app = typer.Typer(
    name="expense-tracker",
    help="Local-first SMS & bank/UPI alert expense tracker.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
budget_app = typer.Typer(help="Manage monthly category budgets.", no_args_is_help=True)
rule_app = typer.Typer(help="Manage custom merchant categorization rules.", no_args_is_help=True)
app.add_typer(budget_app, name="budget")
app.add_typer(rule_app, name="rule")

console = Console()


def _default_month() -> str:
    return date.today().strftime("%Y-%m")


def _validate_month(month: str | None) -> str:
    resolved = month or _default_month()
    if not MONTH_RE.match(resolved):
        raise typer.BadParameter(f"Invalid month '{resolved}'. Expected YYYY-MM.")
    return resolved


def _format_money(cents: int, currency: str) -> str:
    return f"{currency} {cents / 100:,.2f}"


def _parse_amount_cents(amount: str) -> int:
    try:
        dec = Decimal(amount.replace(",", "").strip())
    except InvalidOperation as exc:
        raise typer.BadParameter(f"Invalid amount '{amount}'.") from exc
    cents = int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents <= 0:
        raise typer.BadParameter("Amount must be greater than zero.")
    return cents


def _load_runtime_config(db_path: Path | None = None, provider: str | None = None) -> AppConfig:
    cfg = load_config()
    if db_path is not None:
        cfg = replace(cfg, database_path=db_path)
    if provider is not None:
        normalized = provider.strip().lower()
        if normalized not in VALID_LLM_PROVIDERS:
            valid_list = ", ".join(sorted(VALID_LLM_PROVIDERS))
            raise typer.BadParameter(f"Invalid provider '{provider}'. Choose from: {valid_list}")
        cfg = replace(cfg, llm_provider=normalized)  # type: ignore[arg-type]
    return cfg


@app.callback(invoke_without_command=True)
def main_callback(
    version: Annotated[
        bool,
        typer.Option("--version", "-v", help="Show version and exit.", is_eager=True),
    ] = False,
) -> None:
    """SMS Expense Tracker CLI."""
    if version:
        console.print(f"sms-expense-tracker v{__version__}")
        raise typer.Exit()


@app.command()
def ingest(
    file_or_text: Annotated[
        str,
        typer.Argument(help="Path to an SMS alert text file or a raw alert message string."),
    ],
    currency: Annotated[
        str | None,
        typer.Option("--currency", "-c", help="Fallback currency if omitted in alert."),
    ] = None,
    provider: Annotated[
        str | None,
        typer.Option("--provider", help="Categorizer LLM mode: auto|ollama|gemini|openai|rules."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Parse, categorize, and store alerts from a file path or inline SMS text."""
    cfg = _load_runtime_config(db_path=db, provider=provider)
    candidate_path = Path(file_or_text)
    raw_text = (
        candidate_path.read_text(encoding="utf-8") if candidate_path.is_file() else file_or_text
    )

    async def _run() -> None:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            summary = await ingest_raw_text(
                db=database,
                config=cfg,
                raw_text=raw_text,
                default_currency=currency,
            )

        console.print(
            Panel.fit(
                f"[bold green]Inserted:[/] {summary.inserted}   "
                f"[bold yellow]Duplicates:[/] {summary.duplicates}   "
                f"[bold red]Failed:[/] {summary.failed}   "
                f"[dim]Total lines:[/] {summary.total}",
                title="Ingest Summary",
                border_style="cyan",
            )
        )

        if summary.items:
            table = Table(show_header=True, header_style="bold cyan")
            table.add_column("Status", width=10)
            table.add_column("Type", width=8)
            table.add_column("Amount", justify="right", width=14)
            table.add_column("Merchant", max_width=26)
            table.add_column("Category", width=16)
            table.add_column("Date", width=12)

            for item in summary.items:
                if item.transaction is not None:
                    tx = item.transaction
                    status_style = (
                        "[green]inserted[/]"
                        if item.status == "inserted"
                        else "[yellow]duplicate[/]"
                    )
                    table.add_row(
                        status_style,
                        tx.tx_type,
                        _format_money(tx.amount_cents, tx.currency),
                        tx.merchant,
                        tx.category,
                        tx.occurred_at,
                    )
                else:
                    table.add_row(
                        "[red]failed[/]",
                        "-",
                        "-",
                        item.raw_message[:26],
                        item.error or "Parse error",
                        "-",
                    )
            console.print(table)

    asyncio.run(_run())


@app.command()
def report(
    month: Annotated[
        str | None,
        typer.Option("--month", "-m", help="Month in YYYY-MM format (defaults to current month)."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Display a monthly spending, category, and budget report in the terminal."""
    month_key = _validate_month(month)
    cfg = _load_runtime_config(db_path=db)

    async def _run() -> None:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            summary = await database.get_monthly_summary(month_key)

        debits_str = _format_money(summary.total_debit_cents, summary.currency)
        credits_str = _format_money(summary.total_credit_cents, summary.currency)
        refunds_str = _format_money(summary.total_refund_cents, summary.currency)
        net_str = _format_money(summary.net_spend_cents, summary.currency)

        console.print(
            Panel.fit(
                f"[bold]Month:[/] {summary.month_key}   "
                f"[bold red]Debits:[/] {debits_str}   "
                f"[bold green]Credits:[/] {credits_str}   "
                f"[bold cyan]Refunds:[/] {refunds_str}   "
                f"[bold]Net Spend:[/] {net_str}   "
                f"[dim]Txns:[/] {summary.transaction_count}",
                title=f"Monthly Report ({summary.month_key})",
                border_style="blue",
            )
        )

        if summary.category_totals:
            cat_table = Table(title="Category Breakdown", header_style="bold magenta")
            cat_table.add_column("Category")
            cat_table.add_column("Spent", justify="right")
            cat_table.add_column("Share", justify="right")
            total_debits = max(summary.total_debit_cents, 1)
            for category, cents in summary.category_totals.items():
                pct = (cents / total_debits) * 100.0
                cat_table.add_row(
                    category,
                    _format_money(cents, summary.currency),
                    f"{pct:.1f}%",
                )
            console.print(cat_table)
        else:
            console.print(f"[yellow]No debit transactions found for {month_key}.[/]")

        if summary.budgets:
            budget_table = Table(title="Budget Utilization", header_style="bold green")
            budget_table.add_column("Category")
            budget_table.add_column("Limit", justify="right")
            budget_table.add_column("Spent", justify="right")
            budget_table.add_column("Remaining", justify="right")
            budget_table.add_column("Usage", justify="right")
            for b in summary.budgets:
                pct = b.utilization_pct
                color = "red" if pct > 100 else ("yellow" if pct >= 80 else "green")
                budget_table.add_row(
                    b.category,
                    _format_money(b.limit_cents, summary.currency),
                    _format_money(b.spent_cents, summary.currency),
                    _format_money(b.remaining_cents, summary.currency),
                    f"[{color}]{pct:.1f}%[/]",
                )
            console.print(budget_table)

    asyncio.run(_run())


@app.command()
def chart(
    month: Annotated[
        str | None,
        typer.Option("--month", "-m", help="Month in YYYY-MM format (defaults to current month)."),
    ] = None,
    out_dir: Annotated[
        Path | None,
        typer.Option("--out-dir", "-o", help="Directory to write dark-mode PNG charts."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Generate dark-mode PNG analytics charts (donut, daily bars, budget utilization)."""
    month_key = _validate_month(month)
    cfg = _load_runtime_config(db_path=db)
    target_dir = out_dir or cfg.charts_dir

    async def _run() -> list[Path]:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            summary = await database.get_monthly_summary(month_key)

        outputs = [
            ("donut", target_dir / f"category_donut_{month_key}.png"),
            ("daily", target_dir / f"daily_spend_{month_key}.png"),
            ("budgets", target_dir / f"budget_vs_actual_{month_key}.png"),
        ]
        written: list[Path] = []
        for kind, path in outputs:
            render_chart_bytes(summary, kind=kind, out_path=path)
            written.append(path)
        return written

    generated = asyncio.run(_run())
    for path in generated:
        console.print(f"[green]Saved[/] {path}")


@budget_app.command("set")
def budget_set(
    category: Annotated[str, typer.Argument(help="Expense category name.")],
    amount: Annotated[str, typer.Argument(help="Monthly budget limit (e.g. 5000 or 2500.50).")],
    month: Annotated[
        str | None,
        typer.Option("--month", "-m", help="Month in YYYY-MM format (defaults to current month)."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Set or update a monthly spending budget for a category."""
    month_key = _validate_month(month)
    limit_cents = _parse_amount_cents(amount)
    cfg = _load_runtime_config(db_path=db)

    async def _run() -> None:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            await database.set_budget(
                month_key=month_key, category=category, limit_cents=limit_cents
            )

    asyncio.run(_run())
    console.print(
        f"[green]Budget set:[/] {category} for {month_key} -> "
        f"{_format_money(limit_cents, cfg.default_currency)}"
    )


@budget_app.command("list")
def budget_list(
    month: Annotated[
        str | None,
        typer.Option("--month", "-m", help="Month in YYYY-MM format (defaults to current month)."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """List configured budgets for a month."""
    month_key = _validate_month(month)
    cfg = _load_runtime_config(db_path=db)

    async def _run() -> dict[str, int]:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            return await database.list_budgets(month_key)

    budgets = asyncio.run(_run())
    if not budgets:
        console.print(f"[yellow]No budgets configured for {month_key}.[/]")
        return

    table = Table(title=f"Budgets ({month_key})", header_style="bold cyan")
    table.add_column("Category")
    table.add_column("Limit", justify="right")
    for cat, cents in budgets.items():
        table.add_row(cat, _format_money(cents, cfg.default_currency))
    console.print(table)


@rule_app.command("add")
def rule_add(
    pattern: Annotated[str, typer.Argument(help="Merchant substring or regex pattern.")],
    category: Annotated[str, typer.Argument(help="Target expense category.")],
    match_type: Annotated[
        str,
        typer.Option("--match-type", help="Match strategy: substring or regex."),
    ] = "substring",
    priority: Annotated[
        int,
        typer.Option("--priority", help="Lower number runs earlier (default 100)."),
    ] = 100,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Add or update a custom merchant categorization rule."""
    normalized_type = match_type.strip().lower()
    if normalized_type not in ("substring", "regex"):
        raise typer.BadParameter("match-type must be 'substring' or 'regex'.")
    cfg = _load_runtime_config(db_path=db)
    typed_match: MatchType = normalized_type  # type: ignore[assignment]

    async def _run() -> None:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            await database.upsert_rule(
                pattern=pattern,
                category=category,
                match_type=typed_match,
                priority=priority,
            )

    asyncio.run(_run())
    console.print(
        f"[green]Rule saved:[/] '{pattern}' ({typed_match}, priority={priority}) -> {category}"
    )


@rule_app.command("list")
def rule_list(
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """List custom merchant categorization rules."""
    cfg = _load_runtime_config(db_path=db)

    async def _run() -> list:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            return await database.list_rules()

    rules = asyncio.run(_run())
    if not rules:
        console.print("[yellow]No custom merchant rules configured.[/]")
        return

    table = Table(title="Merchant Rules", header_style="bold cyan")
    table.add_column("Priority", justify="right")
    table.add_column("Type")
    table.add_column("Pattern")
    table.add_column("Category")
    for r in rules:
        table.add_row(str(r.priority), r.match_type, r.pattern, r.category)
    console.print(table)


@app.command("export-csv")
def export_csv(
    out: Annotated[Path, typer.Argument(help="Output CSV file path.")],
    month: Annotated[
        str | None,
        typer.Option("--month", "-m", help="Optional YYYY-MM filter."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Export stored transactions to a CSV file."""
    month_key = _validate_month(month) if month is not None else None
    cfg = _load_runtime_config(db_path=db)

    async def _run() -> str:
        async with Database(cfg.database_path, default_currency=cfg.default_currency) as database:
            return await database.export_transactions_csv(month_key=month_key)

    csv_text = asyncio.run(_run())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(csv_text, encoding="utf-8")
    console.print(f"[green]Exported CSV to[/] {out}")


@app.command()
def serve(
    host: Annotated[
        str | None,
        typer.Option("--host", help="Bind host (defaults to WEB_HOST)."),
    ] = None,
    port: Annotated[
        int | None,
        typer.Option("--port", help="Bind port (defaults to WEB_PORT)."),
    ] = None,
    db: Annotated[
        Path | None,
        typer.Option("--db", help="Override SQLite database path."),
    ] = None,
) -> None:
    """Launch the FastAPI dark-mode Expense Analytics web dashboard."""
    from expense_tracker.web import create_app

    cfg = _load_runtime_config(db_path=db)
    bind_host = host or cfg.web_host
    bind_port = port or cfg.web_port
    console.print(f"[bold cyan]Starting web dashboard at[/] http://{bind_host}:{bind_port}")
    uvicorn.run(create_app(cfg), host=bind_host, port=bind_port)
