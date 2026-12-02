#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

"""Summarize timestamped weight measurements using only the standard library."""

import argparse
import math
import stat
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape


@dataclass(frozen=True)
class Measurement:
    timestamp: datetime
    weight: float


def read_measurements(lines: Iterable[str]) -> list[Measurement]:
    """Read whitespace-separated ISO timestamps and positive weights."""
    measurements = []
    timezone_aware = None
    for line_number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 2:
            raise ValueError(f"Line {line_number}: expected a timestamp and a weight")
        try:
            timestamp = datetime.fromisoformat(fields[0])
        except ValueError as error:
            raise ValueError(f"Line {line_number}: invalid ISO timestamp {fields[0]!r}") from error
        try:
            weight = float(fields[1])
        except ValueError as error:
            raise ValueError(f"Line {line_number}: invalid weight {fields[1]!r}") from error
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"Line {line_number}: weight must be finite and positive")
        aware = timestamp.utcoffset() is not None
        if timezone_aware is not None and timezone_aware != aware:
            raise ValueError(f"Line {line_number}: cannot mix timestamps with and without timezones")
        timezone_aware = aware
        if aware:
            timestamp = timestamp.astimezone(UTC)
        measurements.append(Measurement(timestamp, weight))
    if not measurements:
        raise ValueError("No measurements found")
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
                raise ValueError(f"{path}: directory contains no input files")
        elif stat.S_ISREG(mode):
            candidates = [path]
        else:
            raise ValueError(f"{path}: expected a regular file or directory")
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved not in seen:
                files.append(candidate)
                seen.add(resolved)
    if not files:
        raise ValueError("No input files supplied")
    return files


def read_input_files(files: list[Path]) -> list[Measurement]:
    measurements = []
    timezone_aware = None
    for path in files:
        try:
            with path.open(encoding="utf-8") as source:
                items = read_measurements(source)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        aware = items[0].timestamp.utcoffset() is not None
        if timezone_aware is not None and timezone_aware != aware:
            raise ValueError(f"{path}: cannot mix timestamps with and without timezones across input files")
        timezone_aware = aware
        measurements.extend(items)
    if not measurements:
        raise ValueError("No measurements found")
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
    return sum((week - mean_time) * (item.weight - mean_weight) for week, item in zip(weeks, measurements)) / variance


def filter_measurements(
    measurements: list[Measurement], since: date | None = None, until: date | None = None
) -> list[Measurement]:
    if since is not None and until is not None and since > until:
        raise ValueError("--since must be on or before --until")
    selected = [
        item
        for item in measurements
        if (since is None or item.timestamp.date() >= since) and (until is None or item.timestamp.date() <= until)
    ]
    if not selected:
        raise ValueError("No measurements found in the selected date range")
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
        raise ValueError("Rolling window must be positive")
    daily = daily_averages(measurements)
    result = []
    start = 0
    for index, item in enumerate(daily):
        cutoff = item.timestamp.date() - timedelta(days=days - 1)
        while daily[start].timestamp.date() < cutoff:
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


def write_chart(measurements: list[Measurement], path: Path) -> None:
    """Write a standalone SVG containing readings and calendar rolling means."""
    if not measurements:
        raise ValueError("No measurements found")
    measurements = sorted(measurements, key=lambda item: item.timestamp)
    first = measurements[0].timestamp.replace(hour=0, minute=0, second=0, microsecond=0)
    last = measurements[-1].timestamp
    span = (last - first).total_seconds()
    low, high = min(item.weight for item in measurements), max(item.weight for item in measurements)
    padding = max((high - low) * 0.1, 0.5)
    low, high = low - padding, high + padding
    left, top, width, height = 80, 70, 840, 380

    def x(timestamp: datetime) -> float:
        return left + width * ((timestamp - first).total_seconds() / span if span else 0.5)

    def y(weight: float) -> float:
        return top + height * (high - weight) / (high - low)

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="560" viewBox="0 0 1000 560" '
        'role="img" aria-labelledby="title description">',
        '<title id="title">Weight measurements and rolling averages</title>',
        '<desc id="description">Weight in kilograms versus date. Points are individual readings; '
        "lines show 7-day and 30-day averages of daily means.</desc>",
        '<rect width="1000" height="560" fill="white"/>',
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
        timestamp = first + (last - first) * index / 4 if span else first
        parts.append(f'<text x="{x(timestamp):.2f}" y="480" text-anchor="middle">{timestamp.date().isoformat()}</text>')
    for item in measurements:
        parts.append(
            f'<circle cx="{x(item.timestamp):.2f}" cy="{y(item.weight):.2f}" r="3" fill="#666" opacity="0.6">'
            f"<title>{escape(item.timestamp.isoformat())}: {item.weight:.2f} kg</title></circle>"
        )
    for days, color in [(7, "#0072b2"), (30, "#d55e00")]:
        series = rolling_averages(measurements, days)
        points = " ".join(f"{x(item.timestamp):.2f},{y(item.weight):.2f}" for item in series)
        parts.append(
            f'<polyline data-window="{days}" points="{points}" fill="none" stroke="{color}" stroke-width="2"/>'
        )
        for item in series:
            parts.append(f'<circle cx="{x(item.timestamp):.2f}" cy="{y(item.weight):.2f}" r="2" fill="{color}"/>')
    parts.extend([
        '<text x="80" y="520" fill="#666">Points: readings</text>',
        '<text x="300" y="520" fill="#0072b2">7-day daily mean</text>',
        '<text x="550" y="520" fill="#d55e00">30-day daily mean</text>',
        "</g></svg>",
    ])
    path.write_text("\n".join(parts), encoding="utf-8")


def format_report(measurements: list[Measurement], *, daily: bool = False) -> str:
    if not measurements:
        raise ValueError("No measurements found")
    raw = sorted(measurements, key=lambda item: item.timestamp)
    measurements = daily_averages(raw) if daily else raw
    first, last = measurements[0], measurements[-1]
    weights = [item.weight for item in measurements]
    change = last.weight - first.weight
    elapsed_days = (last.timestamp - first.timestamp).total_seconds() / 86400
    recent = [item for item in measurements if item.timestamp >= last.timestamp - timedelta(days=30)]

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
        f"Standard deviation (population): {statistics.pstdev(weights):.2f} kg",
        f"Overall change: {change:+.2f} kg ({change / first.weight * 100:+.2f}%)",
        f"Overall linear trend: {trend_text(measurements)}",
        f"Last 30 days: {len(recent)} measurements, mean {statistics.mean(item.weight for item in recent):.2f} kg",
        f"Last 30 days linear trend: {trend_text(recent)}",
    ]
    for days in (7, 30):
        average = rolling_averages(raw, days)[-1]
        lines.append(f"Latest {days}-day rolling average (daily-weighted): {average.weight:.2f} kg")
    lines.extend(["", *monthly_comparison(raw)])
    return "\n".join(lines)


def parse_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("not YYYY-MM-DD")
        return parsed
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a date in YYYY-MM-DD format") from error


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="input files or directories containing weight data in kg")
    parser.add_argument("--since", type=parse_date, help="first included date (YYYY-MM-DD)")
    parser.add_argument("--until", type=parse_date, help="last included date (YYYY-MM-DD)")
    parser.add_argument("--daily", action="store_true", help="calculate summary statistics from daily averages")
    parser.add_argument("--chart", type=Path, help="write readings and rolling averages to an SVG file")
    args = parser.parse_args()
    try:
        files = input_files(args.inputs)
        if args.chart is not None and any(
            args.chart.resolve() == path.resolve() or (args.chart.exists() and args.chart.samefile(path))
            for path in files
        ):
            raise ValueError("Chart output must not overwrite an input file")
        measurements = filter_measurements(read_input_files(files), args.since, args.until)
        report = format_report(measurements, daily=args.daily)
        if args.chart is not None:
            write_chart(measurements, args.chart)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(report)
    if args.chart is not None:
        print(f"Chart written to {args.chart}")


if __name__ == "__main__":
    main()
