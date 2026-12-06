"""Headless dark-mode Matplotlib PNG chart generators."""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.figure import Figure

from expense_tracker.models import BudgetStatus

BG_FIG = "#0d1117"
BG_AXES = "#161b22"
BORDER_COLOR = "#30363d"
TEXT_PRIMARY = "#f0f6fc"
TEXT_MUTED = "#8b949e"

PALETTE: tuple[str, ...] = (
    "#58a6ff",
    "#3fb950",
    "#f78166",
    "#d2a8ff",
    "#ffa657",
    "#79c0ff",
    "#56d364",
    "#ff7b72",
    "#e3b341",
    "#a5d6ff",
)


def _format_money(cents: int, currency: str) -> str:
    return f"{currency} {cents / 100:,.2f}"


def _finalize_png(fig: Figure, out_path: Path | None) -> bytes:
    try:
        buf = io.BytesIO()
        fig.savefig(
            buf,
            format="png",
            dpi=150,
            facecolor=fig.get_facecolor(),
            edgecolor="none",
            bbox_inches="tight",
        )
        png_bytes = buf.getvalue()
        if out_path is not None:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(png_bytes)
        return png_bytes
    finally:
        plt.close(fig)


def _render_empty_chart(title: str, subtitle: str, out_path: Path | None) -> bytes:
    fig, ax = plt.subplots(figsize=(7.5, 4.5), facecolor=BG_FIG)
    ax.set_facecolor(BG_AXES)
    for spine in ax.spines.values():
        spine.set_color(BORDER_COLOR)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.text(
        0.5,
        0.56,
        title,
        ha="center",
        va="center",
        color=TEXT_PRIMARY,
        fontsize=13,
        fontweight="bold",
        transform=ax.transAxes,
    )
    ax.text(
        0.5,
        0.42,
        subtitle,
        ha="center",
        va="center",
        color=TEXT_MUTED,
        fontsize=10.5,
        transform=ax.transAxes,
    )
    return _finalize_png(fig, out_path)


def render_category_donut(
    totals: Mapping[str, int],
    month_key: str,
    currency: str,
    out_path: Path | None = None,
) -> bytes:
    """Render a dark-mode category breakdown donut chart as PNG bytes."""
    positive = [(cat, amt) for cat, amt in totals.items() if amt > 0]
    if not positive:
        return _render_empty_chart(
            f"Category Breakdown ({month_key})",
            "No debit expenses recorded for this month.",
            out_path,
        )

    positive.sort(key=lambda item: item[1], reverse=True)
    values = [item[1] / 100.0 for item in positive]
    total_cents = sum(item[1] for item in positive)
    colors = [PALETTE[idx % len(PALETTE)] for idx in range(len(positive))]

    fig, ax = plt.subplots(figsize=(8.2, 5.2), facecolor=BG_FIG)
    ax.set_facecolor(BG_FIG)

    wedges, _texts, autotexts = ax.pie(
        values,
        colors=colors,
        startangle=140,
        autopct=lambda pct: f"{pct:.1f}%" if pct >= 4.5 else "",
        pctdistance=0.78,
        wedgeprops={"width": 0.42, "edgecolor": BG_FIG, "linewidth": 2},
    )
    for autotext in autotexts:
        autotext.set_color(BG_FIG)
        autotext.set_fontsize(9)
        autotext.set_fontweight("bold")

    ax.text(
        0,
        0.06,
        "Total Spend",
        ha="center",
        va="center",
        color=TEXT_MUTED,
        fontsize=9.5,
    )
    ax.text(
        0,
        -0.08,
        _format_money(total_cents, currency),
        ha="center",
        va="center",
        color=TEXT_PRIMARY,
        fontsize=12.5,
        fontweight="bold",
    )

    legend_labels = [f"{cat} — {_format_money(amt, currency)}" for cat, amt in positive]
    legend = ax.legend(
        wedges,
        legend_labels,
        title="Categories",
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        frameon=True,
        facecolor=BG_AXES,
        edgecolor=BORDER_COLOR,
        labelcolor=TEXT_PRIMARY,
        fontsize=9,
    )
    legend.get_title().set_color(TEXT_MUTED)
    legend.get_title().set_fontsize(9)

    ax.set_title(
        f"Spending by Category — {month_key}",
        color=TEXT_PRIMARY,
        fontsize=13,
        fontweight="bold",
        pad=14,
    )
    return _finalize_png(fig, out_path)


def render_daily_spend_bar(
    daily_series: Sequence[tuple[str, int]],
    month_key: str,
    currency: str,
    out_path: Path | None = None,
) -> bytes:
    """Render daily spend bars with a 7-day rolling average line as PNG bytes."""
    if not daily_series:
        return _render_empty_chart(
            f"Daily Spend Trend ({month_key})",
            "No daily spending activity recorded for this month.",
            out_path,
        )

    dates = [item[0][-2:] for item in daily_series]
    amounts = [item[1] / 100.0 for item in daily_series]

    rolling_avg: list[float] = []
    for idx in range(len(amounts)):
        window_start = max(0, idx - 6)
        window = amounts[window_start : idx + 1]
        rolling_avg.append(sum(window) / len(window))

    fig, ax = plt.subplots(figsize=(8.6, 4.8), facecolor=BG_FIG)
    ax.set_facecolor(BG_AXES)
    for spine in ax.spines.values():
        spine.set_color(BORDER_COLOR)

    x_pos = list(range(len(dates)))
    ax.bar(x_pos, amounts, color="#58a6ff", alpha=0.85, width=0.62, label="Daily Spend")
    ax.plot(
        x_pos,
        rolling_avg,
        color="#ffa657",
        linewidth=2.2,
        marker="o",
        markersize=4,
        label="7-Day Rolling Avg",
    )

    ax.set_xticks(x_pos)
    ax.set_xticklabels(dates, color=TEXT_MUTED, fontsize=8.5)
    ax.tick_params(axis="y", colors=TEXT_MUTED, labelsize=9)
    ax.yaxis.grid(True, color=BORDER_COLOR, linestyle="--", linewidth=0.7, alpha=0.6)
    ax.set_axisbelow(True)

    ax.set_xlabel(f"Day of {month_key}", color=TEXT_MUTED, fontsize=9.5, labelpad=8)
    ax.set_ylabel(f"Amount ({currency})", color=TEXT_MUTED, fontsize=9.5, labelpad=8)
    ax.set_title(
        f"Daily Spend & 7-Day Rolling Average — {month_key}",
        color=TEXT_PRIMARY,
        fontsize=13,
        fontweight="bold",
        pad=12,
    )

    ax.legend(
        loc="upper right",
        frameon=True,
        facecolor=BG_FIG,
        edgecolor=BORDER_COLOR,
        labelcolor=TEXT_PRIMARY,
        fontsize=9,
    )
    return _finalize_png(fig, out_path)


def render_budget_vs_actual(
    rows: Sequence[BudgetStatus],
    month_key: str,
    currency: str,
    out_path: Path | None = None,
) -> bytes:
    """Render horizontal budget utilization bars (actual vs limit) as PNG bytes."""
    if not rows:
        return _render_empty_chart(
            f"Budget Utilization ({month_key})",
            "No monthly budgets configured. Use `expense-tracker budget set`.",
            out_path,
        )

    ordered = sorted(rows, key=lambda item: item.utilization_pct)
    categories = [row.category for row in ordered]
    limits = [row.limit_cents / 100.0 for row in ordered]
    spents = [row.spent_cents / 100.0 for row in ordered]
    pcts = [row.utilization_pct for row in ordered]

    fig_height = max(4.0, 1.4 + len(ordered) * 0.65)
    fig, ax = plt.subplots(figsize=(8.6, fig_height), facecolor=BG_FIG)
    ax.set_facecolor(BG_AXES)
    for spine in ax.spines.values():
        spine.set_color(BORDER_COLOR)

    y_pos = list(range(len(ordered)))
    ax.barh(y_pos, limits, color="#30363d", height=0.58, label="Budget Limit")

    bar_colors = [
        "#f85149" if pct > 100.0 else ("#d29922" if pct >= 80.0 else "#3fb950") for pct in pcts
    ]
    ax.barh(y_pos, spents, color=bar_colors, height=0.38, label="Actual Spend")

    max_x = max(max(limits), max(spents), 1.0) * 1.25
    ax.set_xlim(0, max_x)

    for idx, (row, pct) in enumerate(zip(ordered, pcts, strict=True)):
        anchor = max(row.limit_cents, row.spent_cents) / 100.0
        ax.text(
            anchor + max_x * 0.015,
            idx,
            f"{pct:.0f}% ({_format_money(row.spent_cents, currency)})",
            va="center",
            ha="left",
            color=TEXT_PRIMARY,
            fontsize=8.5,
        )

    ax.set_yticks(y_pos)
    ax.set_yticklabels(categories, color=TEXT_PRIMARY, fontsize=9.5)
    ax.tick_params(axis="x", colors=TEXT_MUTED, labelsize=9)
    ax.xaxis.grid(True, color=BORDER_COLOR, linestyle="--", linewidth=0.7, alpha=0.6)
    ax.set_axisbelow(True)

    ax.set_xlabel(f"Amount ({currency})", color=TEXT_MUTED, fontsize=9.5, labelpad=8)
    ax.set_title(
        f"Budget vs Actual Spend — {month_key}",
        color=TEXT_PRIMARY,
        fontsize=13,
        fontweight="bold",
        pad=12,
    )
    ax.legend(
        loc="lower right",
        frameon=True,
        facecolor=BG_FIG,
        edgecolor=BORDER_COLOR,
        labelcolor=TEXT_PRIMARY,
        fontsize=9,
    )
    return _finalize_png(fig, out_path)
