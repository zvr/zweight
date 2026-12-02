#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

"""Summarize timestamped weight measurements using only the standard library."""

from __future__ import annotations

import argparse
import math
import random
import stat
import statistics
from calendar import isleap, monthrange
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


INPUT_FIELD_COUNT = 2
LONG_GAP_DAYS = 30
RAPID_CHANGE_DAYS = 7
LARGE_CHANGE_KG = 2
ROBUST_PAIR_LIMIT = 20_000
MIN_TREND_DAYS = 5
MIN_TREND_SPAN = 14
MIN_ERROR_OBSERVATIONS = 3
MIN_SLOPE_OBSERVATIONS = 2
CHART_LEFT = 80


def finite_result(value: float) -> float:
    if not math.isfinite(value):
        msg = "Weight values exceed the supported numeric range for this calculation"
        raise ValueError(msg)
    return value


@dataclass(frozen=True)
class Measurement:
    timestamp: datetime
    weight: float


def read_measurements(lines: Iterable[str]) -> list[Measurement]:
    """Read whitespace-separated ISO timestamps and positive weights."""
    measurements = []
    timezone_aware = None
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != INPUT_FIELD_COUNT:
            msg = f"Line {line_number}: expected a timestamp and a weight"
            raise ValueError(msg)
        try:
            timestamp = datetime.fromisoformat(fields[0])
        except ValueError as error:
            msg = f"Line {line_number}: invalid ISO timestamp {fields[0]!r}"
            raise ValueError(msg) from error
        try:
            weight = float(fields[1])
        except ValueError as error:
            msg = f"Line {line_number}: invalid weight {fields[1]!r}"
            raise ValueError(msg) from error
        if not math.isfinite(weight) or weight <= 0:
            msg = f"Line {line_number}: weight must be finite and positive"
            raise ValueError(msg)
        aware = timestamp.utcoffset() is not None
        if timezone_aware is not None and timezone_aware != aware:
            msg = f"Line {line_number}: cannot mix timestamps with and without timezones"
            raise ValueError(msg)
        timezone_aware = aware
        if aware:
            timestamp = timestamp.astimezone(UTC)
        measurements.append(Measurement(timestamp, weight))
    if not measurements:
        msg = "No measurements found"
        raise ValueError(msg)
    return sorted(measurements, key=lambda measurement: measurement.timestamp)


def input_files(paths: list[Path]) -> list[Path]:
    """Expand immediate directory files and remove repeated file paths."""
    files = []
    seen: set[Path] = set()
    for path in paths:
        mode = path.stat().st_mode
        if stat.S_ISDIR(mode):
            candidates = sorted(child for child in path.iterdir() if stat.S_ISREG(child.stat().st_mode))
            if not candidates:
                msg = f"{path}: directory contains no input files"
                raise ValueError(msg)
        elif stat.S_ISREG(mode):
            candidates = [path]
        else:
            msg = f"{path}: expected a regular file or directory"
            raise ValueError(msg)
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved not in seen and not any(candidate.samefile(existing) for existing in files):
                files.append(candidate)
                seen.add(resolved)
    if not files:
        msg = "No input files supplied"
        raise ValueError(msg)
    return files


def read_input_files(files: list[Path]) -> list[Measurement]:
    measurements = []
    timezone_aware = None
    for path in files:
        try:
            with path.open(encoding="utf-8") as source:
                items = read_measurements(source)
        except ValueError as error:
            msg = f"{path}: {error}"
            raise ValueError(msg) from error
        aware = items[0].timestamp.utcoffset() is not None
        if timezone_aware is not None and timezone_aware != aware:
            msg = f"{path}: cannot mix timestamps with and without timezones across input files"
            raise ValueError(msg)
        timezone_aware = aware
        measurements.extend(items)
    if not measurements:
        msg = "No measurements found"
        raise ValueError(msg)
    return sorted(measurements, key=lambda item: item.timestamp)


def weekly_trend(measurements: list[Measurement]) -> float | None:
    """Return the least-squares slope per week, or None without a time span."""
    if not measurements:
        return None
    origin = measurements[0].timestamp
    weeks = [(item.timestamp - origin).total_seconds() / (7 * 86400) for item in measurements]
    mean_time = statistics.mean(weeks)
    mean_weight = statistics.mean(item.weight for item in measurements)
    variance = sum((week - mean_time) ** 2 for week in weeks)
    if variance == 0:
        return None
    return finite_result(
        sum((week - mean_time) * (item.weight - mean_weight) for week, item in zip(weeks, measurements, strict=True))
        / variance
    )


def trend_standard_error(measurements: list[Measurement]) -> float | None:
    slope = weekly_trend(measurements)
    if slope is None or len(measurements) < MIN_ERROR_OBSERVATIONS:
        return None
    origin = measurements[0].timestamp
    weeks = [(item.timestamp - origin).total_seconds() / (7 * 86400) for item in measurements]
    mean_time = statistics.mean(weeks)
    mean_weight = statistics.mean(item.weight for item in measurements)
    residuals = [
        item.weight - mean_weight - slope * (week - mean_time) for week, item in zip(weeks, measurements, strict=True)
    ]
    scale = max(map(abs, residuals))
    if scale == 0:
        return 0.0
    spread = sum((week - mean_time) ** 2 for week in weeks)
    return finite_result(
        scale * math.sqrt(sum((residual / scale) ** 2 for residual in residuals) / (len(measurements) - 2) / spread)
    )


def filter_measurements(
    measurements: list[Measurement], since: date | None = None, until: date | None = None
) -> list[Measurement]:
    if since is not None and until is not None and since > until:
        msg = "--since must be on or before --until"
        raise ValueError(msg)
    selected = [
        item
        for item in measurements
        if (since is None or item.timestamp.date() >= since) and (until is None or item.timestamp.date() <= until)
    ]
    if not selected:
        msg = "No measurements found in the selected date range"
        raise ValueError(msg)
    return sorted(selected, key=lambda item: item.timestamp)


def daily_averages(measurements: list[Measurement]) -> list[Measurement]:
    grouped: dict[date, list[float]] = {}
    for item in measurements:
        grouped.setdefault(item.timestamp.date(), []).append(item.weight)
    tz = measurements[0].timestamp.tzinfo if measurements else None
    return [
        Measurement(datetime.combine(day, datetime.min.time(), tzinfo=tz), statistics.mean(weights))
        for day, weights in sorted(grouped.items())
    ]


def rolling_averages(measurements: list[Measurement], days: int) -> list[Measurement]:
    """Average observed daily means in [day - (days - 1), day]."""
    if days <= 0:
        msg = "Rolling window must be positive"
        raise ValueError(msg)
    daily = daily_averages(measurements)
    result = []
    start = 0
    for index, item in enumerate(daily):
        cutoff = item.timestamp.date().toordinal() - days + 1
        while daily[start].timestamp.date().toordinal() < cutoff:
            start += 1
        result.append(Measurement(item.timestamp, statistics.mean(entry.weight for entry in daily[start : index + 1])))
    return result


def monthly_comparison(measurements: list[Measurement]) -> list[str]:
    grouped: dict[tuple[int, int], list[Measurement]] = {}
    for item in measurements:
        grouped.setdefault((item.timestamp.year, item.timestamp.month), []).append(item)
    means = {month: statistics.mean(item.weight for item in daily_averages(items)) for month, items in grouped.items()}
    lines = [
        "Monthly comparison (daily-weighted means, selected data):",
        "Month | Readings | Days | Mean (kg) | Change vs previous month (kg)",
    ]
    for (year, month), items in sorted(grouped.items()):
        previous = (year - 1, 12) if month == 1 else (year, month - 1)
        change = f"{means[year, month] - means[previous]:+.2f}" if previous in means else "unavailable"
        lines.append(
            f"{year:04d}-{month:02d} | {len(items)} | {len(daily_averages(items))} | "
            f"{means[year, month]:.2f} | {change}"
        )
    return lines


def robust_method(day_count: int) -> str:
    pairs = day_count * (day_count - 1) // 2
    if pairs > ROBUST_PAIR_LIMIT:
        return f"sampled approximation: {ROBUST_PAIR_LIMIT} uniform pair draws, seed 0"
    return f"exact: {pairs} pairs"


def robust_weekly_trend(measurements: list[Measurement]) -> float | None:
    """Median daily pair slope; large histories use bounded, reproducible sampling."""
    daily = daily_averages(measurements)
    if len(daily) < MIN_SLOPE_OBSERVATIONS:
        return None
    pair_count = len(daily) * (len(daily) - 1) // 2
    if pair_count <= ROBUST_PAIR_LIMIT:
        pairs = ((first, last) for index, first in enumerate(daily) for last in daily[index + 1 :])
    else:
        # Reproducible statistical sampling, not cryptographic randomness.
        generator = random.Random(0)  # ruff: ignore[suspicious-non-cryptographic-random-usage]
        pairs = (
            tuple(daily[index] for index in sorted(generator.sample(range(len(daily)), 2)))
            for _ in range(ROBUST_PAIR_LIMIT)
        )
    slopes = [
        finite_result((last.weight - first.weight) / (last.timestamp.date() - first.timestamp.date()).days * 7)
        for first, last in pairs
    ]
    return statistics.median(slopes)


def seasonal_comparison(measurements: list[Measurement]) -> list[str]:
    daily = daily_averages(measurements)
    years: dict[int, list[Measurement]] = {}
    months: dict[tuple[int, int], list[Measurement]] = {}
    for item in daily:
        years.setdefault(item.timestamp.year, []).append(item)
        months.setdefault((item.timestamp.year, item.timestamp.month), []).append(item)
    means = {year: statistics.mean(item.weight for item in items) for year, items in years.items()}
    month_means = {month: statistics.mean(item.weight for item in items) for month, items in months.items()}
    lines = [
        "Yearly comparison (daily-weighted, available data; coverage is not completeness):",
        "Year | Measured days | Calendar days | Coverage | Months observed | Mean (kg) | Change vs prior year (kg)",
    ]
    for year, items in sorted(years.items()):
        days = 366 if isleap(year) else 365
        change = f"{means[year] - means[year - 1]:+.2f}" if year - 1 in means else "unavailable"
        lines.append(
            f"{year:04d} | {len(items)} | {days} | {len(items) / days * 100:.1f}% | "
            f"{len({item.timestamp.month for item in items})} | {means[year]:.2f} | {change}"
        )
    lines.extend([
        "",
        "Same-month comparison across years (daily-weighted, available data):",
        "Month | Measured days | Calendar days | Coverage | Mean (kg) | Change vs same month prior year (kg)",
    ])
    for (year, month), items in sorted(months.items()):
        days = monthrange(year, month)[1]
        previous = (year - 1, month)
        change = (
            f"{month_means[year, month] - month_means[previous]:+.2f}" if previous in month_means else "unavailable"
        )
        lines.append(
            f"{year:04d}-{month:02d} | {len(items)} | {days} | {len(items) / days * 100:.1f}% | "
            f"{month_means[year, month]:.2f} | {change}"
        )
    return lines


def quality_report(measurements: list[Measurement]) -> list[str]:
    if not measurements:
        msg = "No measurements found"
        raise ValueError(msg)
    raw = sorted(measurements, key=lambda item: item.timestamp)
    daily = daily_averages(raw)
    span = (daily[-1].timestamp.date() - daily[0].timestamp.date()).days + 1
    intervals = [(last.timestamp - first.timestamp).total_seconds() / 86400 for first, last in pairwise(raw)]
    lines = [
        "Measurement consistency:",
        f"Measured days: {len(daily)} / {span} ({len(daily) / span * 100:.1f}% of recorded date span)",
    ]
    if intervals:
        lines.extend([
            f"Median reading interval: {statistics.median(intervals):.2f} days",
            f"Longest reading interval: {max(intervals):.2f} days",
        ])
    else:
        lines.append("Reading intervals: unavailable (need two readings)")
    lines.append("Data-quality warnings (readings retained):")
    duplicates = sum(count - 1 for count in Counter(raw).values())
    repeated_times = sum(count - 1 for count in Counter(item.timestamp for item in raw).values())
    warnings = []
    if duplicates:
        warnings.append(f"Exact duplicate readings: {duplicates} extra copies")
    if repeated_times:
        warnings.append(f"Repeated timestamps: {repeated_times} extra readings (including exact duplicates)")
    for first, last in pairwise(daily):
        days = (last.timestamp.date() - first.timestamp.date()).days
        change = last.weight - first.weight
        period = f"{first.timestamp.date()} to {last.timestamp.date()}"
        if days > LONG_GAP_DAYS:
            warnings.append(f"Long gap: {period} ({days} days between measured dates)")
        if days <= RAPID_CHANGE_DAYS and abs(change) >= LARGE_CHANGE_KG:
            warnings.append(f"Large daily-average change: {period} ({change:+.2f} kg over {days} days)")
    lines.extend(warnings or ["None detected with the configured rules."])
    return lines


def trend_comparison(measurements: list[Measurement], *, robust: bool = False) -> list[str]:
    if not measurements:
        msg = "No measurements found"
        raise ValueError(msg)
    raw = sorted(measurements, key=lambda item: item.timestamp)
    lines = [
        "Recent trend comparison (daily averages, windows ending at latest reading):",
        "Window | Measured days | Linear (kg/week)" + (" | Theil-Sen (kg/week)" if robust else ""),
    ]

    def slope_text(value: float | None) -> str:
        return "unavailable" if value is None else f"{value:+.3f}"

    for days in (30, 90, 365):
        cutoff = raw[-1].timestamp.date().toordinal() - days + 1
        selected = [item for item in raw if item.timestamp.date().toordinal() >= cutoff]
        daily = daily_averages(selected)
        row = f"{days} days | {len(daily)} | {slope_text(weekly_trend(daily))}"
        if robust:
            row += f" | {slope_text(robust_weekly_trend(selected))}"
        lines.append(row)
    if robust:
        lines.append(
            f"Overall Theil-Sen trend (daily averages): {slope_text(robust_weekly_trend(raw))} kg/week "
            f"({robust_method(len(daily_averages(raw)))})"
        )
    lines.extend([
        "",
        "Trend support and uncertainty (daily means; standard error is model-based, not a forecast):",
        "Window | Measured days | Actual span (days) | Slope standard error (kg/week) | Support"
        + (" | Robust method" if robust else ""),
    ])
    for days in (30, 90, 365):
        cutoff = raw[-1].timestamp.date().toordinal() - days + 1
        daily = daily_averages([item for item in raw if item.timestamp.date().toordinal() >= cutoff])
        span = (daily[-1].timestamp.date() - daily[0].timestamp.date()).days
        support = (
            "limited: fewer than 5 measured days or span under 14 days"
            if (len(daily) < MIN_TREND_DAYS or span < MIN_TREND_SPAN)
            else "descriptive only"
        )
        row = f"{days} days | {len(daily)} | {span} | {slope_text(trend_standard_error(daily))} | {support}"
        if robust:
            row += f" | {robust_method(len(daily))}"
        lines.append(row)
    return lines


def validate_options(windows: tuple[int, ...], target: float | None) -> None:
    if not windows or any(window <= 0 for window in windows):
        msg = "Rolling windows must be positive integers"
        raise ValueError(msg)
    if len(set(windows)) != len(windows):
        msg = "Rolling windows must be distinct"
        raise ValueError(msg)
    if target is not None and (not math.isfinite(target) or target <= 0):
        msg = "Target weight must be finite and positive"
        raise ValueError(msg)


def chart_measurements(measurements: list[Measurement], days: int | None) -> list[Measurement]:
    if days is not None:
        if days <= 0:
            msg = "Chart days must be positive"
            raise ValueError(msg)
        if measurements:
            latest = max(item.timestamp.date().toordinal() for item in measurements)
            measurements = [item for item in measurements if item.timestamp.date().toordinal() > latest - days]
    if not measurements:
        msg = "No measurements found"
        raise ValueError(msg)
    return sorted(measurements, key=lambda item: item.timestamp)


def monthly_chart_points(
    measurements: list[Measurement], x: Callable[[datetime], float], y: Callable[[float], float]
) -> list[str]:
    grouped: dict[tuple[int, int], list[Measurement]] = {}
    for item in daily_averages(measurements):
        grouped.setdefault((item.timestamp.year, item.timestamp.month), []).append(item)
    parts = []
    for items in grouped.values():
        mean = statistics.mean(item.weight for item in items)
        position = x(items[0].timestamp)
        if position >= CHART_LEFT:
            parts.append(
                f'<circle data-month="{items[0].timestamp:%Y-%m}" cx="{position:.2f}" '
                f'cy="{y(mean):.2f}" r="5" fill="#009e73"><title>Monthly daily-weighted mean: '
                f"{mean:.2f} kg ({len(items)} measured days)</title></circle>"
            )
    return parts


def chart_series(
    measurements: list[Measurement], windows: tuple[int, ...], first: datetime
) -> dict[int, list[Measurement]]:
    return {
        days: [item for item in rolling_averages(measurements, days) if item.timestamp >= first] for days in windows
    }


def chart_limits(weights: list[float]) -> tuple[float, float]:
    low, high = min(weights), max(weights)
    padding = max((high - low) * 0.1, math.ulp(high) * 8, 0.5)
    low, high = finite_result(low - padding), finite_result(high + padding)
    finite_result(high - low)
    return low, high


def format_chart(
    measurements: list[Measurement],
    *,
    windows: tuple[int, ...] = (7, 30),
    monthly: bool = False,
    target: float | None = None,
    chart_days: int | None = None,
) -> str:
    """Render a standalone SVG without external assets."""
    validate_options(windows, target)
    history = measurements
    measurements = chart_measurements(history, chart_days)
    first = measurements[0].timestamp.replace(hour=0, minute=0, second=0, microsecond=0)
    series = chart_series(history, windows, first)
    span = (measurements[-1].timestamp - first).total_seconds()
    weights = [item.weight for item in measurements] + [item.weight for entries in series.values() for item in entries]
    if target is not None:
        weights.append(target)
    low, high = chart_limits(weights)
    left, top, width, height = 80, 70, 840, 380
    svg_height = 550 + 25 * len(windows)

    def x(timestamp: datetime) -> float:
        return left + width * ((timestamp - first).total_seconds() / span if span else 0.5)

    def y(weight: float) -> float:
        return top + height * (high - weight) / (high - low)

    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="{svg_height}" '
            f'viewBox="0 0 1000 {svg_height}" role="img" aria-labelledby="title description">'
        ),
        '<title id="title">Weight measurements and rolling averages</title>',
        (
            '<desc id="description">Weight in kilograms versus date. Points are individual readings; '
            "lines show calendar rolling averages of daily means.</desc>"
        ),
        f'<rect width="1000" height="{svg_height}" fill="white"/>',
        '<g font-family="sans-serif" font-size="14" fill="#222">',
        '<text x="80" y="30" font-size="20">Weight measurements and rolling averages</text>',
        '<text x="12" y="60">kg</text>',
    ]
    for index in range(6):
        weight = low + (high - low) * index / 5
        position = y(weight)
        parts.extend([
            f'<line x1="{left}" y1="{position:.2f}" x2="{left + width}" y2="{position:.2f}" stroke="#ddd"/>',
            f'<text x="70" y="{position + 5:.2f}" text-anchor="end">{weight:.1f}</text>',
        ])
    for index in range(5 if span else 1):
        timestamp = first + (measurements[-1].timestamp - first) * index / 4 if span else first
        parts.append(f'<text x="{x(timestamp):.2f}" y="480" text-anchor="middle">{timestamp.date().isoformat()}</text>')
    parts.extend(
        f'<circle cx="{x(item.timestamp):.2f}" cy="{y(item.weight):.2f}" r="3" fill="#666" opacity="0.6">'
        f"<title>{escape(item.timestamp.isoformat())}: {item.weight:.2f} kg</title></circle>"
        for item in measurements
    )
    colors = ("#0072b2", "#d55e00", "#009e73", "#cc79a7", "#332288")
    for index, days in enumerate(windows):
        color = colors[index % len(colors)]
        points = " ".join(f"{x(item.timestamp):.2f},{y(item.weight):.2f}" for item in series[days])
        parts.append(
            f'<polyline data-window="{days}" points="{points}" fill="none" stroke="{color}" stroke-width="2"/>'
        )
        parts.extend(
            f'<circle data-date="{item.timestamp.date()}" data-average="{item.weight}" data-window="{days}" '
            f'cx="{x(item.timestamp):.2f}" cy="{y(item.weight):.2f}" r="2" fill="{color}"><title>'
            f"{days}-day mean: {item.weight:.2f} kg</title></circle>"
            for item in series[days]
        )
        parts.append(f'<text x="80" y="{550 + index * 25}" fill="{color}">{days}-day daily mean</text>')
    if monthly:
        parts.extend(monthly_chart_points(measurements, x, y))
    if target is not None:
        parts.append(
            f'<line data-target="{target}" x1="{left}" x2="{left + width}" '
            f'y1="{y(target):.2f}" y2="{y(target):.2f}" stroke="#332288" stroke-dasharray="8 4"/>'
        )
    parts.extend([
        '<text x="80" y="520" fill="#666">Points: readings</text>',
        '<text x="300" y="520" fill="#009e73">' + ("Large points: monthly means" if monthly else "") + "</text>",
        '<text x="640" y="520" fill="#332288">'
        + (f"Target: {target:.2f} kg" if target is not None else "")
        + "</text>",
        "</g></svg>",
    ])
    return "\n".join(parts)


# Preserve the public keyword-based chart API rather than require an options wrapper.
def write_chart(  # ruff: ignore[too-many-arguments]
    measurements: list[Measurement],
    path: Path,
    *,
    windows: tuple[int, ...] = (7, 30),
    monthly: bool = False,
    target: float | None = None,
    chart_days: int | None = None,
) -> None:
    path.write_text(
        format_chart(measurements, windows=windows, monthly=monthly, target=target, chart_days=chart_days),
        encoding="utf-8",
    )


def html_table(rows: list[list[str]]) -> str:
    header = "".join(f'<th scope="col">{escape(cell)}</th>' for cell in rows[0])
    body = "".join("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows[1:])
    return f'<div class="table-scroll"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'


def html_report_block(lines: list[str]) -> str:
    parts = []
    rows = []
    for line in lines:
        if " | " in line:
            rows.append([cell.strip() for cell in line.split(" | ")])
        else:
            if rows:
                parts.append(html_table(rows))
                rows = []
            parts.append(f"<p>{escape(line)}</p>")
    if rows:
        parts.append(html_table(rows))
    return "".join(parts)


def html_report_sections(report: str) -> tuple[str, str]:
    navigation = []
    sections = []
    for index, block in enumerate(report.split("\n\n")):
        lines = block.splitlines()
        if not lines:
            continue
        title = "Summary" if index == 0 else lines.pop(0).rstrip(":")
        navigation.append(f'<a href="#section-{index}">{escape(title)}</a>')
        if index == 0 and all(": " in line for line in lines):
            content = html_table([["Statistic", "Value"], *[line.split(": ", 1) for line in lines]])
        else:
            content = html_report_block(lines)
        sections.append(f'<section id="section-{index}"><h2>{escape(title)}</h2>{content}</section>')
    return " | ".join(navigation), "".join(sections)


# Keep chart options consistent with write_chart for existing callers.
def write_html(  # ruff: ignore[too-many-arguments]
    measurements: list[Measurement],
    report: str,
    path: Path,
    *,
    windows: tuple[int, ...] = (7, 30),
    monthly: bool = False,
    target: float | None = None,
    recent_days: int = 90,
) -> None:
    full = format_chart(measurements, windows=windows, monthly=monthly, target=target)
    recent = format_chart(measurements, windows=windows, monthly=monthly, target=target, chart_days=recent_days)
    recent = recent.replace('id="title"', 'id="recent-title"').replace('id="description"', 'id="recent-description"')
    recent = recent.replace('aria-labelledby="title description"', 'aria-labelledby="recent-title recent-description"')
    navigation, sections = html_report_sections(report)
    path.write_text(
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Weight report</title><style>body{font-family:system-ui;max-width:1100px;margin:2rem auto;padding:1rem}"
        "svg{width:100%;height:auto}p,td,th{overflow-wrap:anywhere}nav{line-height:2}section{margin-top:2rem}"
        ".table-scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:1rem 0}"
        "th,td{border:1px solid #ccc;padding:.5rem;text-align:left}thead{background:#eee}"
        "@media print{body{max-width:none;margin:0;padding:0;font-size:10pt}nav{display:none}"
        ".table-scroll{overflow:visible}thead{display:table-header-group}tr{break-inside:avoid}"
        "svg{max-height:90vh}h2{break-after:avoid}}</style></head><body>"
        "<h1>Weight report</h1><p>Descriptive statistics, not medical advice or predictions.</p>"
        '<nav aria-label="Report sections"><a href="#history">History</a> | '
        f'<a href="#recent">Recent chart</a> | {navigation}</nav>'
        f'<section id="history"><h2>Selected history</h2>{full}</section>'
        f'<section id="recent"><h2>Latest {recent_days} days</h2>{recent}</section>'
        f"{sections}</body></html>",
        encoding="utf-8",
    )


def format_report(
    measurements: list[Measurement],
    *,
    daily: bool = False,
    windows: tuple[int, ...] = (7, 30),
    robust: bool = False,
    target: float | None = None,
) -> str:
    if not measurements:
        msg = "No measurements found"
        raise ValueError(msg)
    validate_options(windows, target)
    raw = sorted(measurements, key=lambda item: item.timestamp)
    measurements = daily_averages(raw) if daily else raw
    first, last = measurements[0], measurements[-1]
    weights = [item.weight for item in measurements]
    change = last.weight - first.weight
    elapsed_days = (last.timestamp - first.timestamp).total_seconds() / 86400
    recent = [item for item in measurements if (last.timestamp - item.timestamp).total_seconds() <= 30 * 86400]

    def trend_text(items: list[Measurement]) -> str:
        slope = weekly_trend(items)
        if slope is None:
            return "unavailable (need measurements at different times)"
        return f"{slope:+.3f} kg/week"

    lines = [
        f"Measurements: {len(measurements)}",
        f"Statistics basis: {'daily averages' if daily else 'individual readings'} ({len(raw)} readings)",
        f"Period: {first.timestamp.isoformat()} to {last.timestamp.isoformat()}",
        f"Elapsed time: {elapsed_days:.2f} days",
        f"First weight: {first.weight:.2f} kg",
        f"Latest weight: {last.weight:.2f} kg",
        f"Minimum: {min(weights):.2f} kg",
        f"Maximum: {max(weights):.2f} kg",
        f"Mean: {statistics.mean(weights):.2f} kg",
        f"Median: {statistics.median(weights):.2f} kg",
        f"Standard deviation (population): {finite_result(statistics.pstdev(weights)):.2f} kg",
        f"Overall change: {change:+.2f} kg ({finite_result(change / first.weight * 100):+.2f}%)",
        f"Overall linear trend: {trend_text(measurements)}",
        f"Last 30 days: {len(recent)} measurements, mean {statistics.mean(item.weight for item in recent):.2f} kg",
        f"Last 30 days linear trend: {trend_text(recent)}",
    ]
    for days in windows:
        average = rolling_averages(raw, days)[-1]
        lines.append(f"Latest {days}-day rolling average (daily-weighted): {average.weight:.2f} kg")
    if target is not None:
        difference = last.weight - target
        position = "above" if difference > 0 else "below" if difference < 0 else "at"
        lines.extend([
            f"Target weight: {target:.2f} kg",
            f"Distance from target: {abs(difference):.2f} kg ({position} target; summary basis)",
        ])
    lines.extend([
        "",
        *trend_comparison(raw, robust=robust),
        "",
        *monthly_comparison(raw),
        "",
        *seasonal_comparison(raw),
        "",
        *quality_report(raw),
    ])
    return "\n".join(lines)


def parse_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        msg = "expected a date in YYYY-MM-DD format"
        raise argparse.ArgumentTypeError(msg) from error
    if parsed.isoformat() != value:
        msg = "expected a date in YYYY-MM-DD format"
        raise argparse.ArgumentTypeError(msg)
    return parsed


def positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        msg = "expected a positive integer"
        raise argparse.ArgumentTypeError(msg) from error
    if parsed <= 0:
        msg = "expected a positive integer"
        raise argparse.ArgumentTypeError(msg)
    return parsed


def positive_weight(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        msg = "expected a finite positive weight in kg"
        raise argparse.ArgumentTypeError(msg) from error
    if not math.isfinite(parsed) or parsed <= 0:
        msg = "expected a finite positive weight in kg"
        raise argparse.ArgumentTypeError(msg)
    return parsed


def validate_outputs(outputs: list[Path], inputs: list[Path]) -> None:
    checked = list(inputs)
    for output in outputs:
        if any(
            output.resolve() == path.resolve() or (output.exists() and path.exists() and output.samefile(path))
            for path in checked
        ):
            msg = f"{output}: output must not overwrite an input file or another output"
            raise ValueError(msg)
        checked.append(output)


def run_analysis(args: argparse.Namespace) -> str:
    windows = tuple(args.windows)
    validate_options(windows, args.target)
    files = input_files(args.inputs)
    validate_outputs([path for path in (args.chart, args.html) if path is not None], files)
    measurements = filter_measurements(read_input_files(files), args.since, args.until)
    report = format_report(measurements, daily=args.daily, windows=windows, robust=args.robust, target=args.target)
    if args.chart is not None:
        write_chart(
            measurements,
            args.chart,
            windows=windows,
            monthly=args.monthly_overlay,
            target=args.target,
            chart_days=args.chart_days,
        )
    if args.html is not None:
        write_html(
            measurements,
            report,
            args.html,
            windows=windows,
            monthly=args.monthly_overlay,
            target=args.target,
            recent_days=args.chart_days or 90,
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="input files or directories containing weight data in kg")
    parser.add_argument("--since", type=parse_date, help="first included date (YYYY-MM-DD)")
    parser.add_argument("--until", type=parse_date, help="last included date (YYYY-MM-DD)")
    parser.add_argument("--daily", action="store_true", help="calculate summary statistics from daily averages")
    parser.add_argument("--chart", type=Path, help="write readings and rolling averages to an SVG file")
    parser.add_argument("--html", type=Path, help="write a standalone HTML report with history and recent charts")
    parser.add_argument("--windows", nargs="+", type=positive_integer, default=[7, 30], help="rolling windows in days")
    parser.add_argument("--monthly-overlay", action="store_true", help="show monthly daily-weighted means on charts")
    parser.add_argument(
        "--chart-days", type=positive_integer, help="zoom SVG to latest N days; HTML recent view defaults to 90"
    )
    parser.add_argument("--target", type=positive_weight, help="optional target weight in kg (no completion forecast)")
    parser.add_argument("--robust", action="store_true", help="also compute Theil-Sen trends on daily averages")
    args = parser.parse_args()
    try:
        report = run_analysis(args)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    except OverflowError as error:
        parser.error(f"Weight values exceed the supported numeric range: {error}")
    print(report)
    if args.chart is not None:
        print(f"Chart written to {args.chart}")
    if args.html is not None:
        print(f"HTML report written to {args.html}")


if __name__ == "__main__":
    main()
